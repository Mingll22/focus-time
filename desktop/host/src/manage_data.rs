use std::{
    env,
    ffi::OsString,
    fs::OpenOptions,
    path::{Path, PathBuf},
};

use anyhow::{Context, Result, ensure};
use focus_time_core::data;

pub fn run() -> Result<bool> {
    run_args(env::args_os().skip(1))
}

pub fn run_args(mut args: impl Iterator<Item = OsString>) -> Result<bool> {
    let Some(action) = args.next() else {
        return Ok(false);
    };
    let Some(action @ ("--backup" | "--export-events" | "--replay")) = action.to_str() else {
        return Ok(false);
    };
    let mut source = None;
    let mut output = None;
    let mut minutes = None;
    while let Some(option) = args.next() {
        let value = args.next().context("数据管理参数缺少值")?;
        match option.to_str() {
            Some("--source") => source = Some(PathBuf::from(value)),
            Some("--output") => output = Some(PathBuf::from(value)),
            Some("--idle-minutes") if action == "--replay" => {
                minutes = Some(value.to_string_lossy().parse()?)
            }
            _ => anyhow::bail!("无法识别的数据管理参数"),
        }
    }
    let source = source.context("请指定 --source focus.sqlite3")?;
    let output = output.context("请指定新的 --output 路径")?;
    let mut lock = None;
    if action == "--backup" {
        ensure!(source.is_file(), "源数据库不存在");
        let path = source
            .parent()
            .unwrap_or(Path::new("."))
            .join("desktop.lock");
        if path.is_file() {
            let file = OpenOptions::new().read(true).write(true).open(path)?;
            file.try_lock()
                .context("请先从托盘退出 Focus Time，再运行完整备份")?;
            lock = Some(file);
        }
    }
    match action {
        "--backup" => data::backup_dataset(&source, &output)?,
        "--export-events" => {
            data::export(&source, &output)?;
        }
        "--replay" => {
            data::replay(&source, &output, minutes)?;
        }
        _ => unreachable!(),
    }
    drop(lock);
    Ok(true)
}
