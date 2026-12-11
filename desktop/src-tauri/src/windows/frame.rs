use std::{mem::size_of, path::Path, ptr::null};

use anyhow::{Result, ensure};
use windows_sys::Win32::{
    Foundation::HWND,
    Graphics::Dwm::{
        DWMWA_BORDER_COLOR, DWMWA_CAPTION_COLOR, DWMWA_TEXT_COLOR, DWMWA_USE_IMMERSIVE_DARK_MODE,
        DwmSetWindowAttribute,
    },
    UI::{
        Shell::{SetCurrentProcessExplicitAppUserModelID, ShellExecuteW},
        WindowsAndMessaging::SW_SHOWNORMAL,
    },
};

use super::wide;

pub fn set_taskbar_app_id(app_id: &str) -> windows_core::Result<()> {
    unsafe {
        windows_core::HRESULT(SetCurrentProcessExplicitAppUserModelID(
            wide(app_id).as_ptr(),
        ))
        .ok()
    }
}

pub fn style(window: HWND, dark: bool) {
    let (caption, border, text) = if dark {
        (0x001e2119_u32, 0x003c4737_u32, 0x00e8ede7_u32)
    } else {
        (0x00f4f6f5_u32, 0x00dbe3dd_u32, 0x00242920_u32)
    };
    // Older DWM versions ignore the newer color attributes.
    for (attribute, value) in [
        (DWMWA_USE_IMMERSIVE_DARK_MODE, u32::from(dark)),
        (DWMWA_CAPTION_COLOR, caption),
        (DWMWA_BORDER_COLOR, border),
        (DWMWA_TEXT_COLOR, text),
    ] {
        unsafe {
            DwmSetWindowAttribute(
                window,
                attribute as u32,
                (&value as *const u32).cast(),
                size_of::<u32>() as u32,
            );
        }
    }
}

pub fn open_folder(path: &Path) -> Result<()> {
    let result = unsafe {
        ShellExecuteW(
            std::ptr::null_mut(),
            wide("open").as_ptr(),
            wide(path.as_os_str()).as_ptr(),
            null(),
            null(),
            SW_SHOWNORMAL,
        )
    };
    ensure!(result as isize > 32, "无法在文件资源管理器打开数据目录");
    Ok(())
}
