#![cfg(windows)]

use std::{
    ffi::{CStr, OsString, c_char},
    panic::{AssertUnwindSafe, catch_unwind},
    path::PathBuf,
    ptr, slice,
    sync::Arc,
};

use anyhow::{Context, Result, ensure};
use base64::{Engine, engine::general_purpose::STANDARD};
use focus_time_core::{
    now,
    timeline::{Creation, Fields, ImageData, MAX_IMAGE_BYTES, Node, blank},
};
use focus_time_host::{
    Service,
    api::{self, Desktop, Request, Response},
    manage_data,
};
use serde::{Deserialize, de::DeserializeOwned};
use serde_json::{Value, json};

// Callbacks stay rooted for the lifetime of the process. Only the allocator
// that created each response frees it, including on request failure.
type Callback = extern "system" fn(*const c_char) -> *mut c_char;
type Release = extern "system" fn(*mut c_char);

#[derive(Clone)]
struct Client {
    service: Arc<Service>,
    native: Callback,
    release: Release,
}

impl Client {
    fn invoke(&self, request: &Request) -> Result<Value> {
        let text = std::ffi::CString::new(serde_json::to_vec(request)?)?;
        let response = (self.native)(text.as_ptr());
        ensure!(!response.is_null(), "Windows 桌面组件已退出");
        let value = unsafe { serde_json::from_slice::<Value>(CStr::from_ptr(response).to_bytes()) };
        (self.release)(response);
        let value = value?;
        if let Some(error) = value["error"].as_str() {
            anyhow::bail!("{error}");
        }
        Ok(value)
    }

    fn action(&self, method: &str, url: &str, payload: Option<Value>) -> Result<Value> {
        self.invoke(&Request {
            method: method.into(),
            url: url.into(),
            mime: None,
            note: None,
            body: payload.map(|value| value.to_string()),
            binary: false,
        })
    }
}

impl Desktop for Client {
    fn service(&self) -> &Service {
        &self.service
    }

    fn hotkey(&self) -> Result<Value> {
        self.action("GET", "/api/draft/hotkey", None)
    }

    fn copy(&self, nodes: &[Node]) -> Result<()> {
        let mut blocks = Vec::new();
        for node in nodes {
            if let Some(windows) = &node.windows_path {
                blocks.push(json!({"Image":{"Path":node.path.as_ref().unwrap_or(windows),"WindowsPath":windows}}));
            }
            if !blank(&node.note) {
                blocks.push(json!({"Text":node.note}));
            }
        }
        self.action("COPY", "/api/desktop/clipboard", Some(json!(blocks)))?;
        Ok(())
    }

    fn native(&self, request: Request) -> Result<Response> {
        let (path, query) = api::split(&request.url);
        let store = &self.service.timeline;
        match (request.method.as_str(), path) {
            ("GET", "/api/desktop/configuration") => {
                let hotkey: Option<String> = store.option("winui_screenshot_hotkey")?;
                let indicator: Option<Value> = store.option("key_indicator")?;
                let indicator = match indicator {
                    Some(value) => value,
                    None => match std::fs::read(store.root().join("key-indicator.json")) {
                        Ok(bytes) => serde_json::from_slice(&bytes)?,
                        Err(error) if error.kind() == std::io::ErrorKind::NotFound => json!(null),
                        Err(error) => return Err(error.into()),
                    },
                };
                Response::json(
                    json!({"hotkey":hotkey,"indicator":indicator,"isolated":self.service.isolated}),
                )
            }
            ("POST", "/api/desktop/hotkey-preference") => {
                let value: String = request.body()?;
                store.set_option("winui_screenshot_hotkey", value)?;
                Response::json(json!({}))
            }
            ("POST", "/api/desktop/capture-tag") => {
                let name: String = request.body()?;
                Response::json(store.create_capture_tag(&name)?)
            }
            ("POST", "/api/desktop/indicator-preference") => {
                store.set_option("key_indicator", request.body::<Value>()?)?;
                Response::json(json!({}))
            }
            ("GET" | "POST", "/api/desktop/appearance" | "/api/desktop/draft") => {
                let key = if path.ends_with("/appearance") {
                    "winui_appearance"
                } else {
                    "winui_timeline_draft"
                };
                if request.method == "POST" {
                    store.set_option(key, request.body::<Value>()?)?;
                }
                Response::json(store.option::<Value>(key)?)
            }
            ("POST", "/api/desktop/data/backup") => {
                let folder: PathBuf = request.body()?;
                let output = folder.join(format!("Focus Time Backup {}", (now() * 1000.0) as i64));
                store.backup_dataset(&self.service.database, &output)?;
                Response::json(json!({"path":output}))
            }
            ("GET", "/api/desktop/image-base") => {
                let id = query.get("id").context("缺少截图编号")?;
                let version = query.get("v").context("缺少图片版本")?;
                let (_, bytes) = store.image(id, Some(version))?;
                Response::json(STANDARD.encode(bytes))
            }
            ("POST", "/api/draft/hotkey" | "/api/stop")
            | ("GET" | "POST", "/api/draft/key-indicator") => {
                Response::json(self.invoke(&request)?)
            }
            _ => Ok(Response::not_found()),
        }
    }
}

#[derive(Deserialize)]
struct Options {
    root: PathBuf,
    import: Option<PathBuf>,
    port: u16,
    isolated: bool,
    no_collection: bool,
}

#[derive(Deserialize)]
struct Capture {
    id: Option<String>,
    version: Option<String>,
    note: String,
    tag_id: Option<String>,
    marks: Value,
}

// FFI pointers are borrowed only for the duration of the call. The caller
// keeps the handle alive for the entire call, including native callbacks.
unsafe fn parse<T: DeserializeOwned>(text: *const c_char) -> Result<T> {
    ensure!(!text.is_null(), "缺少请求");
    Ok(serde_json::from_slice(
        unsafe { CStr::from_ptr(text) }.to_bytes(),
    )?)
}

fn reply(run: impl FnOnce() -> Result<Response>) -> *mut c_char {
    let response = match catch_unwind(AssertUnwindSafe(run)) {
        Ok(result) => result.unwrap_or_else(Response::failure),
        Err(_) => Response::failure(anyhow::anyhow!("Rust 服务请求异常终止")),
    };
    std::ffi::CString::new(serde_json::to_vec(&response).expect("serializable response"))
        .expect("JSON contains no raw NUL bytes")
        .into_raw()
}

#[unsafe(no_mangle)]
unsafe extern "system" fn focus_open(
    options: *const c_char,
    native: Callback,
    release: Release,
    handle: *mut *mut Client,
) -> *mut c_char {
    unsafe { handle.write(ptr::null_mut()) };
    reply(|| {
        let options: Options = unsafe { parse(options) }?;
        ensure!(options.port > 0, "端口须在 1–65535 范围内");
        // The native indicator samples its own lock-key state on its STA.
        let service = Service::open(
            options.root,
            options.import.as_deref(),
            options.port,
            options.isolated,
            options.no_collection,
            |_| {},
        )?;
        let client = Client {
            service: Arc::new(service),
            native,
            release,
        };
        let network_error = client
            .service
            .start(&client)
            .err()
            .map(|error| error.to_string());
        let result =
            Response::json(json!({"network_error":network_error,"root":client.service.root}))?;
        unsafe { handle.write(Box::into_raw(Box::new(client))) };
        Ok(result)
    })
}

#[unsafe(no_mangle)]
unsafe extern "system" fn focus_request(
    handle: *const Client,
    request: *const c_char,
) -> *mut c_char {
    reply(|| api::dispatch(unsafe { &*handle }, unsafe { parse(request) }?))
}

#[unsafe(no_mangle)]
unsafe extern "system" fn focus_save(
    handle: *const Client,
    meta: *const c_char,
    png: *const u8,
    length: usize,
    base: *const u8,
    base_length: usize,
) -> *mut c_char {
    reply(|| {
        let client = unsafe { &*handle };
        let capture: Capture = unsafe { parse(meta) }?;
        ensure!(
            !png.is_null() && (1..=MAX_IMAGE_BYTES).contains(&length),
            "截图不能超过 24 MiB"
        );
        let png = unsafe { slice::from_raw_parts(png, length) };
        let store = &client.service.timeline;
        if let Some(id) = &capture.id {
            return Response::json(store.annotate(
                id,
                capture.version.as_deref(),
                png,
                Some(&capture.marks),
            )?);
        }
        let editor = if base_length > 0 {
            ensure!(
                !base.is_null() && base_length <= MAX_IMAGE_BYTES,
                "截图底图不能超过 24 MiB"
            );
            Some((
                unsafe { slice::from_raw_parts(base, base_length) },
                &capture.marks,
            ))
        } else {
            None
        };
        let tags: Vec<_> = capture.tag_id.into_iter().collect();
        Response::json(store.create(Creation {
            fields: Fields {
                note: Some(&capture.note),
                tags: Some(&tags),
                ..Fields::default()
            },
            image: Some(ImageData {
                bytes: png,
                mime: "image/png",
                name: "截图.png",
            }),
            at: None,
            retry: None,
            screenshot: true,
            editor,
            new_tag: None,
        })?)
    })
}

#[unsafe(no_mangle)]
unsafe extern "system" fn focus_manage(args: *const c_char) -> *mut c_char {
    reply(|| {
        let args: Vec<String> = unsafe { parse(args) }?;
        Response::json(manage_data::run_args(args.into_iter().map(OsString::from))?)
    })
}

#[unsafe(no_mangle)]
unsafe extern "system" fn focus_close(handle: *mut Client) {
    let client = unsafe { Box::from_raw(handle) };
    client.service.stop();
}

#[unsafe(no_mangle)]
unsafe extern "system" fn focus_free(text: *mut c_char) {
    drop(unsafe { std::ffi::CString::from_raw(text) });
}
