use std::{collections::HashMap, fs::File, io::Read, path::Path};

use anyhow::{Context, Result, ensure};
use base64::{Engine, engine::general_purpose::STANDARD};
use focus_time_core::{
    DAY_SECONDS, date, midnight, now, report,
    timeline::{
        Creation, Fields, Filter, ImageChange, ImageData, MAX_IMAGE_BYTES, PALETTE, TimelineError,
    },
    today,
};
use serde::{Deserialize, Serialize, de::DeserializeOwned};
use serde_json::{Value, json};
use tauri::{AppHandle, Manager, UriSchemeContext, UriSchemeResponder, WebviewWindow};
use tauri_plugin_dialog::DialogExt;

use super::{CloseBehavior, State, copy, network, set_hotkey, startup};

#[derive(Deserialize)]
pub struct Request {
    pub(super) method: String,
    pub(super) url: String,
    pub(super) mime: Option<String>,
    pub(super) note: Option<String>,
    pub(super) body: Option<String>,
    pub(super) binary: bool,
}

#[derive(Serialize)]
pub struct Response {
    pub(super) status: u16,
    pub(super) mime: String,
    pub(super) body: String,
    pub(super) binary: bool,
}

impl Response {
    pub(super) fn json(value: impl Serialize) -> Result<Self> {
        Ok(Self {
            status: 200,
            mime: "application/json; charset=utf-8".into(),
            body: serde_json::to_string(&value)?,
            binary: false,
        })
    }

    fn text(value: String, mime: &str) -> Result<Self> {
        Ok(Self {
            status: 200,
            mime: mime.into(),
            body: value,
            binary: false,
        })
    }

    pub(super) fn failure(error: anyhow::Error) -> Self {
        Self {
            status: match error.downcast_ref::<TimelineError>() {
                Some(TimelineError::Missing(_)) => 404,
                Some(TimelineError::Conflict(_)) => 409,
                None => 400,
            },
            body: json!({"error":error.to_string()}).to_string(),
            mime: "application/json; charset=utf-8".into(),
            binary: false,
        }
    }

    pub(super) fn not_found() -> Self {
        Self {
            status: 404,
            mime: "application/json; charset=utf-8".into(),
            body: json!({"error":"未找到"}).to_string(),
            binary: false,
        }
    }
}

impl Request {
    pub(super) fn body<T: DeserializeOwned>(&self) -> Result<T> {
        ensure!(!self.binary, "仅接受 application/json");
        let body = self.body.as_deref().context("请求体须为 JSON 对象")?;
        ensure!(
            body.len() <= MAX_IMAGE_BYTES * 4 / 3 + 2 * 1024 * 1024 + 1024,
            "请求体超出允许大小"
        );
        Ok(serde_json::from_str(body)?)
    }

    fn image(&self) -> Result<Vec<u8>> {
        ensure!(self.binary, "须提供图片数据");
        let value = self.body.as_deref().context("须提供图片数据")?;
        ensure!(
            value.len() <= MAX_IMAGE_BYTES.div_ceil(3) * 4,
            "单张图片不能超过 24 MiB"
        );
        Ok(STANDARD.decode(value)?)
    }
}

pub(super) fn split(url: &str) -> (&str, HashMap<String, String>) {
    let (path, query) = url.split_once('?').unwrap_or((url, ""));
    let values = form_urlencoded::parse(query.as_bytes())
        .into_owned()
        .collect();
    (path, values)
}

fn read_filter<'a>(query: &'a HashMap<String, String>) -> Result<Filter<'a>> {
    let text = |key| query.get(key).map(String::as_str);
    let parse_bool = |key| match text(key) {
        None => Ok(None),
        Some("true") => Ok(Some(true)),
        Some("false") => Ok(Some(false)),
        _ => anyhow::bail!("{key} 须为 true 或 false"),
    };
    let bounds = match (text("start"), text("end")) {
        (None, None) => None,
        (Some(start), Some(end)) => {
            let (first, last) = (date(start)?, date(end)?);
            ensure!(first <= last, "结束日期不能早于开始日期");
            Some((midnight(first), midnight(last) + DAY_SECONDS, false))
        }
        _ => anyhow::bail!("须同时提供开始和结束日期"),
    };
    Ok(Filter {
        limit: text("limit").unwrap_or("30").parse()?,
        bounds,
        before: text("before"),
        keyword: text("q"),
        tag: text("tag"),
        tag_id: text("tag_id"),
        has_note: parse_bool("has_note")?,
        unread: parse_bool("unread")?,
        ..Filter::default()
    })
}

fn local_image_path(input: &str) -> Result<std::path::PathBuf> {
    ensure!(
        !input.is_empty() && input.len() <= 32_767 && !input.chars().any(|c| c < ' '),
        "请输入本机图片的绝对路径"
    );
    let file;
    let input = if input
        .get(..5)
        .is_some_and(|prefix| prefix.eq_ignore_ascii_case("file:"))
    {
        let uri = tauri::Url::parse(input)?;
        ensure!(
            uri.host_str().is_none_or(|h| h == "localhost")
                && uri.query().is_none()
                && uri.fragment().is_none(),
            "仅支持本机 file:// 图片路径"
        );
        file = percent_encoding::percent_decode_str(uri.path())
            .decode_utf8()?
            .into_owned();
        if file.as_bytes().get(2) == Some(&b':') {
            &file[1..]
        } else {
            &file
        }
    } else {
        input
    };
    let mapped;
    let input = if input.starts_with('/') && !input.starts_with("//") {
        mapped = crate::windows::wsl_path("-w", input)?;
        mapped.as_str()
    } else {
        input
    };
    let bytes = input.as_bytes();
    let drive = bytes.len() > 3
        && bytes[0].is_ascii_alphabetic()
        && bytes[1] == b':'
        && matches!(bytes[2], b'/' | b'\\');
    let local_wsl = input.to_ascii_lowercase().starts_with(r"\\wsl.localhost\")
        || input.to_ascii_lowercase().starts_with(r"\\wsl$\");
    ensure!(
        (drive || local_wsl)
            && !input
                .get(if drive { 2 } else { 0 }..)
                .unwrap_or_default()
                .contains(':'),
        "仅支持本机磁盘或 WSL 的绝对图片路径"
    );
    let path = Path::new(input);
    let name = path
        .file_name()
        .and_then(|name| name.to_str())
        .context("图片路径无效")?;
    let first = name
        .split('.')
        .next()
        .unwrap_or_default()
        .to_ascii_uppercase();
    let extension = path
        .extension()
        .and_then(|ext| ext.to_str())
        .unwrap_or_default()
        .to_ascii_lowercase();
    ensure!(
        !matches!(
            first.as_str(),
            "AUX" | "CON" | "NUL" | "PRN" | "CONIN$" | "CONOUT$"
        ) && !(first.len() == 4 && (first.starts_with("COM") || first.starts_with("LPT"))),
        "图片路径无法验证"
    );
    ensure!(
        matches!(extension.as_str(), "png" | "jpg" | "jpeg" | "gif" | "bmp")
            && std::fs::metadata(path)?.is_file(),
        "仅支持本机的 PNG、JPEG、GIF 或 BMP 文件"
    );
    Ok(path.to_owned())
}

#[allow(clippy::too_many_lines)]
pub(super) fn dispatch(app: &AppHandle, request: Request) -> Result<Response> {
    let state = app.state::<State>();
    let store = &state.timeline;
    let (path, query) = split(&request.url);
    let text = |key| query.get(key).map(String::as_str);
    let today = today();
    let date_text = today.to_string();
    let start = text("start").unwrap_or(&date_text);
    let end = text("end").unwrap_or(&date_text);
    match (request.method.as_str(), path) {
        ("GET", "/api/status") => {
            Response::json(state.collector.lock().unwrap().tracker.status(now()))
        }
        ("GET", "/api/report" | "/api/export") => {
            let inputs = text("inputs").unwrap_or("0");
            ensure!(matches!(inputs, "0" | "1"), "inputs 须为 0 或 1");
            let value = report::report(&state.database, start, end, today, inputs == "1")?;
            if path == "/api/export" {
                Response::text(report::csv(&value)?, "text/csv; charset=utf-8")
            } else {
                Response::json(value)
            }
        }
        ("GET", "/api/day") => {
            let last = state.collector.lock().unwrap().tracker.last_sample();
            Response::json(report::day(
                &state.database,
                text("date").unwrap_or(&date_text),
                now(),
                last,
            )?)
        }
        ("GET", "/api/input-summary") => {
            Response::json(report::input_summary(&state.database, start, end)?)
        }
        ("GET", "/api/events") => {
            let table = text("type").unwrap_or("input_events");
            let after = text("after").unwrap_or("0").parse()?;
            let category = text("category").unwrap_or("all");
            match text("view").unwrap_or("raw") {
                "activity" => {
                    ensure!(
                        after == 0
                            && table == "input_events"
                            && text("order").unwrap_or("desc") == "desc",
                        "活动列表仅支持最新的键鼠事件"
                    );
                    Response::json(report::recent_events(
                        &state.database,
                        start,
                        end,
                        category,
                    )?)
                }
                "raw" => {
                    ensure!(category == "all", "category 仅适用于活动列表");
                    Response::json(report::event_page(
                        &state.database,
                        start,
                        end,
                        table,
                        after,
                        text("order").unwrap_or("asc"),
                    )?)
                }
                _ => anyhow::bail!("view 须为 raw 或 activity"),
            }
        }
        ("POST", "/api/settings") => {
            Response::json(state.collector.lock().unwrap().configure(request.body()?)?)
        }
        ("POST", "/api/pause" | "/api/resume") => {
            request.body::<serde_json::Map<String, Value>>()?;
            Response::json(
                state
                    .collector
                    .lock()
                    .unwrap()
                    .pause(path.ends_with("/pause"))?,
            )
        }
        ("GET", "/api/draft/timeline") => {
            let mut page = store.list(read_filter(&query)?)?;
            page["native"] = serde_json::to_value(state.hotkey.lock().unwrap().clone())?;
            Response::json(page)
        }
        ("GET", "/api/draft/tags") => {
            Response::json(json!({"items":store.tags("", None)?,"palette":PALETTE}))
        }
        ("GET", "/api/draft/timeline/legacy-text") => {
            Response::text(store.legacy_text()?, "text/plain; charset=utf-8")
        }
        ("GET", "/api/draft/timeline/editor") => Response::json(store.editor(
            text("id").context("缺少截图编号")?,
            text("v").context("缺少图片版本")?,
        )?),
        ("POST", "/api/draft/timeline/image") => {
            #[derive(Deserialize)]
            struct Annotated {
                png: String,
                marks: Value,
            }
            let (bytes, marks) = if request.binary {
                ensure!(
                    request.mime.as_deref() == Some("image/png"),
                    "仅接受 image/png 或 application/json"
                );
                (request.image()?, None)
            } else {
                let body: Annotated = request.body()?;
                (STANDARD.decode(body.png)?, Some(body.marks))
            };
            Response::json(store.annotate(
                text("id").context("缺少截图编号")?,
                text("v"),
                &bytes,
                marks.as_ref(),
            )?)
        }
        ("POST", "/api/draft/timeline/create") => {
            #[derive(Deserialize)]
            struct NewNote {
                note: String,
                tag_ids: Option<Vec<String>>,
                new_tag_name: Option<String>,
                upload_id: Option<String>,
            }
            let body: NewNote = request.body()?;
            let fields = Fields {
                note: Some(&body.note),
                tags: body.tag_ids.as_deref(),
                ..Fields::default()
            };
            if let Some(upload_id) = body.upload_id.as_deref() {
                return Response::json(store.create_from_upload(
                    upload_id,
                    fields,
                    body.new_tag_name.as_deref(),
                )?);
            }
            Response::json(store.create(Creation {
                fields,
                image: None,
                at: None,
                retry: None,
                screenshot: false,
                editor: None,
                new_tag: body.new_tag_name.as_deref(),
            })?)
        }
        ("POST", "/api/draft/timeline/note") => {
            #[derive(Deserialize)]
            struct Note {
                id: String,
                note: String,
            }
            let body: Note = request.body()?;
            Response::json(store.update(
                &body.id,
                Fields {
                    note: Some(&body.note),
                    ..Fields::default()
                },
                ImageChange::Keep,
            )?)
        }
        ("POST", "/api/draft/uploads") => {
            let bytes = request.image()?;
            let mime = request
                .mime
                .as_deref()
                .context("缺少图片类型")?
                .replace("image/x-ms-bmp", "image/bmp");
            let filename = text("filename").context("缺少图片文件名")?;
            let upload_id = store.stage_upload(ImageData {
                bytes: &bytes,
                mime: &mime,
                name: filename,
            })?;
            Response::json(json!({"upload_id":upload_id}))
        }
        ("POST", "/api/draft/import") => {
            #[derive(Default, Deserialize)]
            struct Import {
                path: Option<String>,
                note: Option<String>,
                tag_ids: Option<Vec<String>>,
                new_tag_name: Option<String>,
            }
            let mut upload = if request.binary {
                Import::default()
            } else {
                request.body::<Import>()?
            };
            let (name, mime, bytes) = if request.binary {
                let name = text("filename")
                    .or_else(|| text("name"))
                    .unwrap_or("图片")
                    .to_owned();
                let mime = request
                    .mime
                    .as_deref()
                    .context("缺少图片类型")?
                    .replace("image/x-ms-bmp", "image/bmp");
                upload.note = request
                    .note
                    .as_deref()
                    .map(|note| percent_encoding::percent_decode_str(note).decode_utf8())
                    .transpose()?
                    .map(|note| note.into_owned());
                (name, mime, request.image()?)
            } else {
                let path = local_image_path(upload.path.as_deref().context("须提供本机图片路径")?)?;
                let mut bytes = Vec::new();
                File::open(&path)?
                    .take((MAX_IMAGE_BYTES + 1) as u64)
                    .read_to_end(&mut bytes)?;
                let name = path
                    .file_name()
                    .and_then(|name| name.to_str())
                    .unwrap_or("图片")
                    .to_owned();
                let mime = image::guess_format(&bytes)?.to_mime_type().to_owned();
                (name, mime, bytes)
            };
            let image = ImageData {
                bytes: &bytes,
                mime: &mime,
                name: &name,
            };
            let fields = Fields {
                note: upload.note.as_deref(),
                tags: upload.tag_ids.as_deref(),
                ..Fields::default()
            };
            if let Some(id) = text("id") {
                ensure!(
                    upload.tag_ids.is_none() && upload.new_tag_name.is_none(),
                    "请通过记录标签接口修改已有记录的标签"
                );
                Response::json(store.attach(id, fields, image)?)
            } else {
                Response::json(store.create(Creation {
                    fields,
                    image: Some(image),
                    at: None,
                    retry: None,
                    screenshot: false,
                    editor: None,
                    new_tag: upload.new_tag_name.as_deref(),
                })?)
            }
        }
        ("POST", "/api/draft/tags") => {
            #[derive(Deserialize)]
            #[serde(deny_unknown_fields)]
            struct Tag {
                id: Option<String>,
                name: Option<String>,
                color: Option<String>,
            }
            let body: Tag = request.body()?;
            Response::json(store.save_tag(
                body.id.as_deref(),
                body.name.as_deref(),
                body.color.as_deref(),
            )?)
        }
        ("POST", "/api/draft/tags/delete" | "/api/draft/timeline/delete") => {
            #[derive(Deserialize)]
            struct Delete {
                id: String,
            }
            let body: Delete = request.body()?;
            if path == "/api/draft/tags/delete" {
                store.delete_tag(&body.id)?;
            } else {
                store.delete(&body.id, None)?;
            }
            Response::json(json!({"deleted":true}))
        }
        ("POST", "/api/draft/timeline/tags") => {
            #[derive(Deserialize)]
            struct Tags {
                id: String,
                tag_ids: Vec<String>,
                new_tag_name: Option<String>,
            }
            let body: Tags = request.body()?;
            Response::json(store.set_tags(&body.id, &body.tag_ids, body.new_tag_name.as_deref())?)
        }
        ("POST", "/api/draft/timeline/copy" | "/api/draft/timeline/export") => {
            #[derive(Deserialize)]
            struct Selection {
                ids: Vec<String>,
            }
            let body: Selection = request.body()?;
            if path.ends_with("/copy") {
                Response::json(copy(app, &body.ids, true)?)
            } else {
                Response::text(store.export_html(&body.ids)?, "text/html; charset=utf-8")
            }
        }
        ("GET", "/api/draft/hotkey") => Response::json(state.hotkey.lock().unwrap().clone()),
        ("POST", "/api/draft/hotkey") => {
            #[derive(Deserialize)]
            struct Change {
                hotkey: String,
            }
            let body: Change = request.body()?;
            Response::json(set_hotkey(app, &body.hotkey, true)?)
        }
        ("GET" | "POST", "/api/desktop/close-behavior") => {
            let change = if request.method == "POST" {
                #[derive(Deserialize)]
                #[serde(deny_unknown_fields)]
                struct Change {
                    behavior: CloseBehavior,
                }
                Some(request.body::<Change>()?.behavior)
            } else {
                None
            };
            let mut behavior = state.close_behavior.lock().unwrap();
            if let Some(change) = change {
                store.set_option("close_behavior", change)?;
                *behavior = change;
            }
            Response::json(json!({"behavior":*behavior}))
        }
        ("GET" | "POST", "/api/desktop/startup") => {
            if request.method == "POST" {
                ensure!(!state.isolated, "预览实例无法修改登录自启");
                #[derive(Deserialize)]
                struct Change {
                    enabled: bool,
                }
                startup::set(request.body::<Change>()?.enabled)?;
            }
            Response::json(
                json!({"enabled":!state.isolated && startup::enabled()?,"available":!state.isolated}),
            )
        }
        ("GET" | "POST", "/api/draft/key-indicator") => {
            if request.method == "POST" {
                let body: Value = request.body()?;
                if body == json!({"preview":true}) {
                    let settings = *state.indicator.lock().unwrap();
                    let handle = app.clone();
                    app.run_on_main_thread(move || {
                        use crate::windows::lock_toast::{self, LockKey};

                        if let Err(error) = lock_toast::show(LockKey::Caps, true, settings) {
                            super::log(&handle.state::<State>().root, &format!("{error:#}"));
                        }
                    })?;
                    return Response::json(json!({"shown":true}));
                }
                let settings: crate::windows::indicator::Indicator = serde_json::from_value(body)?;
                store.set_option("key_indicator", settings)?;
                *state.indicator.lock().unwrap() = settings;
            }
            Response::json(json!({"available":true,"settings":*state.indicator.lock().unwrap()}))
        }
        ("GET", "/api/desktop/data") => Response::json(json!({"path":state.root})),
        ("POST", "/api/desktop/data/open") => {
            crate::windows::frame::open_folder(&state.root)?;
            Response::json(json!({"opened":true}))
        }
        ("POST", "/api/desktop/data/backup") => {
            let language = *state.ui_language.lock().unwrap();
            let Some(folder) = app
                .dialog()
                .file()
                .set_title(language.text(
                    "选择 Focus Time 备份目录",
                    "Choose a Focus Time backup folder",
                ))
                .blocking_pick_folder()
            else {
                return Response::json(json!({"cancelled":true}));
            };
            let folder = folder.into_path()?;
            let stamp = (now() * 1000.0) as i64;
            let output = folder.join(format!("Focus Time Backup {stamp}"));
            store.backup_dataset(&state.database, &output)?;
            Response::json(json!({"path":output}))
        }
        ("POST", "/api/desktop/language") => {
            #[derive(Deserialize)]
            #[serde(deny_unknown_fields)]
            struct Change {
                language: super::language::Language,
            }
            let body: Change = request.body()?;
            body.language.save(store, app)?;
            Response::json(json!({"language":body.language}))
        }
        ("POST", "/api/desktop/frame") => {
            #[derive(Deserialize)]
            struct Frame {
                dark: bool,
            }
            let body: Frame = request.body()?;
            if let Some(window) = app.get_webview_window(super::MAIN) {
                crate::windows::frame::style(window.hwnd()?.0 as _, body.dark);
            }
            if store.option("dark_frame")? != Some(body.dark) {
                store.set_option("dark_frame", body.dark)?;
            }
            Response::json(json!({"applied":true}))
        }
        ("GET" | "POST", "/api/desktop/browser") => {
            let mut access = state.network.lock().unwrap();
            if request.method == "POST" {
                #[derive(Deserialize)]
                struct Change {
                    enabled: bool,
                }
                Response::json(access.browser(app, request.body::<Change>()?.enabled)?)
            } else {
                Response::json(access.browser_info(state.port))
            }
        }
        ("GET" | "POST", "/api/draft/mcp") => {
            if request.method == "POST" {
                #[derive(Deserialize)]
                #[serde(deny_unknown_fields)]
                struct Change {
                    enabled: bool,
                    tool: Option<String>,
                }
                let change: Change = request.body()?;
                if let Some(tool) = change.tool {
                    ensure!(focus_time_core::mcp::known_tool(&tool), "未知 MCP 工具");
                    store.set_tool_enabled(&tool, change.enabled)?;
                } else {
                    return Response::json(state.network.lock().unwrap().mcp(app, change.enabled)?);
                }
            }
            Response::json(focus_time_core::mcp::preferences(
                store,
                &network::origin(state.port),
            )?)
        }
        _ => Ok(Response::not_found()),
    }
}

#[tauri::command]
pub async fn desktop_request(
    window: WebviewWindow,
    request: Request,
) -> std::result::Result<Response, String> {
    let app = window.app_handle().clone();
    let label = window.label().to_owned();
    tauri::async_runtime::spawn_blocking(move || {
        let response = match label.as_str() {
            "main" => dispatch(&app, request),
            _ => Ok(Response::not_found()),
        };
        response.unwrap_or_else(Response::failure)
    })
    .await
    .map_err(|error| error.to_string())
}

pub fn image_protocol(
    context: UriSchemeContext<'_, tauri::Wry>,
    request: tauri::http::Request<Vec<u8>>,
    responder: UriSchemeResponder,
) {
    use tauri::http::Response;
    let app = context.app_handle().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let Some(state) = app.try_state::<State>() else {
            responder.respond(Response::builder().status(503).body(Vec::new()).unwrap());
            return;
        };
        let url = request
            .uri()
            .path_and_query()
            .map(|p| p.as_str())
            .unwrap_or("/");
        let (path, query) = split(url);
        let response = if request.method() == "GET" {
            path.strip_prefix("/api/draft/images/").and_then(|id| {
                state
                    .timeline
                    .image(id, query.get("editor").map(String::as_str))
                    .ok()
            })
        } else {
            None
        };
        let response = match response {
            Some((mime, bytes)) => Response::builder()
                .header("Content-Type", mime)
                .header("Cache-Control", "no-store")
                .header("X-Content-Type-Options", "nosniff")
                .header("Access-Control-Allow-Origin", "http://tauri.localhost")
                .body(bytes),
            None => Response::builder().status(404).body(Vec::new()),
        };
        responder.respond(response.unwrap());
    });
}
