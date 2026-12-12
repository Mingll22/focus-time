use std::fs;

use flate2::read::GzDecoder;
use focus_time_core::{
    data::{self, FOCUS_DB, TIMELINE},
    date, midnight, report,
    timeline::{
        Creation, Fields, Filter, ImageChange, ImageData, MAX_NOTE, Timeline, TimelineError,
    },
    tracker::{Sample, Tracker},
};
use rusqlite::Connection;
use serde_json::{Value, json};

#[test]
fn draft_upload_is_private_until_successful_idempotent_creation() -> anyhow::Result<()> {
    let root = tempfile::tempdir()?;
    let timeline = Timeline::open(root.path())?;
    let bytes = png([20, 60, 40])?;
    let upload_id = timeline.stage_upload(ImageData {
        bytes: &bytes,
        mime: "image/png",
        name: "fixture.png",
    })?;
    assert!(timeline.image(&upload_id, None).is_err());
    assert_eq!(fs::read_dir(root.path().join("images"))?.count(), 0);
    let note = "🙂".repeat(MAX_NOTE);
    let missing = vec!["0".repeat(32)];
    assert!(
        timeline
            .create_from_upload(
                &upload_id,
                Fields {
                    note: Some(&note),
                    tags: Some(&missing),
                    ..Fields::default()
                },
                Some("草稿标签")
            )
            .is_err()
    );
    assert_eq!(fs::read_dir(root.path().join("images"))?.count(), 0);
    assert!(timeline.tags("", None)?.is_empty());

    let create = || {
        timeline.create_from_upload(
            &upload_id,
            Fields {
                note: Some(&note),
                ..Fields::default()
            },
            Some("草稿标签"),
        )
    };
    let saved = create()?;
    assert_eq!(saved.note, note);
    assert_eq!(saved.tags[0].name, "草稿标签");
    assert_eq!(saved.id, create()?.id);
    let page = timeline.list(Filter {
        limit: 1,
        ..Filter::default()
    })?;
    assert_eq!(page["items"][0]["tags"][0]["id"], saved.tags[0].id);
    assert_eq!(page["next_before"], Value::Null);
    assert_eq!(timeline.image(&saved.id, None)?.1, bytes);
    Ok(())
}

#[test]
fn records_before_deriving_and_replays_to_an_independent_database() -> anyhow::Result<()> {
    let root = tempfile::tempdir()?;
    let source = root.path().join(FOCUS_DB);
    let target = root.path().join("replay.sqlite3");
    let events = root.path().join("events.jsonl.gz");

    let mut tracker = Tracker::open(&source)?;
    let boundary = midnight(date("2026-12-01")?);
    let sample = |tracker: &mut Tracker, offset, mono, idle, locked| {
        tracker.sample(
            &Sample {
                at: boundary + offset,
                mono,
                idle,
                locked,
                error: None,
                run: "sample",
            },
            &[],
        )
    };
    sample(&mut tracker, -2.0, 100.0, 0.5, false)?;
    sample(&mut tracker, 2.0, 104.0, 0.0, false)?;
    tracker.pause(true)?;
    sample(&mut tracker, 4.0, 106.0, 0.0, false)?;
    tracker.pause(false)?;
    sample(&mut tracker, 6.0, 108.0, 0.0, false)?;
    sample(&mut tracker, 8.0, 110.0, 0.0, true)?;
    sample(&mut tracker, 10.0, 112.0, 0.0, true)?;
    sample(&mut tracker, 35.0, 137.0, 300.0, false)?;
    sample(&mut tracker, 37.0, 139.0, 300.0, false)?;
    assert_eq!(tracker.status(boundary + 37.0)["state"], "away");
    let original = report::report(
        &source,
        "2026-11-30",
        "2026-12-01",
        date("2026-12-01")?,
        true,
    )?;
    assert_eq!(original["days"][0]["active_seconds"], 2);
    assert_eq!(original["days"][1]["active_seconds"], 6);
    assert_eq!(original["hour_average_seconds"][23], 2);
    assert_eq!(original["hour_average_seconds"][0], 6);
    assert_eq!(original["active_day_average_seconds"], 4);

    assert_eq!(data::replay(&source, &target, None)?, 8);
    assert_eq!(
        original,
        report::report(
            &target,
            "2026-11-30",
            "2026-12-01",
            date("2026-12-01")?,
            true
        )?
    );
    assert!(data::replay(&source, &target, Some(10)).is_err());
    let day = report::day(
        &source,
        "2026-12-01",
        boundary + 38.0,
        tracker.last_sample(),
    )?;
    assert!(
        day["intervals"]
            .as_array()
            .unwrap()
            .iter()
            .any(|entry| entry["kind"] == "offline")
    );
    assert!(
        day["intervals"]
            .as_array()
            .unwrap()
            .iter()
            .any(|entry| entry["kind"] == "locked")
    );

    assert_eq!(data::export(&source, &events)?["observations"], 8);
    use std::io::{BufRead, BufReader};
    let output = BufReader::new(GzDecoder::new(fs::File::open(events)?));
    let records = output
        .lines()
        .map(|line| Ok(serde_json::from_str::<Value>(&line?)?))
        .collect::<anyhow::Result<Vec<_>>>()?;
    assert_eq!(records[0]["format"], "focus-events-v2");
    assert_eq!(records.last().unwrap()["type"], "complete");
    Ok(())
}

fn png(color: [u8; 3]) -> anyhow::Result<Vec<u8>> {
    use image::{ExtendedColorType, ImageEncoder, codecs::png::PngEncoder};
    let mut output = Vec::new();
    PngEncoder::new(&mut output).write_image(&color, 1, 1, ExtendedColorType::Rgb8)?;
    Ok(output)
}

#[test]
fn resolves_the_first_clipboard_image_once_with_background_prewarm() -> anyhow::Result<()> {
    use std::{
        path::Path,
        sync::atomic::{AtomicUsize, Ordering},
        thread,
    };

    static RESOLUTIONS: AtomicUsize = AtomicUsize::new(0);

    fn resolve(images: &Path) -> Option<String> {
        assert!(images.ends_with("images"));
        RESOLUTIONS.fetch_add(1, Ordering::SeqCst);
        Some("/mnt/custom/focus-time/images".into())
    }

    let root = tempfile::tempdir()?;
    let timeline = Timeline::open(root.path())?.with_wsl_path_resolver(resolve);
    assert_eq!(RESOLUTIONS.load(Ordering::SeqCst), 0);
    let bytes = png([32, 40, 56])?;
    let node = thread::scope(|scope| {
        scope.spawn(|| {
            assert_eq!(
                timeline.resolve_wsl_images(),
                Some("/mnt/custom/focus-time/images")
            );
        });
        timeline.create(Creation {
            fields: Fields::default(),
            image: Some(ImageData {
                bytes: &bytes,
                mime: "image/png",
                name: "fixture.png",
            }),
            editor: None,
            new_tag: None,
            at: None,
            retry: None,
            screenshot: true,
        })
    })?;
    assert_eq!(
        node.path,
        Some(format!("/mnt/custom/focus-time/images/{}.png", node.id))
    );
    assert_eq!(
        timeline.select(std::slice::from_ref(&node.id))?[0].path,
        node.path
    );
    assert_eq!(RESOLUTIONS.load(Ordering::SeqCst), 1);
    Ok(())
}

#[test]
fn imports_legacy_directory_with_ids_revisions_preferences_and_editor_base() -> anyhow::Result<()> {
    let root = tempfile::tempdir()?;
    let source = root.path().join(FOCUS_DB);
    Tracker::open(&source)?.pause(true)?;
    let legacy = root.path().join("focus.sqlite3.draft");
    let timeline = Timeline::open(&legacy)?;
    let base = png([2, 90, 20])?;
    let rendered = png([200, 100, 10])?;
    let marks = json!([{
        "tool":"text","color":"#112233","points":[{"x":0,"y":0},{"x":1,"y":1}],
        "text":"first\nsecond","lines":["first","second"]
    }]);
    let image = ImageData {
        bytes: &rendered,
        mime: "image/png",
        name: "示例.png",
    };
    let node = timeline.create(Creation {
        fields: Fields {
            note: Some("说明"),
            unread: Some(false),
            ..Fields::default()
        },
        image: Some(image),
        editor: Some((&base, &marks)),
        new_tag: Some("业务"),
        at: Some(1_790_000_000.0),
        retry: None,
        screenshot: true,
    })?;
    let extra = timeline.create(Creation {
        fields: Fields {
            note: Some("纯文字"),
            ..Fields::default()
        },
        image: None,
        editor: None,
        new_tag: None,
        at: Some(1_790_000_000.0),
        retry: None,
        screenshot: false,
    })?;
    timeline.set_mcp_token(Some("fixture"))?;
    timeline.set_tool_enabled("list_screenshot_timeline", false)?;
    fs::write(legacy.join("screenshot-hotkey.txt"), "Alt+S")?;
    let conflict = root.path().join(TIMELINE);
    fs::create_dir(&conflict)?;
    let dest = root.path().join("imported");
    assert!(
        data::import_legacy(&source, &dest)
            .unwrap_err()
            .to_string()
            .contains("同时存在")
    );
    assert!(!dest.exists());
    fs::remove_dir(&conflict)?;
    data::import_legacy(&source, &dest)?;
    assert!(legacy.exists());
    assert_eq!(timeline.mcp_token()?.as_deref(), Some("fixture"));

    let imported = Timeline::open(&dest.join(TIMELINE))?;
    let found = imported.by_sequence(node.sequence)?;
    assert_eq!(found.id, node.id);
    assert_eq!(found.created_at, node.created_at);
    assert_eq!(found.note, node.note);
    assert_eq!(found.note_revision, node.note_revision);
    assert_eq!(found.tags[0].id, node.tags[0].id);
    assert!(!found.unread);
    assert_eq!(imported.by_sequence(extra.sequence)?.id, extra.id);
    let url = found.url.as_ref().unwrap();
    let version = url.split_once("?v=").unwrap().1;
    assert_eq!(imported.editor(&found.id, version)?["marks"], marks);
    assert_eq!(imported.image(&found.id, Some(version))?.1, base);
    assert_eq!(imported.image(&found.id, None)?.1, rendered);
    assert_eq!(imported.mcp_token()?, None);
    assert_eq!(
        imported.tool_enabled("list_screenshot_timeline")?,
        Some(false)
    );
    assert_eq!(
        fs::read_to_string(dest.join(TIMELINE).join("screenshot-hotkey.txt"))?,
        "Alt+S"
    );
    assert!(Tracker::open(&dest.join(FOCUS_DB))?.settings().paused);

    let page = imported.list(Filter {
        keyword: Some("SECOND"),
        limit: 1,
        ..Filter::default()
    })?;
    assert_eq!(page["items"][0]["sequence"], node.sequence);
    assert_eq!(page["items"][0]["annotation_match"], true);
    let page = imported.list(Filter {
        limit: 1,
        ..Filter::default()
    })?;
    assert!(page["next_before"].is_string());
    let next = imported.list(Filter {
        before: page["next_before"].as_str(),
        limit: 1,
        ..Filter::default()
    })?;
    assert_ne!(next["items"][0]["id"], page["items"][0]["id"]);
    assert!(next["next_before"].is_null());
    let error = imported
        .update(
            &found.id,
            Fields {
                note: Some("不应写入"),
                expected_revision: Some(0),
                ..Fields::default()
            },
            ImageChange::Keep,
        )
        .unwrap_err();
    assert!(matches!(
        error.downcast_ref::<TimelineError>(),
        Some(TimelineError::Conflict(_))
    ));
    assert_eq!(imported.get(&found.id)?.note, found.note);
    drop(imported);

    fs::rename(&legacy, &conflict)?;
    let modern = root.path().join("modern");
    data::import_legacy(&source, &modern)?;
    let db = Connection::open(modern.join(TIMELINE).join(data::TIMELINE_DB))?;
    assert_eq!(
        db.query_row("SELECT count(*) FROM timeline", [], |row| row
            .get::<_, i64>(0))?,
        2
    );
    Ok(())
}
