use std::{
    fs,
    io::{BufWriter, Write},
    path::{Path, PathBuf},
    time::Duration,
};

use anyhow::{Context, Result, ensure};
use flate2::{Compression, write::GzEncoder};
use rusqlite::{Connection, OptionalExtension, backup::Backup};
use serde_json::{Map, Value, json};

use crate::{
    TIMEZONE, row_object,
    tracker::{Tracker, read_db},
};

pub const FOCUS_DB: &str = "focus.sqlite3";
pub const TIMELINE: &str = "focus-sqlite3-draft";
pub const TIMELINE_DB: &str = "draft.sqlite3";

fn output_parent(path: &Path) -> Result<&Path> {
    ensure!(!path.try_exists()?, "输出已存在，请使用新路径");
    let parent = path
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    fs::create_dir_all(parent)?;
    Ok(parent)
}

fn sqlite_backup(source: &Connection, destination: &Path) -> Result<()> {
    let mut writer = Connection::open(destination)?;
    Backup::new(source, &mut writer)?.run_to_completion(128, Duration::from_millis(10), None)?;
    writer.pragma_update(None, "journal_mode", "DELETE")?;
    let result: String = writer.query_row("PRAGMA quick_check", [], |row| row.get(0))?;
    ensure!(result == "ok", "SQLite 一致性检查失败");
    Ok(())
}

pub fn backup(source: &Path, destination: &Path) -> Result<()> {
    let parent = output_parent(destination)?;
    let staging = tempfile::NamedTempFile::new_in(parent)?;
    sqlite_backup(&read_db(source)?, staging.path())?;
    staging.persist_noclobber(destination)?;
    Ok(())
}

pub fn replay(source: &Path, destination: &Path, minutes: Option<u32>) -> Result<usize> {
    ensure!(
        minutes.is_none_or(|value| (1..=60).contains(&value)),
        "idle_minutes 须为 1–60"
    );
    let parent = output_parent(destination)?;
    let staging = tempfile::tempdir_in(parent)?;
    let file = staging.path().join(FOCUS_DB);
    // Replay and the raw reader must see the same snapshot.
    sqlite_backup(&read_db(source)?, &file)?;
    let reader = read_db(&file)?;
    let mut tracker = Tracker::open(&file)?;
    let count = tracker.replay(&reader, minutes)?;
    drop((reader, tracker));
    backup(&file, destination)?;
    Ok(count)
}

pub fn export(source: &Path, destination: &Path) -> Result<Map<String, Value>> {
    let parent = output_parent(destination)?;
    let mut staging = tempfile::NamedTempFile::new_in(parent)?;
    let mut reader = read_db(source)?;
    let tx = reader.transaction()?;
    let mut counts = Map::new();
    {
        let mut output = GzEncoder::new(
            BufWriter::new(staging.as_file_mut()),
            Compression::default(),
        );
        let columns = tx
            .prepare("PRAGMA table_info(input_events)")?
            .query_map([], |row| row.get::<_, String>(1))?
            .collect::<rusqlite::Result<Vec<_>>>()?;
        let manifest = json!({
            "type":"manifest", "format":"focus-events-v2", "timezone":TIMEZONE,
            "legacy_mouse_move_window_ms":250, "input_event_columns":columns,
            "contains_key_identifiers":columns.iter().any(|column| column == "vk_code"),
            "contains_decoded_text":false,
        });
        write_line(&mut output, manifest)?;
        for (name, order) in [
            ("settings", "key"),
            ("observations", "id"),
            ("input_events", "id"),
            ("intervals", "id"),
        ] {
            let mut statement = tx.prepare(&format!("SELECT * FROM {name} ORDER BY {order}"))?;
            let mut rows = statement.query([])?;
            let mut count = 0;
            while let Some(row) = rows.next()? {
                write_line(&mut output, json!({"type": name, "data": row_object(row)?}))?;
                count += 1;
            }
            counts.insert(name.to_owned(), Value::from(count));
        }
        write_line(&mut output, json!({"type":"complete","counts":counts}))?;
        output.finish()?.flush()?;
    }
    staging.as_file().sync_all()?;
    staging.persist_noclobber(destination)?;
    Ok(counts)
}

fn write_line(output: &mut impl Write, value: Value) -> Result<()> {
    serde_json::to_writer(&mut *output, &value)?;
    output.write_all(b"\n")?;
    Ok(())
}

pub(crate) fn valid_id(id: &str) -> bool {
    id.len() == 32
        && id
            .bytes()
            .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
}

pub(crate) fn image_filename(id: &str, version: &str, mime: &str) -> Result<String> {
    ensure!(
        valid_id(id) && (version == "0" || valid_id(version)),
        "受管图片路径无法验证"
    );
    let suffix = match mime {
        "image/png" => "png",
        "image/jpeg" => "jpg",
        "image/gif" => "gif",
        "image/bmp" => "bmp",
        _ => anyhow::bail!("不支持的图片格式"),
    };
    Ok(if version == "0" {
        format!("{id}.{suffix}")
    } else {
        format!("{id}-{version}.{suffix}")
    })
}

pub(crate) fn verify_entry(path: &Path, directory: bool) -> Result<()> {
    let info =
        fs::symlink_metadata(path).with_context(|| format!("无法读取 {}", path.display()))?;
    ensure!(
        if directory {
            info.is_dir()
        } else {
            info.is_file()
        },
        "路径类型无效：{}",
        path.display()
    );
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        ensure!(
            info.file_attributes() & 0x400 == 0,
            "无法使用重解析点：{}",
            path.display()
        );
    }
    Ok(())
}

fn exists_entry(path: &Path) -> Result<bool> {
    match fs::symlink_metadata(path) {
        Ok(_) => Ok(true),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(false),
        Err(error) => Err(error.into()),
    }
}

fn source_timeline(source: &Path) -> Result<Option<PathBuf>> {
    let file = source
        .file_name()
        .and_then(|name| name.to_str())
        .context("源数据库文件名无效")?;
    let legacy = source.with_file_name(format!("{file}.draft"));
    let modern = source.with_file_name(format!(
        "{}-draft",
        file.replace('_', "__").replace('-', "_h").replace('.', "-")
    ));
    match (exists_entry(&modern)?, exists_entry(&legacy)?) {
        (true, true) => anyhow::bail!(
            "旧截图目录和新截图目录同时存在：{}、{}",
            legacy.display(),
            modern.display()
        ),
        (true, false) => Ok(Some(modern)),
        (false, true) => Ok(Some(legacy)),
        (false, false) => Ok(None),
    }
}

fn copy_timeline(source: &Path, target: &Path, revoke_token: bool) -> Result<()> {
    verify_entry(source, true)?;
    let source_images = source.join("images");
    verify_entry(&source_images, true)?;
    let source_db = source.join(TIMELINE_DB);
    verify_entry(&source_db, false)?;
    fs::create_dir(target)?;
    let target_images = target.join("images");
    fs::create_dir(&target_images)?;
    let target_db = target.join(TIMELINE_DB);
    sqlite_backup(&read_db(&source_db)?, &target_db)?;
    let snapshot = Connection::open(&target_db)?;
    let mut assets = snapshot.prepare(
        "SELECT images.id,'0',images.mime,
             NOT EXISTS (SELECT 1 FROM image_versions WHERE node_id=images.id AND active=1)
             OR EXISTS (SELECT 1 FROM image_editor WHERE node_id=images.id AND base_version='0')
         FROM images WHERE EXISTS (SELECT 1 FROM timeline WHERE image_id=images.id)
             AND NOT EXISTS (SELECT 1 FROM image_versions WHERE node_id=images.id AND version='0')
         UNION ALL
         SELECT image_versions.node_id,image_versions.version,coalesce(image_versions.mime,CASE WHEN image_versions.version='0' THEN images.mime ELSE 'image/png' END),
             image_versions.active OR EXISTS (SELECT 1 FROM image_editor
                 WHERE image_editor.node_id=image_versions.node_id AND base_version=image_versions.version)
         FROM image_versions JOIN images ON images.id=image_versions.node_id",
    )?;
    let mut rows = assets.query([])?;
    while let Some(row) = rows.next()? {
        let filename = image_filename(
            &row.get::<_, String>(0)?,
            &row.get::<_, String>(1)?,
            &row.get::<_, String>(2)?,
        )?;
        let path = source_images.join(&filename);
        if row.get::<_, bool>(3)? || exists_entry(&path)? {
            verify_entry(&path, false)?;
            fs::copy(path, target_images.join(filename))?;
        }
    }
    if revoke_token {
        snapshot.execute("UPDATE mcp_access SET token=NULL WHERE id=1", [])?;
    }
    for name in ["screenshot-hotkey.txt", "key-indicator.json"] {
        let path = source.join(name);
        if exists_entry(&path)? {
            verify_entry(&path, false)?;
            fs::copy(path, target.join(name))?;
        }
    }
    Ok(())
}

/// Import from a stopped legacy service or a consistent offline copy.
pub fn import_legacy(source: &Path, destination: &Path) -> Result<()> {
    copy_dataset(source, destination, true)
}

/// Use a quiescent timeline when taking a complete backup.
pub fn backup_dataset(source: &Path, destination: &Path) -> Result<()> {
    copy_dataset(source, destination, false)
}

fn copy_dataset(source: &Path, destination: &Path, revoke_token: bool) -> Result<()> {
    verify_entry(source, false)?;
    let timeline = source_timeline(source)?;
    let parent = output_parent(destination)?;
    let staging = tempfile::tempdir_in(parent)?;
    let ready = staging.path().join("dataset");
    fs::create_dir(&ready)?;
    sqlite_backup(&read_db(source)?, &ready.join(FOCUS_DB))?;
    let connection = read_db(&ready.join(FOCUS_DB))?;
    let has_settings = connection
        .query_row(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='settings'",
            [],
            |_| Ok(()),
        )
        .optional()?
        .is_some();
    ensure!(has_settings, "源文件不是 Focus Time 数据库");
    drop(connection);
    if let Some(timeline) = timeline {
        copy_timeline(&timeline, &ready.join(TIMELINE), revoke_token)?;
    }
    #[cfg(not(windows))]
    fs::create_dir(destination)?;
    // Reserve the destination before publishing so a concurrent import cannot
    // overwrite another dataset. Only this invocation owns the reservation.
    if let Err(error) = fs::rename(&ready, destination) {
        #[cfg(not(windows))]
        let _ = fs::remove_dir(destination);
        return Err(error.into());
    }
    Ok(())
}
