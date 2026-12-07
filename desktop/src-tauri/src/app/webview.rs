use std::{
    sync::{
        Arc, Mutex,
        atomic::{AtomicBool, Ordering},
    },
    time::Duration,
};

use anyhow::{Context, Result};
use tauri::{
    AppHandle, Manager, WebviewUrl, WebviewWindow, WebviewWindowBuilder, WindowEvent,
    async_runtime::{self, JoinHandle},
    webview::ScrollBarStyle,
};
use webview2_com::{
    ContextMenuRequestedEventHandler,
    Microsoft::Web::WebView2::Win32::{
        COREWEBVIEW2_MEMORY_USAGE_TARGET_LEVEL_LOW, COREWEBVIEW2_MEMORY_USAGE_TARGET_LEVEL_NORMAL,
        COREWEBVIEW2_PROCESS_FAILED_KIND_BROWSER_PROCESS_EXITED,
        COREWEBVIEW2_PROCESS_FAILED_KIND_RENDER_PROCESS_EXITED, COREWEBVIEW2_PROCESS_KIND,
        COREWEBVIEW2_PROCESS_KIND_BROWSER, COREWEBVIEW2_PROCESS_KIND_GPU,
        COREWEBVIEW2_PROCESS_KIND_UTILITY, COREWEBVIEW2_WEB_ERROR_STATUS, ICoreWebView2,
        ICoreWebView2_2, ICoreWebView2_11, ICoreWebView2_19,
        ICoreWebView2ContextMenuRequestedEventArgs, ICoreWebView2Environment8,
        ICoreWebView2NavigationCompletedEventArgs2, ICoreWebView2ProcessFailedEventArgs2,
    },
    NavigationCompletedEventHandler, ProcessFailedEventHandler, take_pwstr,
};
use windows_core::{BOOL, HSTRING, Interface, PWSTR};
use windows_sys::Win32::{
    Foundation::CloseHandle,
    System::{
        ProcessStatus::K32EmptyWorkingSet,
        Threading::{OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION, PROCESS_SET_QUOTA},
    },
    UI::WindowsAndMessaging::IsIconic,
};

use super::{MAIN, State, log, windows};

pub(super) const CAPTURE: &str = "capture";

const MINIMIZED_TRIM_DELAY: Duration = Duration::from_secs(8);

const STARTUP_GUARD: &str = r#"
(() => {
    if (location.hostname !== 'tauri.localhost') return;
    let failure;
    addEventListener('error', event => {
        const asset = event.target;
        if (asset instanceof HTMLScriptElement || asset instanceof HTMLLinkElement && asset.rel === 'stylesheet') {
            failure ??= '无法加载 ' + (asset.src || asset.href);
        } else if (event.message) {
            failure ??= event.message;
        }
        if (failure) window.focusStartupFailed = true;
    }, true);
    document.addEventListener('DOMContentLoaded', () => {
        if (failure || !window.focusWindowMounted) {
            window.focusStartupFailed = true;
            void window.__TAURI__.core.invoke('desktop_startup_failed', {
                cause: failure || window.focusStartupError || '应用页面未能初始化',
            });
        }
    }, {once:true});
})();
"#;

pub(super) fn build(app: &AppHandle, label: &str) -> Result<WebviewWindow> {
    let state = app.state::<State>();
    let dark = state.timeline.option("dark_frame")?.unwrap_or(false);
    let (title, width, height, min_width, min_height) = if label == MAIN {
        ("Focus Time", 1200.0, 820.0, 860.0, 640.0)
    } else {
        ("Focus Time 截图", 1040.0, 760.0, 580.0, 440.0)
    };
    let page = if label == MAIN {
        "/index.html"
    } else {
        "/capture.html"
    };
    let window = WebviewWindowBuilder::new(
        app,
        label,
        WebviewUrl::CustomProtocol("about:blank".parse()?),
    )
    .title(title)
    .inner_size(width, height)
    .min_inner_size(min_width, min_height)
    .data_directory(state.root.join("webview"))
    .visible(false)
    .background_color(background(dark))
    .browser_accelerator_keys(false)
    .scroll_bar_style(ScrollBarStyle::FluentOverlay)
    .initialization_script(STARTUP_GUARD)
    .on_navigation(move |url| {
        url.as_str() == "about:blank"
            || url.scheme() == "http"
                && url.host_str() == Some("tauri.localhost")
                && url.path() == page
    })
    .build()?;
    if label == MAIN {
        watch_minimization(&window);
    }
    Ok(window)
}

fn is_minimized(window: &WebviewWindow) -> bool {
    window
        .hwnd()
        .is_ok_and(|hwnd| unsafe { IsIconic(hwnd.0 as _) } != 0)
}

fn watch_minimization(window: &WebviewWindow) {
    let owner = window.clone();
    let scheduled = Mutex::new(None::<JoinHandle<()>>);
    window.on_window_event(move |event| match event {
        WindowEvent::Resized(_) | WindowEvent::Focused(true) => {
            let mut pending = scheduled.lock().unwrap();
            if is_minimized(&owner) {
                if pending.is_none() {
                    set_low_memory_target(&owner, true);
                    let owner = owner.clone();
                    *pending = Some(async_runtime::spawn(async move {
                        tokio::time::sleep(MINIMIZED_TRIM_DELAY).await;
                        trim_background_processes(&owner);
                    }));
                }
            } else if let Some(job) = pending.take() {
                job.abort();
                set_low_memory_target(&owner, false);
            }
        }
        WindowEvent::Destroyed => {
            if let Some(job) = scheduled.lock().unwrap().take() {
                job.abort();
            }
        }
        _ => {}
    });
}

fn set_low_memory_target(window: &WebviewWindow, minimized: bool) {
    let owner = window.clone();
    let _ = window.with_webview(move |webview| {
        let Ok(core) = (unsafe { webview.controller().CoreWebView2() })
            .and_then(|core| core.cast::<ICoreWebView2_19>())
        else {
            return;
        };
        let target = if minimized {
            COREWEBVIEW2_MEMORY_USAGE_TARGET_LEVEL_LOW
        } else {
            COREWEBVIEW2_MEMORY_USAGE_TARGET_LEVEL_NORMAL
        };
        if let Err(error) = unsafe { core.SetMemoryUsageTargetLevel(target) } {
            log(
                &owner.state::<State>().root,
                &format!("调整 WebView2 工作集目标失败：{error}"),
            );
        }
    });
}

fn trim_background_processes(window: &WebviewWindow) {
    let owner = window.clone();
    let _ = window.with_webview(move |webview| {
        // The capture editor shares this environment and can still be interactive.
        if !is_minimized(&owner) || owner.app_handle().get_webview_window(CAPTURE).is_some() {
            return;
        }
        let result = (|| -> windows_core::Result<()> {
            let core = unsafe { webview.controller().CoreWebView2() }?;
            let environment = unsafe { core.cast::<ICoreWebView2_2>()?.Environment() }?
                .cast::<ICoreWebView2Environment8>()?;
            let processes = unsafe { environment.GetProcessInfos() }?;
            let mut count = 0;
            unsafe { processes.Count(&mut count) }?;
            for index in 0..count {
                let process = unsafe { processes.GetValueAtIndex(index) }?;
                let mut kind = COREWEBVIEW2_PROCESS_KIND::default();
                unsafe { process.Kind(&mut kind) }?;
                if matches!(
                    kind,
                    COREWEBVIEW2_PROCESS_KIND_BROWSER
                        | COREWEBVIEW2_PROCESS_KIND_GPU
                        | COREWEBVIEW2_PROCESS_KIND_UTILITY
                ) {
                    let mut pid = 0;
                    unsafe { process.ProcessId(&mut pid) }?;
                    if pid > 0 {
                        unsafe {
                            let handle = OpenProcess(
                                PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_SET_QUOTA,
                                0,
                                pid as u32,
                            );
                            if !handle.is_null() {
                                K32EmptyWorkingSet(handle);
                                CloseHandle(handle);
                            }
                        }
                    }
                }
            }
            Ok(())
        })();
        if let Err(error) = result {
            log(
                &owner.state::<State>().root,
                &format!("回收后台 WebView2 工作集失败：{error}"),
            );
        }
    });
}

pub(super) fn load(window: &WebviewWindow) -> Result<()> {
    let owner = window.clone();
    if let Err(error) = window.with_webview(move |webview| {
        // Configure the controller on its owning thread before any app navigation.
        let result = (|| -> Result<()> {
            let core = unsafe { webview.controller().CoreWebView2() }?;
            configure(&core, &owner)?;
            let url = if owner.label() == MAIN {
                "http://tauri.localhost/index.html"
            } else {
                "http://tauri.localhost/capture.html"
            };
            unsafe { core.Navigate(&HSTRING::from(url)) }?;
            Ok(())
        })();
        if let Err(error) = result {
            fail(owner, format!("初始化 WebView2：{error:#}"));
        }
    }) {
        window.destroy().context("销毁未初始化的窗口")?;
        return Err(error.into());
    }
    Ok(())
}

fn configure(core: &ICoreWebView2, window: &WebviewWindow) -> Result<()> {
    let root = window.app_handle().state::<State>().root.clone();
    let pending_failure = Arc::new(AtomicBool::new(false));
    let fail_window = {
        let window = window.clone();
        move |cause| {
            if !pending_failure.swap(true, Ordering::AcqRel) {
                fail(window.clone(), cause);
            }
        }
    };
    let nav_failed = fail_window.clone();
    unsafe {
        let settings = core.Settings()?;
        settings.SetIsBuiltInErrorPageEnabled(false)?;
        // The event needs default menus enabled. It suppresses ordinary menus and
        // leaves a short list of native edit commands for editable fields.
        settings.SetAreDefaultContextMenusEnabled(true)?;
        core.cast::<ICoreWebView2_11>()?.add_ContextMenuRequested(
            &ContextMenuRequestedEventHandler::create(Box::new(move |_, args| {
                if let Some(args) = args
                    && let Err(error) = filter_context_menu(&args)
                {
                    log(&root, &format!("处理 WebView2 右键菜单失败：{error}"));
                }
                Ok(())
            })),
            &mut 0,
        )?;
        core.add_NavigationCompleted(
            &NavigationCompletedEventHandler::create(Box::new(move |_, args| {
                if let Some(args) = args {
                    let mut success = BOOL::default();
                    args.IsSuccess(&mut success)?;
                    let mut status = COREWEBVIEW2_WEB_ERROR_STATUS::default();
                    let mut http = 0;
                    if let Ok(args2) = args.cast::<ICoreWebView2NavigationCompletedEventArgs2>() {
                        args2.HttpStatusCode(&mut http)?;
                    }
                    if !success.as_bool() || http >= 400 {
                        args.WebErrorStatus(&mut status)?;
                        nav_failed(format!(
                            "页面加载失败（WebView2 状态 {}，HTTP {http}）",
                            status.0
                        ));
                    }
                }
                Ok(())
            })),
            &mut 0,
        )?;
        core.add_ProcessFailed(
            &ProcessFailedEventHandler::create(Box::new(move |_, args| {
                if let Some(args) = args {
                    let mut kind = Default::default();
                    args.ProcessFailedKind(&mut kind)?;
                    if matches!(
                        kind,
                        COREWEBVIEW2_PROCESS_FAILED_KIND_BROWSER_PROCESS_EXITED
                            | COREWEBVIEW2_PROCESS_FAILED_KIND_RENDER_PROCESS_EXITED
                    ) {
                        let details = args
                            .cast::<ICoreWebView2ProcessFailedEventArgs2>()
                            .and_then(|extra| {
                                let mut reason = Default::default();
                                let mut exit = 0;
                                extra.Reason(&mut reason)?;
                                extra.ExitCode(&mut exit)?;
                                Ok(format!("，原因 {}，退出码 {exit:#x}", reason.0))
                            });
                        fail_window(format!(
                            "WebView2 进程退出（类型 {}{}）",
                            kind.0,
                            details.unwrap_or_else(|error| format!("，无法读取退出详情：{error}")),
                        ));
                    }
                }
                Ok(())
            })),
            &mut 0,
        )?;
    }
    Ok(())
}

fn filter_context_menu(
    args: &ICoreWebView2ContextMenuRequestedEventArgs,
) -> windows_core::Result<()> {
    unsafe {
        args.SetHandled(true)?;
        let mut editable = BOOL::default();
        args.ContextMenuTarget()?.IsEditable(&mut editable)?;
        if editable.as_bool() {
            let items = args.MenuItems()?;
            let mut count = 0;
            items.Count(&mut count)?;
            for index in (0..count).rev() {
                let mut name = PWSTR::null();
                items.GetValueAtIndex(index)?.Name(&mut name)?;
                let name = take_pwstr(name);
                if !matches!(
                    name.as_str(),
                    "undo" | "redo" | "cut" | "copy" | "paste" | "selectAll"
                ) {
                    items.RemoveValueAtIndex(index)?;
                }
            }
            items.Count(&mut count)?;
            if count > 0 {
                args.SetHandled(false)?;
            }
        }
    }
    Ok(())
}

fn background(dark: bool) -> tauri::webview::Color {
    if dark {
        tauri::webview::Color(25, 33, 30, 255)
    } else {
        tauri::webview::Color(245, 246, 244, 255)
    }
}

#[tauri::command]
pub(super) async fn desktop_ready(window: WebviewWindow, dark: bool) -> Result<(), String> {
    let result = (|| -> Result<()> {
        if !window.is_visible()? {
            windows::frame::style(window.hwnd()?.0 as _, dark);
            window.show()?;
            window.set_focus()?;
        }
        Ok(())
    })();
    result.map_err(|error| {
        let reason = format!("显示窗口失败：{error:#}");
        fail(window, reason.clone());
        reason
    })
}

#[tauri::command]
pub(super) async fn desktop_startup_failed(window: WebviewWindow, cause: String) {
    fail(window, cause);
}

fn fail(window: WebviewWindow, cause: String) {
    // A modal dialog may pump messages. Leave the WebView2 callback before
    // closing the window or displaying a recovery message.
    tauri::async_runtime::spawn_blocking(move || {
        let app = window.app_handle();
        let root = &app.state::<State>().root;
        if let Err(error) = window.destroy() {
            log(root, &format!("关闭失败窗口：{error}"));
        }
        report_failure(app, window.label(), &cause);
    });
}

pub(super) fn report_failure(app: &AppHandle, label: &str, cause: &str) {
    log(&app.state::<State>().root, &format!("{label}：{cause}"));
    if label == MAIN {
        if windows::retry_window(cause)
            && let Err(error) = super::show_main(app)
        {
            windows::show_error(&format!("重新打开主窗口失败：{error:#}"));
        }
    } else {
        windows::show_error(&format!(
            "截图编辑无法打开。{cause}\n\n请再次按截图快捷键。"
        ));
    }
}
