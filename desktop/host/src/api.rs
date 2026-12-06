use std::{collections::HashMap, fs::File, io::Read, path::Path};

use crate::{Service, network, wsl_path};
use anyhow::{Context, Result, ensure};
use base64::{Engine, engine::general_purpose::STANDARD};
use focus_time_core::{
    DAY_SECONDS, date, midnight, now, report,
    timeline::{
        Creation, Fields, Filter, ImageChange, ImageData, MAX_IMAGE_BYTES, Node, PALETTE,
        TimelineError,
    },
    today,
};
use serde::{Deserialize, Serialize, de::DeserializeOwned};
use serde_json::{Value, json};

pub trait Desktop: Clone + Send + Sync + 'static {
    fn service(&self) -> &Service;
    fn hotkey(&self) -> Result<Value>;
    fn copy(&self, nodes: &[Node]) -> Result<()>;
    fn native(&self, request: Request) -> Result<Response>;
}

#[derive(Deserialize, Serialize)]
pub struct Request {
    pub method: String,
    pub url: String,
    pub mime: Option<String>,
    pub note: Option<String>,
    pub body: Option<String>,
    pub binary: bool,
}

#[derive(Serialize)]
pub struct Response {
    pub status: u16,
    pub mime: String,
    pub body: String,
    pub binary: bool,
}

impl Response {
    pub fn json(value: impl Serialize) -> Result<Self> {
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

    pub fn failure(error: anyhow::Error) -> Self {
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

    pub fn not_found() -> Self {
        Self {
            status: 404,
            mime: "application/json; charset=utf-8".into(),
            body: json!({"error":"未找到"}).to_string(),
            binary: false,
        }
    }
}

impl Request {
    pub fn body<T: DeserializeOwned>(&self) -> Result<T> {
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

pub fn split(url: &str) -> (&str, HashMap<String, String>) {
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
        let uri = url::Url::parse(input)?;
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
        mapped = wsl_path("-w", input)?;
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
pub fn dispatch(desktop: &impl Desktop, request: Request) -> Result<Response> {
    let state = desktop.service();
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
        ("POST", "/api/pause" | "/api/resume") => Response::json(
            state
                .collector
                .lock()
                .unwrap()
                .pause(path.ends_with("/pause"))?,
        ),
        ("GET", "/api/draft/timeline") => {
            let mut page = store.list(read_filter(&query)?)?;
            page["native"] = desktop.hotkey()?;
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
            }
            let body: NewNote = request.body()?;
            Response::json(store.create(Creation {
                fields: Fields {
                    note: Some(&body.note),
                    ..Fields::default()
                },
                image: None,
                at: None,
                retry: None,
                screenshot: false,
                editor: None,
                new_tag: None,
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
        ("POST", "/api/draft/import") => {
            #[derive(Deserialize)]
            struct Import {
                path: String,
                note: Option<String>,
            }
            let (name, mime, bytes, note) = if request.binary {
                let name = text("name").unwrap_or("图片").to_owned();
                let mime = request
                    .mime
                    .as_deref()
                    .context("缺少图片类型")?
                    .replace("image/x-ms-bmp", "image/bmp");
                let note = request
                    .note
                    .as_deref()
                    .map(|note| percent_encoding::percent_decode_str(note).decode_utf8())
                    .transpose()?
                    .map(|note| note.into_owned());
                (name, mime, request.image()?, note)
            } else {
                let upload: Import = request.body()?;
                let path = local_image_path(&upload.path)?;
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
                (name, mime, bytes, upload.note)
            };
            let image = ImageData {
                bytes: &bytes,
                mime: &mime,
                name: &name,
            };
            let fields = Fields {
                note: note.as_deref(),
                ..Fields::default()
            };
            if let Some(id) = text("id") {
                Response::json(store.attach(id, fields, image)?)
            } else {
                Response::json(store.create(Creation {
                    fields,
                    image: Some(image),
                    at: None,
                    retry: None,
                    screenshot: false,
                    editor: None,
                    new_tag: None,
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
                let nodes = store.select(&body.ids)?;
                desktop.copy(&nodes)?;
                store.mark_copied(&nodes)?;
                let revisions: serde_json::Map<String, Value> = nodes
                    .iter()
                    .map(|node| (node.id.clone(), Value::from(node.note_revision)))
                    .collect();
                Response::json(json!({"copied":true,"note_revisions":revisions}))
            } else {
                Response::text(store.export_html(&body.ids)?, "text/html; charset=utf-8")
            }
        }
        ("GET", "/api/draft/hotkey") => Response::json(desktop.hotkey()?),
        ("GET", "/api/desktop/data") => Response::json(json!({"path":state.root})),
        ("GET" | "POST", "/api/desktop/browser") => {
            let mut access = state.network.lock().unwrap();
            if request.method == "POST" {
                #[derive(Deserialize)]
                struct Change {
                    enabled: bool,
                }
                Response::json(access.browser(desktop, request.body::<Change>()?.enabled)?)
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
                    return Response::json(
                        state.network.lock().unwrap().mcp(desktop, change.enabled)?,
                    );
                }
            }
            Response::json(focus_time_core::mcp::preferences(
                store,
                &network::origin(state.port),
            )?)
        }
        _ => desktop.native(request),
    }
}
