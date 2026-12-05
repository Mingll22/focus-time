use anyhow::{Context, Result, ensure};
use base64::{Engine, engine::general_purpose::STANDARD};
use focus_time_core::timeline::{Creation, Fields, ImageData, MAX_IMAGE_BYTES, PALETTE};
use serde::Deserialize;
use serde_json::{Value, json};
use tauri::{AppHandle, Manager, WebviewUrl, WebviewWindow, WebviewWindowBuilder, WindowEvent};

use crate::windows::{capture, show_error};

use super::{
    State,
    api::{Request, Response},
    copy,
};

pub fn show(app: &AppHandle, bytes: Vec<u8>) -> Result<()> {
    let state = app.state::<State>();
    *state.capture.lock().unwrap() = Some(bytes);
    let dark = state.timeline.option("dark_frame")?.unwrap_or(false);
    let result = WebviewWindowBuilder::new(app, "capture", WebviewUrl::App("capture.html".into()))
        .title("Focus Time 截图")
        .inner_size(1040.0, 760.0)
        .min_inner_size(580.0, 440.0)
        .data_directory(state.root.join("webview"))
        .visible(false)
        .background_color(super::window_background(dark))
        .browser_accelerator_keys(false)
        .on_page_load(move |window, payload| {
            if matches!(payload.event(), tauri::webview::PageLoadEvent::Finished) {
                super::show_loaded(window, dark);
            }
        })
        .on_navigation(|url| {
            matches!(url.scheme(), "tauri") || url.host_str() == Some("tauri.localhost")
        })
        .build();
    match result {
        Ok(window) => {
            let app = app.clone();
            window.on_window_event(move |event| {
                if matches!(event, WindowEvent::Destroyed) {
                    app.state::<State>().capture.lock().unwrap().take();
                }
            });
            Ok(())
        }
        Err(error) => {
            state.capture.lock().unwrap().take();
            Err(error.into())
        }
    }
}

#[tauri::command]
pub async fn close_capture(window: WebviewWindow) -> std::result::Result<(), String> {
    if window.label() != "capture" {
        return Err("请求窗口无效".into());
    }
    window.close().map_err(|error| error.to_string())
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Save {
    note: String,
    tag: Option<String>,
    new_tag: Option<String>,
    png: Option<String>,
    marks: Value,
    pin: bool,
}

pub fn dispatch(app: &AppHandle, request: Request) -> Result<Response> {
    let state = app.state::<State>();
    let store = &state.timeline;
    match (request.method.as_str(), request.url.as_str()) {
        ("GET", "/capture/preview") => {
            let pending = state.capture.lock().unwrap();
            let bytes = pending.as_ref().context("当前截图已关闭")?;
            Ok(Response {
                status: 200,
                mime: "image/png".into(),
                body: STANDARD.encode(bytes),
                binary: true,
            })
        }
        ("GET", "/capture/tags") => {
            Response::json(json!({"items":store.tags("", None)?,"palette":PALETTE}))
        }
        ("POST", "/capture/save") => {
            let body: Save = request.body()?;
            let mut pending = state.capture.lock().unwrap();
            let base = pending.as_ref().context("当前截图已保存或关闭")?;
            let png = body.png.map(|value| STANDARD.decode(value)).transpose()?;
            let bytes = png.as_deref().unwrap_or(base);
            ensure!(bytes.len() <= MAX_IMAGE_BYTES, "截图超出 24 MiB");
            if body.pin {
                let image =
                    image::load_from_memory_with_format(bytes, image::ImageFormat::Png)?.to_rgb8();
                app.run_on_main_thread(move || {
                    if let Err(error) = capture::pin(image) {
                        show_error(&format!("{error:#}"));
                    }
                })?;
                pending.take();
                return Response::json(json!({"pinned":true}));
            }
            let tags: Vec<_> = body.tag.into_iter().collect();
            let node = store.create(Creation {
                fields: Fields {
                    note: Some(&body.note),
                    tags: Some(&tags),
                    ..Fields::default()
                },
                image: Some(ImageData {
                    bytes,
                    mime: "image/png",
                    name: "截图.png",
                }),
                at: None,
                retry: None,
                screenshot: true,
                editor: png.as_ref().map(|_| (base.as_slice(), &body.marks)),
                new_tag: body.new_tag.as_deref(),
            })?;
            pending.take();
            let outcome = copy(app, std::slice::from_ref(&node.id), false);
            Response::json(json!({
                "saved":true, "copied":outcome.is_ok(), "sequence":node.sequence,
                "warning":outcome.err().map(|error| error.to_string()),
            }))
        }
        _ => Ok(Response::not_found()),
    }
}
