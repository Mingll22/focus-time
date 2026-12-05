mod api;
mod capture_editor;
mod manage_data;
mod network;

use std::{
    env,
    fs::{self, File, OpenOptions},
    io::Write,
    path::{Path, PathBuf},
    sync::{Arc, Mutex, mpsc},
    thread::{self, JoinHandle},
    time::Duration,
};

use anyhow::{Context, Result, ensure};
use focus_time_core::{
    data::{self, FOCUS_DB, TIMELINE},
    now,
    timeline::Timeline,
    tracker::{Changes, InputEvent, Sample, Tracker},
};
use serde::Serialize;
use tauri::{
    AppHandle, Manager, RunEvent, WebviewUrl, WebviewWindowBuilder,
    menu::{MenuBuilder, MenuItemBuilder},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, Shortcut, ShortcutState};
use uuid::Uuid;

use crate::windows::{
    self, capture, clipboard,
    input::{self, Input},
    startup,
};

const MAIN: &str = "main";
const DEFAULT_HOTKEY: &str = "Ctrl+Alt+Shift+S";

struct Options {
    root: Option<PathBuf>,
    hotkey: Option<String>,
    background: bool,
    no_collection: bool,
    port: u16,
    import: Option<PathBuf>,
}

impl Options {
    fn parse() -> Result<Self> {
        let mut options = Self {
            root: None,
            hotkey: None,
            background: false,
            no_collection: false,
            port: 8765,
            import: None,
        };
        let mut arguments = env::args_os().skip(1);
        while let Some(argument) = arguments.next() {
            match argument.to_str() {
                Some("--data-dir") => {
                    options.root = Some(arguments.next().context("缺少数据目录")?.into())
                }
                Some("--import-legacy") => {
                    options.import = Some(arguments.next().context("缺少旧数据库文件")?.into())
                }
                Some("--hotkey") => {
                    options.hotkey = Some(
                        arguments
                            .next()
                            .context("缺少快捷键")?
                            .into_string()
                            .map_err(|_| anyhow::anyhow!("快捷键包含无效字符"))?,
                    )
                }
                Some("--port") => {
                    options.port = arguments
                        .next()
                        .context("缺少端口")?
                        .to_string_lossy()
                        .parse()?
                }
                Some("--background") => options.background = true,
                Some("--no-focus-collector") => options.no_collection = true,
                _ => anyhow::bail!("无法识别的启动参数：{}", argument.to_string_lossy()),
            }
        }
        ensure!(options.port != 0, "端口须在 1–65535 范围内");
        Ok(options)
    }
}

struct Collector {
    tracker: Tracker,
    input: Option<Input>,
    pending: Vec<InputEvent>,
    run: String,
}

impl Collector {
    fn sample(&mut self) -> Result<()> {
        let Some(input) = &self.input else {
            return Ok(());
        };
        let session = input::locked();
        let (idle, mut events, mut error) = input.take();
        if let Err(ref locked_error) = session {
            error = Some(format!("读取 Windows 会话状态：{locked_error:#}"));
        }
        self.pending.append(&mut events);
        if self.pending.len() > 32_768 {
            self.pending.truncate(32_768);
            error = Some("键鼠事件缓冲已满，部分事件未记录".into());
        }
        self.tracker.sample(
            &Sample {
                at: now(),
                mono: input::monotonic(),
                idle: idle.unwrap_or(f64::from(self.tracker.settings().idle_minutes) * 60.0),
                locked: session.unwrap_or(false),
                error: error.as_deref(),
                run: &self.run,
            },
            &self.pending,
        )?;
        self.pending.clear();
        Ok(())
    }

    fn pause(&mut self, pause: bool) -> Result<serde_json::Value> {
        if pause && let Some(input) = &self.input {
            input.set_recording(false);
        }
        let outcome = (|| {
            self.sample()?;
            if self.tracker.settings().paused != pause {
                self.tracker.pause(pause)?;
                self.sample()?;
            }
            Ok(self.tracker.status(now()))
        })();
        if let Some(input) = &self.input {
            input.set_recording(!self.tracker.settings().paused);
        }
        outcome
    }

    fn configure(&mut self, changes: Changes) -> Result<focus_time_core::tracker::Settings> {
        self.sample()?;
        let settings = self.tracker.configure(changes)?;
        self.sample()?;
        Ok(settings)
    }
}

struct Worker {
    stop: mpsc::Sender<()>,
    thread: Option<JoinHandle<()>>,
}

impl Worker {
    fn start(collector: Arc<Mutex<Collector>>, root: PathBuf) -> Result<Self> {
        let (stop, wait) = mpsc::channel();
        let thread = thread::Builder::new()
            .name("focus-collector".into())
            .spawn(move || {
                while let Err(mpsc::RecvTimeoutError::Timeout) =
                    wait.recv_timeout(Duration::from_secs(2))
                {
                    if let Err(error) = collector.lock().unwrap().sample() {
                        log(&root, &format!("采集写入失败：{error:#}"));
                    }
                }
                let mut collector = collector.lock().unwrap();
                if let Some(input) = &collector.input {
                    input.set_recording(false);
                }
                if let Err(error) = collector.sample() {
                    log(&root, &format!("退出时保存采集失败：{error:#}"));
                }
                collector.input.take();
            })?;
        Ok(Self {
            stop,
            thread: Some(thread),
        })
    }
}

impl Drop for Worker {
    fn drop(&mut self) {
        let _ = self.stop.send(());
        if let Some(thread) = self.thread.take() {
            let _ = thread.join();
        }
    }
}

#[derive(Clone, Serialize)]
struct Hotkey {
    available: bool,
    hotkey: String,
    hotkey_registered: bool,
    hotkey_configurable: bool,
    error: Option<String>,
}

struct State {
    root: PathBuf,
    database: PathBuf,
    collector: Arc<Mutex<Collector>>,
    timeline: Arc<Timeline>,
    hotkey: Mutex<Hotkey>,
    worker: Mutex<Option<Worker>>,
    isolated: bool,
    port: u16,
    network: Mutex<network::Network>,
    capture: Mutex<Option<Vec<u8>>>,
    capture_encoding: std::sync::atomic::AtomicBool,
    main_opening: std::sync::atomic::AtomicBool,
    indicator: Mutex<windows::indicator::Indicator>,
    _lock: File,
}

fn log(root: &Path, message: &str) {
    if let Ok(mut file) = OpenOptions::new()
        .append(true)
        .create(true)
        .open(root.join("desktop.log"))
    {
        let _ = writeln!(file, "{:.3} {message}", now());
    }
}

fn show_main(app: &AppHandle) -> Result<()> {
    use std::sync::atomic::Ordering;
    if let Some(window) = app.get_webview_window(MAIN) {
        if window.is_minimized()? {
            window.unminimize()?;
        }
        if window.is_visible()? {
            window.set_focus()?;
        }
        return Ok(());
    }
    if app
        .state::<State>()
        .main_opening
        .swap(true, Ordering::AcqRel)
    {
        return Ok(());
    }
    let app = app.clone();
    // WebView2 creates its controller asynchronously through the Windows
    // message pump. A tray callback must return before the builder can wait.
    tauri::async_runtime::spawn_blocking(move || {
        let outcome = build_main(&app);
        app.state::<State>()
            .main_opening
            .store(false, Ordering::Release);
        if let Err(error) = outcome {
            windows::show_error(&format!("{error:#}"));
        }
    });
    Ok(())
}

fn build_main(app: &AppHandle) -> Result<()> {
    let state = app.state::<State>();
    let dark = state.timeline.option("dark_frame")?.unwrap_or(false);
    WebviewWindowBuilder::new(app, MAIN, WebviewUrl::App("index.html".into()))
        .title("Focus Time")
        .inner_size(1200.0, 820.0)
        .min_inner_size(860.0, 640.0)
        .data_directory(state.root.join("webview"))
        .visible(false)
        .background_color(window_background(dark))
        .browser_accelerator_keys(false)
        .on_navigation(|url| {
            matches!(url.scheme(), "tauri") || url.host_str() == Some("tauri.localhost")
        })
        .on_page_load(move |window, payload| {
            if matches!(payload.event(), tauri::webview::PageLoadEvent::Finished) {
                show_loaded(window, dark);
            }
        })
        .build()?;
    Ok(())
}

fn show_loaded(window: tauri::WebviewWindow, dark: bool) {
    let result = (|| -> Result<()> {
        if !window.is_visible()? {
            let owner = window.clone();
            window.with_webview(move |webview| {
                let configured = unsafe {
                    webview
                        .controller()
                        .CoreWebView2()
                        .and_then(|core| core.Settings())
                        .and_then(|settings| settings.SetAreDefaultContextMenusEnabled(false))
                };
                if let Err(error) = configured {
                    log(
                        &owner.app_handle().state::<State>().root,
                        &format!("无法关闭 WebView2 默认菜单：{error}"),
                    );
                }
            })?;
            let state = window.app_handle().state::<State>();
            windows::frame::style(
                window.hwnd()?.0 as _,
                state.timeline.option("dark_frame")?.unwrap_or(dark),
            );
            window.show()?;
            window.set_focus()?;
        }
        Ok(())
    })();
    if let Err(error) = result {
        log(
            &window.app_handle().state::<State>().root,
            &format!("显示 Focus Time 窗口失败：{error}"),
        );
    }
}

fn window_background(dark: bool) -> tauri::webview::Color {
    if dark {
        tauri::webview::Color(25, 33, 30, 255)
    } else {
        tauri::webview::Color(245, 246, 244, 255)
    }
}

fn normalize_shortcut(value: &str) -> Result<String> {
    ensure!(value.len() <= 48, "截图快捷键无效");
    let parts: Vec<_> = value
        .split('+')
        .map(|part| part.trim().to_ascii_uppercase())
        .collect();
    let (key, modifiers) = parts.split_last().context("截图快捷键无效")?;
    let mut canonical = Vec::new();
    for (upper, title) in [("CTRL", "Ctrl"), ("ALT", "Alt"), ("SHIFT", "Shift")] {
        let count = modifiers
            .iter()
            .filter(|part| part.as_str() == upper)
            .count();
        ensure!(count <= 1, "每个修饰键只写一次");
        if count != 0 {
            canonical.push(title);
        }
    }
    ensure!(
        canonical.len() == modifiers.len()
            && (canonical.contains(&"Ctrl") || canonical.contains(&"Alt")),
        "请使用 Ctrl 或 Alt，可搭配 Shift"
    );
    let valid = key.len() == 1 && key.as_bytes()[0].is_ascii_alphanumeric()
        || key
            .strip_prefix('F')
            .and_then(|n| n.parse::<u8>().ok())
            .is_some_and(|n| (1..=24).contains(&n) && n != 12 && key == &format!("F{n}"));
    ensure!(valid, "主键须为 A–Z、0–9 或 F1–F24（F12 为系统保留键）");
    canonical.push(key);
    Ok(canonical.join("+"))
}

fn set_hotkey(app: &AppHandle, value: &str, persist: bool) -> Result<Hotkey> {
    let key = normalize_shortcut(value)?;
    let state = app.state::<State>();
    let mut status = state.hotkey.lock().unwrap();
    if status.hotkey == key && status.hotkey_registered {
        return Ok(status.clone());
    }
    let plugin = app.global_shortcut();
    plugin.register(key.as_str())?;
    if persist && let Err(error) = state.timeline.set_option("screenshot_hotkey", &key) {
        plugin.unregister(key.as_str())?;
        return Err(error);
    }
    if status.hotkey_registered {
        if let Err(error) = plugin.unregister(status.hotkey.as_str()) {
            plugin.unregister(key.as_str())?;
            return Err(error.into());
        }
    }
    status.hotkey = key;
    status.hotkey_registered = true;
    status.error = None;
    Ok(status.clone())
}

fn copy(app: &AppHandle, ids: &[String], mark_read: bool) -> Result<serde_json::Value> {
    let state = app.state::<State>();
    let nodes = state.timeline.select(ids)?;
    let revisions: serde_json::Map<String, serde_json::Value> = nodes
        .iter()
        .map(|node| (node.id.clone(), serde_json::Value::from(node.note_revision)))
        .collect();
    clipboard::copy(windows::clipboard_owner()?, &state.timeline, &nodes)?;
    if mark_read {
        state.timeline.mark_copied(&nodes)?;
    }
    Ok(serde_json::json!({"copied":true,"note_revisions":revisions}))
}

fn start_capture(app: &AppHandle, pin: bool) -> Result<()> {
    use std::sync::atomic::Ordering;
    if let Some(window) = app.get_webview_window("capture") {
        window.set_focus()?;
        return Ok(());
    }
    if app
        .state::<State>()
        .capture_encoding
        .load(Ordering::Relaxed)
    {
        return Ok(());
    }
    let app = app.clone();
    capture::select(move |image| {
        let image = match image {
            Ok(image) => image,
            Err(error) => {
                windows::show_error(&format!("{error:#}"));
                return;
            }
        };
        if pin {
            if let Err(error) = capture::pin(image) {
                windows::show_error(&format!("{error:#}"));
            }
            return;
        }
        app.state::<State>()
            .capture_encoding
            .store(true, Ordering::Relaxed);
        tauri::async_runtime::spawn_blocking(move || {
            let outcome =
                capture::encode(&image).and_then(|bytes| capture_editor::show(&app, bytes));
            app.state::<State>()
                .capture_encoding
                .store(false, Ordering::Relaxed);
            if let Err(error) = outcome {
                windows::show_error(&format!("{error:#}"));
            }
        });
    })
}

fn wsl_path(path: &Path) -> Option<String> {
    let windows = path.to_str()?;
    let mapped = windows::wsl_path("-u", windows).ok()?;
    mapped.starts_with('/').then_some(mapped)
}

fn key_toggle(app: &AppHandle, key: u32) {
    let Some(state) = app.try_state::<State>() else {
        return;
    };
    let settings = *state.indicator.lock().unwrap();
    if settings.enabled {
        let app_for_log = app.clone();
        let _ = app.run_on_main_thread(move || {
            use windows_sys::Win32::UI::Input::KeyboardAndMouse::GetKeyState;
            let on = unsafe { GetKeyState(key as i32) } & 1 != 0;
            let name = match key {
                0x14 => "Caps Lock",
                0x90 => "Num Lock",
                _ => "Scroll Lock",
            };
            let text = format!("{name} · {}", if on { "开启" } else { "关闭" });
            if let Err(error) = capture::indicator(text, settings) {
                log(&app_for_log.state::<State>().root, &format!("{error:#}"));
            }
        });
    }
}

fn setup(app: &mut tauri::App, options: Options) -> Result<()> {
    let isolated = options.root.is_some();
    let root = options.root.unwrap_or(app.path().app_local_data_dir()?);
    if let Some(source) = options.import {
        data::import_legacy(&source, &root)?;
    }
    fs::create_dir_all(&root)?;
    let root = fs::canonicalize(root)?;
    let root = PathBuf::from(root.to_string_lossy().trim_start_matches(r"\\?\"));
    let lock = OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .open(root.join("desktop.lock"))?;
    lock.try_lock().context("此数据目录已有 Focus Time 实例")?;
    let database = root.join(FOCUS_DB);
    let tracker = Tracker::open(&database)?;
    let mut timeline = Timeline::open(&root.join(TIMELINE))?;
    timeline.set_wsl_images(wsl_path(&timeline.root().join("images")));
    let hotkey = options
        .hotkey
        .or(timeline.option::<String>("screenshot_hotkey")?)
        .or_else(|| {
            fs::read_to_string(timeline.root().join("screenshot-hotkey.txt"))
                .ok()
                .map(|value| value.trim().to_owned())
        })
        .unwrap_or_else(|| DEFAULT_HOTKEY.to_owned());
    let indicator = match timeline.option::<windows::indicator::Indicator>("key_indicator")? {
        Some(settings) => settings,
        None => {
            windows::indicator::Indicator::read_legacy(&timeline.root().join("key-indicator.json"))?
        }
    };
    let input = if options.no_collection {
        None
    } else {
        let handle = app.handle().clone();
        Some(Input::start(!tracker.settings().paused, move |key| {
            key_toggle(&handle, key)
        })?)
    };
    let collector = Arc::new(Mutex::new(Collector {
        tracker,
        input,
        pending: Vec::new(),
        run: Uuid::new_v4().simple().to_string(),
    }));
    collector.lock().unwrap().sample()?;
    let worker = if options.no_collection {
        None
    } else {
        Some(Worker::start(collector.clone(), root.clone())?)
    };
    let network = network::Network::new(&timeline)?;
    app.manage(State {
        root: root.clone(),
        database,
        collector,
        timeline: Arc::new(timeline),
        worker: Mutex::new(worker),
        hotkey: Mutex::new(Hotkey {
            hotkey: hotkey.clone(),
            available: true,
            hotkey_registered: false,
            hotkey_configurable: true,
            error: None,
        }),
        isolated,
        port: options.port,
        network: Mutex::new(network),
        capture: Mutex::new(None),
        capture_encoding: false.into(),
        main_opening: false.into(),
        indicator: Mutex::new(indicator),
        _lock: lock,
    });
    if let Err(error) = app
        .state::<State>()
        .network
        .lock()
        .unwrap()
        .start(app.handle(), options.port)
    {
        log(&root, &format!("{error:#}"));
        windows::show_error(&format!("{error:#}"));
    }
    if let Err(error) = set_hotkey(app.handle(), &hotkey, false) {
        app.state::<State>().hotkey.lock().unwrap().error =
            Some(format!("截图快捷键注册失败：{error}"));
    }
    if !isolated && let Err(error) = startup::register_recovery() {
        log(&root, &error.to_string());
    }
    let open = MenuItemBuilder::with_id("open", "打开 Focus Time").build(app)?;
    let screenshot = MenuItemBuilder::with_id("capture", "截图").build(app)?;
    let pin = MenuItemBuilder::with_id("pin", "截图并置顶").build(app)?;
    let quit = MenuItemBuilder::with_id("quit", "退出 Focus Time").build(app)?;
    let menu = MenuBuilder::new(app)
        .items(&[&open, &screenshot, &pin])
        .separator()
        .item(&quit)
        .build()?;
    let mut tray = TrayIconBuilder::with_id("focus-time")
        .tooltip("Focus Time")
        .menu(&menu)
        .show_menu_on_left_click(false);
    if let Some(icon) = app.default_window_icon() {
        tray = tray.icon(icon.clone());
    }
    tray.on_menu_event(|app, event| {
        let outcome = match event.id().as_ref() {
            "open" => show_main(app),
            "capture" => start_capture(app, false),
            "pin" => start_capture(app, true),
            "quit" => {
                app.exit(0);
                Ok(())
            }
            _ => Ok(()),
        };
        if let Err(error) = outcome {
            windows::show_error(&format!("{error:#}"));
        }
    })
    .on_tray_icon_event(|tray, event| {
        if matches!(
            event,
            TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            }
        ) && let Err(error) = show_main(tray.app_handle())
        {
            windows::show_error(&format!("{error:#}"));
        }
    })
    .build(app)?;
    if !options.background {
        show_main(app.handle())?;
    }
    Ok(())
}

pub fn run() -> Result<()> {
    if manage_data::run()? {
        return Ok(());
    }
    let options = Options::parse()?;
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(|app, _shortcut: &Shortcut, event| {
                    if event.state() == ShortcutState::Pressed
                        && let Err(error) = start_capture(app, false)
                    {
                        windows::show_error(&format!("{error:#}"));
                    }
                })
                .build(),
        )
        .invoke_handler(tauri::generate_handler![
            api::desktop_request,
            capture_editor::close_capture
        ])
        .register_asynchronous_uri_scheme_protocol("focus-image", api::image_protocol)
        .setup(move |app| setup(app, options).map_err(Into::into))
        .build(tauri::generate_context!())?
        .run(|app, event| match event {
            RunEvent::ExitRequested {
                code: None, api, ..
            } => api.prevent_exit(),
            RunEvent::Exit => {
                if let Some(state) = app.try_state::<State>() {
                    state.network.lock().unwrap().stop();
                    state.worker.lock().unwrap().take();
                }
            }
            _ => (),
        });
    Ok(())
}
