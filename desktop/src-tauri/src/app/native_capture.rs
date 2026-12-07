use std::{
    env,
    io::{BufRead, BufReader, Read, Write},
    process::{Command, Stdio},
    sync::atomic::Ordering,
};

use anyhow::{Context, Result, ensure};
use base64::{Engine, engine::general_purpose::STANDARD};
use focus_time_core::timeline::{Creation, Fields, ImageData, MAX_IMAGE_BYTES};
use serde::Deserialize;
use serde_json::{Value, json};
use tauri::{AppHandle, Manager};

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

pub(super) fn start(app: &AppHandle, pin: bool) -> Result<()> {
    let state = app.state::<State>();
    if state.capture_active.swap(true, Ordering::AcqRel) {
        return Ok(());
    }
    let app = app.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let mut owns_capture = true;
        let outcome = run(&app, pin, &mut owns_capture);
        if owns_capture {
            app.state::<State>()
                .capture_active
                .store(false, Ordering::Release);
        }
        if let Err(error) = outcome {
            log(
                &app.state::<State>().root,
                &format!("原生截图失败：{error:#}"),
            );
            windows::show_error(&format!("打开原生截图失败：{error:#}"));
        }
    });
    Ok(())
}

fn run(app: &AppHandle, pin: bool, owns_capture: &mut bool) -> Result<()> {
    let executable = env::current_exe()?.with_file_name("focus-time-capture.exe");
    let mut child = Command::new(executable)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .context("无法启动原生截图组件")?;
    let mut input = child.stdin.take().context("无法写入截图请求")?;
    let output = child.stdout.take().context("无法读取截图结果")?;
    let outcome = receive(app, &mut input, BufReader::new(output), pin, owns_capture);
    // EOF lets the native component close its active overlay or pinned window
    // when this connection stops unexpectedly.
    drop(input);
    let status = child.wait()?;
    outcome?;
    ensure!(status.success(), "截图组件异常退出：{status}");
    Ok(())
}

fn receive(
    app: &AppHandle,
    input: &mut impl Write,
    mut output: impl BufRead,
    pin: bool,
    owns_capture: &mut bool,
) -> Result<()> {
    let state = app.state::<State>();
    let mut line = Vec::new();
    loop {
        line.clear();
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
            CaptureEvent::Ready => send(
                input,
                json!({"Kind":"capture","Pin":pin,"OwnerPid":std::process::id()}),
            )?,
            CaptureEvent::CaptureTags { request_id } => {
                let reply = match state.timeline.tags("", None) {
                    Ok(tags) => json!({"Kind":"capture_tags","RequestId":request_id,"Tags":tags}),
                    Err(error) => {
                        json!({"Kind":"capture_tags","RequestId":request_id,"Error":error.to_string()})
                    }
                };
                send(input, reply)?;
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
                send(input, reply)?;
            }
            CaptureEvent::Screenshot {
                png,
                note,
                tag_id,
                base_png,
                marks,
            } => {
                let outcome = save(app, &png, &note, tag_id, base_png.as_deref(), &marks);
                send(
                    input,
                    json!({"Kind":"finish_capture","Error":outcome.err().map(|error|format!("{error:#}"))}),
                )?;
            }
            CaptureEvent::CapturePinned | CaptureEvent::CaptureResult => {
                if *owns_capture {
                    state.capture_active.store(false, Ordering::Release);
                    *owns_capture = false;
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
