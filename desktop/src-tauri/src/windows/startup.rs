use std::{env, io, ptr::null_mut};

use anyhow::{Result, ensure};
use windows_sys::Win32::{
    Foundation::{ERROR_FILE_NOT_FOUND, ERROR_SUCCESS},
    System::Registry::{
        HKEY_CURRENT_USER, REG_SZ, RRF_RT_REG_SZ, RegDeleteKeyValueW, RegGetValueW, RegSetKeyValueW,
    },
};

use super::wide;

#[link(name = "kernel32")]
unsafe extern "system" {
    fn RegisterApplicationRestart(command_line: *const u16, flags: u32) -> i32;
}
const RESTART_NO_PATCH: u32 = 4;
const RESTART_NO_REBOOT: u32 = 8;

const RUN: &str = "Software\\Microsoft\\Windows\\CurrentVersion\\Run";
const VALUE: &str = "Focus Time";

pub fn enabled() -> Result<bool> {
    let result = unsafe {
        RegGetValueW(
            HKEY_CURRENT_USER,
            wide(RUN).as_ptr(),
            wide(VALUE).as_ptr(),
            RRF_RT_REG_SZ,
            null_mut(),
            null_mut(),
            &mut 0,
        )
    };
    match result {
        ERROR_SUCCESS => Ok(true),
        ERROR_FILE_NOT_FOUND => Ok(false),
        error => Err(io::Error::from_raw_os_error(error as i32).into()),
    }
}

pub fn set(enabled: bool) -> Result<()> {
    let name = wide(VALUE);
    let key = wide(RUN);
    let result = if enabled {
        let exe = env::current_exe()?;
        let command = wide(format!("\"{}\" --background", exe.display()));
        unsafe {
            RegSetKeyValueW(
                HKEY_CURRENT_USER,
                key.as_ptr(),
                name.as_ptr(),
                REG_SZ,
                command.as_ptr().cast(),
                (2 * command.len()) as u32,
            )
        }
    } else {
        unsafe { RegDeleteKeyValueW(HKEY_CURRENT_USER, key.as_ptr(), name.as_ptr()) }
    };
    if result == ERROR_SUCCESS || (!enabled && result == ERROR_FILE_NOT_FOUND) {
        Ok(())
    } else {
        Err(io::Error::from_raw_os_error(result as i32).into())
    }
}

pub fn register_recovery() -> Result<()> {
    let command = wide("--background");
    let result = unsafe {
        RegisterApplicationRestart(command.as_ptr(), RESTART_NO_PATCH | RESTART_NO_REBOOT)
    };
    ensure!(
        result >= 0,
        "Windows 应用恢复注册失败 (0x{:08X})",
        result as u32
    );
    Ok(())
}
