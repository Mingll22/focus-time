use std::{
    env,
    io::{BufRead, BufReader, Read, Write},
    process::{ChildStdin, Command, Stdio},
};

use anyhow::{Context, Result, ensure};
use base64::{Engine, engine::general_purpose::STANDARD};
use focus_time_core::timeline::{Creation, Fields, ImageData, MAX_IMAGE_BYTES};
use serde::Deserialize;
use serde_json::{Value, json};
use tauri::{AppHandle, Manager};
use windows_sys::Win32::UI::WindowsAndMessaging::AllowSetForegroundWindow;

use super::{State, copy, log, windows};

// One annotated screenshot can include a base PNG and a rendered PNG.
const MAX_MESSAGE_BYTES: u64 = (MAX_IMAGE_BYTES as u64 * 2).div_ceil(3) * 4 + 4 * 1024 * 1024;

#[derive(Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
enum CaptureEvent {
    Ready,
    CaptureTags {
        request_id: u32,
    },
    CreateCaptureTag {
        request_id: u32,
        name: String,
    },
    Screenshot {
        png: String,
        note: String,
        tag_id: Option<String>,
        base_png: Option<String>,
        marks: Value,
    },
    CapturePinned,
    CaptureResult,
}

fn send(input: &mut impl Write, message: Value) -> Result<()> {
    serde_json::to_writer(&mut *input, &message)?;
    input.write_all(b"\n")?;
    input.flush()?;
    Ok(())
}

pub(super) struct Worker {
    pid: u32,
    input: ChildStdin,
    active: bool,
}

pub(super) fn warm_up(app: &AppHandle) {
    let app = app.clone();
    tauri::async_runtime::spawn_blocking(move || {
        if let Err(error) = with_worker(&app, |_| Ok(())) {
            log(
                &app.state::<State>().root,
                &format!("预启动截图组件失败：{error:#}"),
            );
        }
    });
}

pub(super) fn start(app: &AppHandle, pin: bool) -> Result<()> {
    let app = app.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let locale = *app.state::<State>().ui_language.lock().unwrap();
        let result = with_worker(&app, |worker| {
            if !worker.active {
                // The shortcut or tray click belongs to the app, while the overlay belongs to the worker.
                unsafe { AllowSetForegroundWindow(worker.pid) };
                send(
                    &mut worker.input,
                    json!({"Kind":"capture","Pin":pin,"Language":locale.code()}),
                )?;
                worker.active = true;
            }
            Ok(())
        });
        if let Err(error) = result {
            report_failure(&app, &error);
        }
    });
    Ok(())
}

fn report_failure(app: &AppHandle, error: &anyhow::Error) {
    let message = format!("原生截图失败：{error:#}");
    log(&app.state::<State>().root, &message);
    windows::show_error(&message);
}

fn with_worker(app: &AppHandle, action: impl FnOnce(&mut Worker) -> Result<()>) -> Result<()> {
    let state = app.state::<State>();
    let mut worker = state.capture_worker.lock().unwrap();
    if worker.is_none() {
        *worker = Some(launch(app)?);
    }
    action(worker.as_mut().unwrap())
}

fn launch(app: &AppHandle) -> Result<Worker> {
    let executable = env::current_exe()?.with_file_name("focus-time-capture.exe");
    let mut child = Command::new(executable)
        .arg(&app.state::<State>().taskbar_app_id)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .context("无法启动原生截图组件")?;
    let pid = child.id();
    let mut input = child.stdin.take().context("无法写入截图请求")?;
    let output = child.stdout.take().context("无法读取截图结果")?;
    let app = app.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let outcome = receive(&app, BufReader::new(output));
        // Closing stdin lets the native component end its message loop on disconnect.
        let active = app
            .state::<State>()
            .capture_worker
            .lock()
            .unwrap()
            .take()
            .is_some_and(|worker| worker.active);
        let status = child.wait();
        let outcome = outcome.and_then(|()| -> Result<()> {
            anyhow::bail!("截图组件已退出（{}）", status?);
        });
        if let Err(error) = outcome {
            if active {
                report_failure(&app, &error);
            } else {
                log(&app.state::<State>().root, &format!("{error:#}"));
            }
        }
    });
    send(&mut input, json!({"Kind":"prepare"}))?;
    Ok(Worker {
        pid,
        input,
        active: false,
    })
}

fn send_reply(state: &State, reply: Value) -> Result<()> {
    let mut worker = state.capture_worker.lock().unwrap();
    let worker = worker.as_mut().context("截图组件未连接")?;
    send(&mut worker.input, reply)
}

fn receive(app: &AppHandle, mut output: impl BufRead) -> Result<()> {
    let state = app.state::<State>();
    loop {
        let mut line = Vec::new();
        if (&mut output)
            .take(MAX_MESSAGE_BYTES + 1)
            .read_until(b'\n', &mut line)?
            == 0
        {
            return Ok(());
        }
        ensure!(
            line.len() as u64 <= MAX_MESSAGE_BYTES,
            "原生截图数据超过大小限制"
        );
        match serde_json::from_slice(&line).context("截图组件返回无效数据")? {
            CaptureEvent::Ready => {}
            CaptureEvent::CaptureTags { request_id } => {
                let reply = match state.timeline.tags("", None) {
                    Ok(tags) => json!({"Kind":"capture_tags","RequestId":request_id,"Tags":tags}),
                    Err(error) => {
                        json!({"Kind":"capture_tags","RequestId":request_id,"Error":error.to_string()})
                    }
                };
                send_reply(&state, reply)?;
            }
            CaptureEvent::CreateCaptureTag { request_id, name } => {
                let reply = match state.timeline.save_tag(None, Some(&name), None) {
                    Ok(tag) => {
                        json!({"Kind":"create_capture_tag","RequestId":request_id,"Tag":tag})
                    }
                    Err(error) => {
                        json!({"Kind":"create_capture_tag","RequestId":request_id,"Error":error.to_string()})
                    }
                };
                send_reply(&state, reply)?;
            }
            CaptureEvent::Screenshot {
                png,
                note,
                tag_id,
                base_png,
                marks,
            } => {
                let outcome = save(app, &png, &note, tag_id, base_png.as_deref(), &marks);
                send_reply(
                    &state,
                    json!({"Kind":"finish_capture","Error":outcome.err().map(|error|format!("{error:#}"))}),
                )?;
            }
            CaptureEvent::CapturePinned | CaptureEvent::CaptureResult => {
                if let Some(worker) = state.capture_worker.lock().unwrap().as_mut() {
                    worker.active = false;
                }
            }
        }
    }
}

fn save(
    app: &AppHandle,
    png: &str,
    note: &str,
    tag: Option<String>,
    base_png: Option<&str>,
    marks: &Value,
) -> Result<()> {
    let state = app.state::<State>();
    let png = STANDARD.decode(png)?;
    let base = base_png.map(|value| STANDARD.decode(value)).transpose()?;
    let tags: Vec<_> = tag.into_iter().collect();
    let node = state.timeline.create(Creation {
        fields: Fields {
            note: Some(note),
            tags: Some(&tags),
            ..Fields::default()
        },
        image: Some(ImageData {
            bytes: &png,
            mime: "image/png",
            name: "截图.png",
        }),
        at: None,
        retry: None,
        screenshot: true,
        editor: base.as_deref().map(|bytes| (bytes, marks)),
        new_tag: None,
    })?;
    copy(app, std::slice::from_ref(&node.id), false)
        .with_context(|| format!("截图已保存为 #{}，复制到 Windows 剪贴板失败", node.sequence))?;
    Ok(())
}
