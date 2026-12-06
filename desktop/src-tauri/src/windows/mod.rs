pub mod capture;
pub mod clipboard;
pub mod frame;
pub mod indicator;
pub mod startup;

use std::ffi::OsStr;
use std::os::windows::ffi::OsStrExt;

use windows_sys::Win32::UI::WindowsAndMessaging::{MB_ICONERROR, MB_OK, MessageBoxW};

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
