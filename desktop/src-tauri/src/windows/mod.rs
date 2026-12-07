pub mod clipboard;
pub mod frame;
pub mod indicator;
pub mod input;
pub mod lock_toast;
pub mod startup;

use std::ffi::OsStr;
use std::os::windows::ffi::OsStrExt;

use windows_sys::Win32::UI::WindowsAndMessaging::{
    IDRETRY, MB_ICONERROR, MB_OK, MB_RETRYCANCEL, MessageBoxW,
};

pub fn wide(value: impl AsRef<OsStr>) -> Vec<u16> {
    value
        .as_ref()
        .encode_wide()
        .chain(std::iter::once(0))
        .collect()
}

pub fn show_error(message: &str) {
    unsafe {
        MessageBoxW(
            std::ptr::null_mut(),
            wide(message).as_ptr(),
            wide("Focus Time").as_ptr(),
            MB_OK | MB_ICONERROR,
        );
    }
}

pub fn retry_window(cause: &str) -> bool {
    unsafe {
        MessageBoxW(
            std::ptr::null_mut(),
            wide(format!("无法打开主窗口。{cause}")).as_ptr(),
            wide("Focus Time 窗口错误").as_ptr(),
            MB_RETRYCANCEL | MB_ICONERROR,
        ) == IDRETRY
    }
}

pub fn clipboard_owner() -> anyhow::Result<windows_sys::Win32::Foundation::HWND> {
    use windows_sys::Win32::UI::WindowsAndMessaging::HWND_MESSAGE;
    use windows_sys::Win32::UI::WindowsAndMessaging::{CreateWindowExW, WS_POPUP};

    // A message-only owner is kept on the thread that invokes the clipboard.
    thread_local! {
        static OWNER: std::cell::Cell<windows_sys::Win32::Foundation::HWND> = const { std::cell::Cell::new(std::ptr::null_mut()) };
    }
    OWNER.with(|owner| {
        if owner.get().is_null() {
            let handle = unsafe {
                CreateWindowExW(
                    0,
                    wide("STATIC").as_ptr(),
                    wide("Focus Time Clipboard").as_ptr(),
                    WS_POPUP,
                    0,
                    0,
                    0,
                    0,
                    HWND_MESSAGE,
                    std::ptr::null_mut(),
                    std::ptr::null_mut(),
                    std::ptr::null(),
                )
            };
            if handle.is_null() {
                return Err(std::io::Error::last_os_error().into());
            }
            owner.set(handle);
        }
        Ok(owner.get())
    })
}

pub fn wsl_path(direction: &str, path: &str) -> anyhow::Result<String> {
    use std::{
        os::windows::process::CommandExt,
        process::{Command, Stdio},
        time::{Duration, Instant},
    };
    let mut process = Command::new("wsl.exe")
        .creation_flags(0x08000000)
        .args(["--exec", "wslpath", direction, path])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()?;
    let deadline = Instant::now() + Duration::from_secs(4);
    loop {
        if process.try_wait()?.is_some() {
            let output = process.wait_with_output()?;
            anyhow::ensure!(output.status.success(), "当前环境无法解析 WSL 图片路径");
            return Ok(String::from_utf8(output.stdout)?
                .trim_end_matches(['\r', '\n'])
                .to_owned());
        }
        if Instant::now() >= deadline {
            process.kill()?;
            process.wait()?;
            anyhow::bail!("读取 WSL 路径超时");
        }
        std::thread::sleep(Duration::from_millis(20));
    }
}
