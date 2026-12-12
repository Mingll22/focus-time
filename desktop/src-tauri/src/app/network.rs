use std::{
    net::{Ipv4Addr, TcpListener},
    sync::Arc,
};

use anyhow::{Context, Result};
use axum::{
    Router,
    body::{Body, to_bytes},
    extract::{Request, State as AxumState},
    http::{HeaderMap, Method, StatusCode, header},
    middleware::{self, Next},
    response::{IntoResponse, Response},
};
use base64::{Engine, engine::general_purpose::STANDARD};
use focus_time_core::{
    mcp::{self, Mcp},
    timeline::{MAX_IMAGE_BYTES, Timeline},
};
use rmcp::transport::streamable_http_server::{
    StreamableHttpServerConfig, StreamableHttpService, session::local::LocalSessionManager,
};
use serde_json::{Value, json};
use subtle::ConstantTimeEq;
use tauri::{AppHandle, Manager};
use tokio_util::sync::CancellationToken;
use uuid::Uuid;

use super::{State, api, log};

pub struct Network {
    pub browser: bool,
    token: Option<String>,
    shutdown: Option<CancellationToken>,
}

impl Network {
    pub fn new(timeline: &Timeline) -> Result<Self> {
        Ok(Self {
            browser: timeline.option("browser_enabled")?.unwrap_or(false),
            token: timeline.mcp_token()?,
            shutdown: None,
        })
    }

    fn prepare_listener(&self, port: u16) -> Result<Option<TcpListener>> {
        if self.shutdown.is_some() {
            return Ok(None);
        }
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, port))
            .with_context(|| format!("无法监听 127.0.0.1:{port}"))?;
        listener.set_nonblocking(true)?;
        Ok(Some(listener))
    }

    pub fn start(&mut self, app: &AppHandle, port: u16) -> Result<()> {
        if self.browser || self.token.is_some() {
            let listener = self.prepare_listener(port)?;
            self.apply_listener(app, listener, port)?;
        }
        Ok(())
    }

    pub fn browser(&mut self, app: &AppHandle, enabled: bool) -> Result<Value> {
        let state = app.state::<State>();
        let listener = if enabled {
            self.prepare_listener(state.port)?
        } else {
            None
        };
        self.apply_listener(app, listener, state.port)?;
        if let Err(error) = state.timeline.set_option("browser_enabled", enabled) {
            if !self.browser && self.token.is_none() {
                self.stop();
            }
            return Err(error);
        }
        self.browser = enabled;
        if !enabled && self.token.is_none() {
            self.stop();
        }
        Ok(self.browser_info(state.port))
    }

    pub fn browser_info(&self, port: u16) -> Value {
        json!({"enabled":self.browser,"url":format!("http://127.0.0.1:{port}/")})
    }

    pub fn mcp(&mut self, app: &AppHandle, enabled: bool) -> Result<Value> {
        let state = app.state::<State>();
        let listener = if enabled {
            self.prepare_listener(state.port)?
        } else {
            None
        };
        self.apply_listener(app, listener, state.port)?;
        let token = enabled.then(|| {
            self.token.clone().unwrap_or_else(|| {
                format!("{}{}", Uuid::new_v4().simple(), Uuid::new_v4().simple())
            })
        });
        if let Err(error) = state.timeline.set_mcp_token(token.as_deref()) {
            if !self.browser && self.token.is_none() {
                self.stop();
            }
            return Err(error);
        }
        self.token = token;
        if !enabled && !self.browser {
            self.stop();
        }
        mcp::preferences(&state.timeline, &origin(state.port))
    }

    pub fn stop(&mut self) {
        if let Some(token) = self.shutdown.take() {
            token.cancel();
        }
    }

    fn apply_listener(
        &mut self,
        app: &AppHandle,
        listener: Option<TcpListener>,
        port: u16,
    ) -> Result<()> {
        let Some(listener) = listener else {
            return Ok(());
        };
        let listener = {
            let handle = tauri::async_runtime::handle();
            let _guard = handle.inner().enter();
            tokio::net::TcpListener::from_std(listener)?
        };
        let app = app.clone();
        let shutdown = CancellationToken::new();
        let router = router(app.clone(), port, shutdown.clone());
        let end = shutdown.clone();
        tauri::async_runtime::spawn(async move {
            if let Err(error) = axum::serve(listener, router)
                .with_graceful_shutdown(end.cancelled_owned())
                .await
                && let Some(state) = app.try_state::<State>()
            {
                log(&state.root, &format!("本机访问服务已停止：{error}"));
            }
        });
        self.shutdown = Some(shutdown);
        Ok(())
    }
}

pub fn origin(port: u16) -> String {
    format!("http://127.0.0.1:{port}")
}

fn router(app: AppHandle, port: u16, shutdown: CancellationToken) -> Router {
    let state = app.state::<State>();
    let timeline = state.timeline.clone();
    let authority = format!("127.0.0.1:{port}");
    let host = origin(port);
    let server = StreamableHttpService::new(
        move || {
            Ok(Mcp {
                timeline: Arc::clone(&timeline),
                origin: host.clone(),
            })
        },
        Arc::new(LocalSessionManager::default()),
        StreamableHttpServerConfig::default()
            .with_legacy_session_mode(false)
            .with_json_response(true)
            .with_max_request_body_bytes(mcp::MAX_REQUEST_BYTES)
            .with_allowed_hosts([authority])
            .with_allowed_origins([origin(port)])
            .with_cancellation_token(shutdown),
    );
    Router::new()
        .route_service("/mcp", server)
        .fallback(browser_request)
        .with_state(app.clone())
        .layer(middleware::from_fn_with_state(app, validate))
}

fn exact_or_absent(
    headers: &HeaderMap,
    name: header::HeaderName,
    expected: &str,
    required: bool,
) -> bool {
    let mut values = headers.get_all(name).iter();
    match values.next() {
        Some(value) => value.as_bytes() == expected.as_bytes() && values.next().is_none(),
        None => !required,
    }
}

fn authenticated(headers: &HeaderMap, token: &str) -> bool {
    let mut auth = headers.get_all(header::AUTHORIZATION).iter();
    let supplied = auth
        .next()
        .and_then(|value| value.as_bytes().strip_prefix(b"Bearer "));
    auth.next().is_none()
        && supplied.is_some_and(|supplied| bool::from(supplied.ct_eq(token.as_bytes())))
}

async fn validate(AxumState(app): AxumState<AppHandle>, request: Request, next: Next) -> Response {
    let state = app.state::<State>();
    let port = state.port;
    let path = request.uri().path();
    let headers = request.headers();
    if !exact_or_absent(headers, header::HOST, &format!("127.0.0.1:{port}"), true)
        || !exact_or_absent(headers, header::ORIGIN, &origin(port), false)
        || headers
            .get("sec-fetch-site")
            .is_some_and(|value| !matches!(value.as_bytes(), b"none" | b"same-origin"))
    {
        return StatusCode::FORBIDDEN.into_response();
    }
    {
        let network = state.network.lock().unwrap();
        let mcp_image = path.starts_with("/api/draft/images/") && !network.browser;
        if path == "/mcp" || mcp_image {
            let Some(token) = &network.token else {
                return StatusCode::NOT_FOUND.into_response();
            };
            if !authenticated(headers, token) {
                return (
                    StatusCode::UNAUTHORIZED,
                    [(header::WWW_AUTHENTICATE, "Bearer")],
                )
                    .into_response();
            }
            if path == "/mcp" {
                if request.method() != Method::POST {
                    return (StatusCode::METHOD_NOT_ALLOWED, [(header::ALLOW, "POST")])
                        .into_response();
                }
                if headers.get("mcp-protocol-version").is_some_and(|value| {
                    value
                        .to_str()
                        .map_or(true, |version| !mcp::VERSIONS.contains(&version))
                }) {
                    return StatusCode::BAD_REQUEST.into_response();
                }
            }
        } else if !network.browser {
            return StatusCode::NOT_FOUND.into_response();
        }
    }
    let mut response = next.run(request).await;
    response.headers_mut().insert(
        header::CACHE_CONTROL,
        header::HeaderValue::from_static("no-store"),
    );
    response.headers_mut().insert(
        header::X_CONTENT_TYPE_OPTIONS,
        header::HeaderValue::from_static("nosniff"),
    );
    response
}

async fn browser_request(AxumState(app): AxumState<AppHandle>, request: Request) -> Response {
    let (parts, body) = request.into_parts();
    let path = parts.uri.path();
    if path.starts_with("/api/desktop/") {
        return StatusCode::NOT_FOUND.into_response();
    }
    if parts.method == Method::GET {
        if let Some(name) = path.strip_prefix("/api/draft/images/") {
            let query = api::split(
                parts
                    .uri
                    .path_and_query()
                    .map(|value| value.as_str())
                    .unwrap_or(path),
            )
            .1;
            let name = name.to_owned();
            return match tokio::task::spawn_blocking(move || {
                app.state::<State>()
                    .timeline
                    .image(&name, query.get("editor").map(String::as_str))
            })
            .await
            {
                Ok(Ok((mime, bytes))) => ([(header::CONTENT_TYPE, mime)], bytes).into_response(),
                _ => StatusCode::NOT_FOUND.into_response(),
            };
        }
        if !path.starts_with("/api/") {
            return asset(path);
        }
    } else if parts.method != Method::POST {
        return StatusCode::METHOD_NOT_ALLOWED.into_response();
    }
    let mime = parts
        .headers
        .get(header::CONTENT_TYPE)
        .and_then(|value| value.to_str().ok())
        .and_then(|mime| mime.split(';').next())
        .map(|mime| mime.trim().to_ascii_lowercase());
    let binary = mime.as_ref().is_some_and(|mime| {
        matches!(
            mime.as_str(),
            "image/png" | "image/jpeg" | "image/gif" | "image/bmp" | "image/x-ms-bmp"
        )
    });
    let accepted = if binary {
        matches!(path, "/api/draft/import" | "/api/draft/uploads")
            || path == "/api/draft/timeline/image" && mime.as_deref() == Some("image/png")
    } else {
        path != "/api/draft/uploads" && mime.as_deref() == Some("application/json")
    };
    if parts.method == Method::POST && !accepted {
        return (
            StatusCode::UNSUPPORTED_MEDIA_TYPE,
            axum::Json(json!({
                "error":"不支持此接口的请求格式"
            })),
        )
            .into_response();
    }
    let limit = if binary {
        MAX_IMAGE_BYTES
    } else if path == "/api/draft/timeline/image" {
        MAX_IMAGE_BYTES.div_ceil(3) * 4 + 2 * 1024 * 1024 + 1024
    } else if matches!(
        path,
        "/api/draft/timeline/create" | "/api/draft/timeline/note" | "/api/draft/import"
    ) {
        512 * 1024
    } else {
        64 * 1024
    };
    let Ok(body) = to_bytes(body, limit).await else {
        return (
            StatusCode::PAYLOAD_TOO_LARGE,
            axum::Json(json!({
                "error":"请求体过大"
            })),
        )
            .into_response();
    };
    let content = if binary {
        Some(STANDARD.encode(body))
    } else if !body.is_empty() {
        let Ok(text) = std::str::from_utf8(&body) else {
            return (
                StatusCode::BAD_REQUEST,
                axum::Json(json!({
                    "error":"请求体须为 UTF-8"
                })),
            )
                .into_response();
        };
        Some(text.to_owned())
    } else {
        None
    };
    let request = api::Request {
        method: parts.method.to_string(),
        url: parts.uri.to_string(),
        mime,
        note: parts
            .headers
            .get("x-focus-note")
            .and_then(|value| value.to_str().ok())
            .map(str::to_owned),
        body: content,
        binary,
    };
    match tokio::task::spawn_blocking(move || {
        api::dispatch(&app, request).unwrap_or_else(api::Response::failure)
    })
    .await
    {
        Ok(output) => {
            let mut response = Response::new(Body::from(output.body));
            *response.status_mut() =
                StatusCode::from_u16(output.status).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR);
            if let Ok(mime) = output.mime.parse() {
                response.headers_mut().insert(header::CONTENT_TYPE, mime);
            }
            response
        }
        Err(_) => StatusCode::INTERNAL_SERVER_ERROR.into_response(),
    }
}

fn asset(path: &str) -> Response {
    let (mime, bytes): (&str, &'static [u8]) = match path {
        "/" | "/index.html" => (
            "text/html; charset=utf-8",
            include_bytes!("../../../../web/index.html"),
        ),
        "/desktop-transport.js" => (
            "text/javascript; charset=utf-8",
            include_bytes!("../../../../web/desktop-transport.js"),
        ),
        "/locale.js" => (
            "text/javascript; charset=utf-8",
            include_bytes!("../../../../web/locale.js"),
        ),
        "/app.js" => (
            "text/javascript; charset=utf-8",
            include_bytes!("../../../../web/app.js"),
        ),
        "/hotkey-settings.js" => (
            "text/javascript; charset=utf-8",
            include_bytes!("../../../../web/hotkey-settings.js"),
        ),
        "/draft.js" => (
            "text/javascript; charset=utf-8",
            include_bytes!("../../../../web/draft.js"),
        ),
        "/screenshot_editor.js" => (
            "text/javascript; charset=utf-8",
            include_bytes!("../../../../web/screenshot_editor.js"),
        ),
        "/vendor/markdown-it.js" => (
            "text/javascript; charset=utf-8",
            include_bytes!("../../../../web/vendor/markdown-it.js"),
        ),
        "/styles.css" => (
            "text/css; charset=utf-8",
            include_bytes!("../../../../web/styles.css"),
        ),
        "/favicon.svg" => (
            "image/svg+xml",
            include_bytes!("../../../../web/favicon.svg"),
        ),
        _ => return StatusCode::NOT_FOUND.into_response(),
    };
    ([
        (header::CONTENT_TYPE, mime),
        (header::CONTENT_SECURITY_POLICY, "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"),
    ], bytes).into_response()
}
