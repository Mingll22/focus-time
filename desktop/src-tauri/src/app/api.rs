use anyhow::{Result, ensure};
use focus_time_core::{now, timeline::Node};
use focus_time_host::{Service, api::Desktop};
use serde::Deserialize;
use serde_json::{Value, json};
use tauri::{AppHandle, Manager, UriSchemeContext, UriSchemeResponder, WebviewWindow};
use tauri_plugin_dialog::DialogExt;

pub use focus_time_host::api::{Request, Response, split};

use super::{State, capture_editor, set_hotkey, startup};

#[derive(Clone)]
pub(super) struct TauriDesktop(pub AppHandle);

impl Desktop for TauriDesktop {
    fn service(&self) -> &Service {
        &self.0.state::<State>().inner().service
    }

    fn hotkey(&self) -> Result<Value> {
        Ok(serde_json::to_value(
            self.0.state::<State>().hotkey.lock().unwrap().clone(),
        )?)
    }

    fn copy(&self, nodes: &[Node]) -> Result<()> {
        let state = self.0.state::<State>();
        crate::windows::clipboard::copy(crate::windows::clipboard_owner()?, &state.timeline, nodes)
    }

    fn native(&self, request: Request) -> Result<Response> {
        let app = &self.0;
        let state = app.state::<State>();
        let store = &state.timeline;
        let (path, _) = split(&request.url);
        match (request.method.as_str(), path) {
            ("POST", "/api/draft/hotkey") => {
                #[derive(Deserialize)]
                struct Change {
                    hotkey: String,
                }
                let body: Change = request.body()?;
                Response::json(set_hotkey(app, &body.hotkey, true)?)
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
                            if let Err(error) = crate::windows::capture::indicator(
                                "Caps Lock · 开启".into(),
                                settings,
                            ) {
                                super::log(&handle.state::<State>().root, &format!("{error:#}"));
                            }
                        })?;
                        return Response::json(json!({"shown":true}));
                    }
                    let settings: crate::windows::indicator::Indicator =
                        serde_json::from_value(body)?;
                    store.set_option("key_indicator", settings)?;
                    *state.indicator.lock().unwrap() = settings;
                }
                Response::json(
                    json!({"available":true,"settings":*state.indicator.lock().unwrap()}),
                )
            }
            ("POST", "/api/desktop/data/open") => {
                crate::windows::frame::open_folder(&state.root)?;
                Response::json(json!({"opened":true}))
            }
            ("POST", "/api/desktop/data/backup") => {
                let Some(folder) = app
                    .dialog()
                    .file()
                    .set_title("选择 Focus Time 备份目录")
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
            _ => Ok(Response::not_found()),
        }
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
            "main" => focus_time_host::api::dispatch(&TauriDesktop(app.clone()), request),
            "capture" => capture_editor::dispatch(&app, request),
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
