use std::{
    collections::{BTreeSet, HashMap},
    fs,
    io::{Cursor, Read, Seek, Write},
    path::{Path, PathBuf},
    sync::{Mutex, OnceLock},
    time::{Duration, Instant},
};

use anyhow::{Context, Result, ensure};
use base64::{Engine, engine::general_purpose::STANDARD};
use image::{ImageFormat, ImageReader};
use rusqlite::{Connection, OptionalExtension, Row, TransactionBehavior, params};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use thiserror::Error;
use uuid::Uuid;

use crate::{
    data::{TIMELINE_DB, image_filename, valid_id, verify_entry},
    now,
};

pub const MAX_IMAGE_BYTES: usize = 24 * 1024 * 1024;
pub const MAX_NOTE: usize = 20_000;
pub const MAX_KEYWORD: usize = 2000;
pub const PALETTE: [&str; 16] = [
    "#db707d", "#d88053", "#d0a34a", "#a7ad52", "#78aa62", "#58a77f", "#4ca4a0", "#4f9abd",
    "#6d94d6", "#8587d3", "#a57cc9", "#c37ab5", "#a8655b", "#ba8c6a", "#728fa0", "#a18496",
];
const NOTE_WHITESPACE: &str = "\t\n\u{000b}\u{000c}\r \u{00a0}\u{1680}\u{2000}\u{2001}\u{2002}\u{2003}\u{2004}\u{2005}\u{2006}\u{2007}\u{2008}\u{2009}\u{200a}\u{2028}\u{2029}\u{202f}\u{205f}\u{3000}\u{feff}";
const UNREAD: &str =
    "(t.read_revision<0 OR (t.read_revision<t.note_revision AND trim(t.note, :whitespace)<>''))";
const ANNOTATION_MATCH: &str = "EXISTS (
    SELECT 1 FROM image_editor e, json_each(CASE WHEN json_valid(e.marks) THEN e.marks END) mark
    WHERE e.node_id=t.image_id AND mark.type='object' AND json_extract(mark.value,'$.tool')='text'
        AND instr(lower(json_extract(mark.value,'$.text')),lower(:keyword))>0)";
const NODE_COLUMNS: &str = "t.id,t.sequence,t.created_at,t.note,t.note_revision,t.read_revision,
    i.name,i.mime,coalesce(v.version,'0'),v.mime";
const NODE_FROM: &str = "FROM timeline t LEFT JOIN images i ON i.id=t.image_id
    LEFT JOIN image_versions v ON v.node_id=i.id AND v.active=1";
const LEGACY_TEXT: &str =
    "text<>'' AND NOT EXISTS (SELECT 1 FROM blocks WHERE image_id IS NOT NULL)";

#[derive(Debug, Error)]
pub enum TimelineError {
    #[error("{0}")]
    Missing(String),
    #[error("{0}")]
    Conflict(String),
}

fn missing(message: &str) -> anyhow::Error {
    TimelineError::Missing(message.to_owned()).into()
}

fn conflict(message: &str) -> anyhow::Error {
    TimelineError::Conflict(message.to_owned()).into()
}

pub fn blank(note: &str) -> bool {
    note.trim_matches(|character| NOTE_WHITESPACE.contains(character))
        .is_empty()
}

fn check_note(note: &str) -> Result<()> {
    ensure!(
        note.chars().count() <= MAX_NOTE,
        "备注不能超过 {MAX_NOTE} 个字符"
    );
    Ok(())
}

fn check_id(id: &str) -> Result<()> {
    ensure!(valid_id(id), "记录编号无效");
    Ok(())
}

fn tag_text(value: &str) -> Result<&str> {
    let trimmed = value.trim();
    ensure!(
        trimmed.chars().count() <= 64 && !trimmed.chars().any(char::is_control),
        "标签名称无效"
    );
    Ok(trimmed)
}

fn id() -> String {
    Uuid::new_v4().simple().to_string()
}

#[derive(Clone, Debug, Serialize)]
pub struct Tag {
    pub id: String,
    pub name: String,
    pub color: String,
}

#[derive(Debug, Serialize)]
pub struct Node {
    pub id: String,
    pub sequence: i64,
    pub created_at: f64,
    pub note: String,
    pub note_revision: i64,
    #[serde(skip)]
    read_revision: i64,
    pub name: String,
    #[serde(skip)]
    original_mime: Option<String>,
    #[serde(skip)]
    version: String,
    #[serde(skip)]
    version_mime: Option<String>,
    pub tags: Vec<Tag>,
    pub unread: bool,
    pub url: Option<String>,
    pub path: Option<String>,
    pub windows_path: Option<String>,
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub annotation_match: bool,
}

impl Node {
    fn row(row: &Row<'_>) -> rusqlite::Result<Self> {
        let note: String = row.get(3)?;
        let note_revision: i64 = row.get(4)?;
        let read_revision: i64 = row.get(5)?;
        let unread = read_revision < 0 || (read_revision < note_revision && !blank(&note));
        Ok(Self {
            id: row.get(0)?,
            sequence: row.get(1)?,
            created_at: row.get(2)?,
            note,
            note_revision,
            read_revision,
            name: row
                .get::<_, Option<String>>(6)?
                .unwrap_or_else(|| "文字记录".into()),
            original_mime: row.get(7)?,
            version: row.get(8)?,
            version_mime: row.get(9)?,
            tags: Vec::new(),
            unread,
            url: None,
            path: None,
            windows_path: None,
            annotation_match: false,
        })
    }

    fn mime(&self) -> Option<&str> {
        self.original_mime.as_ref()?;
        if self.version == "0" {
            self.original_mime.as_deref()
        } else {
            self.version_mime.as_deref().or(Some("image/png"))
        }
    }

    fn check_revision(&self, expected: Option<i64>) -> Result<()> {
        if expected.is_some_and(|expected| expected != self.note_revision) {
            return Err(conflict(&format!(
                "备注已更新，当前版本为 {}，请重新读取",
                self.note_revision
            )));
        }
        Ok(())
    }
}

#[derive(Default)]
pub struct Filter<'a> {
    pub before: Option<&'a str>,
    pub limit: usize,
    pub bounds: Option<(f64, f64, bool)>,
    pub has_note: Option<bool>,
    pub unread: Option<bool>,
    pub keyword: Option<&'a str>,
    pub tag: Option<&'a str>,
    pub tag_id: Option<&'a str>,
    pub sequence: Option<i64>,
    pub count_only: bool,
    pub notes_only: bool,
}

pub struct ImageData<'a> {
    pub bytes: &'a [u8],
    pub mime: &'a str,
    pub name: &'a str,
}

impl ImageData<'_> {
    fn validate(&self) -> Result<()> {
        ensure!(
            self.bytes.len() <= MAX_IMAGE_BYTES,
            "单张图片不能超过 24 MiB"
        );
        let format = match self.mime {
            "image/png" => ImageFormat::Png,
            "image/jpeg" => ImageFormat::Jpeg,
            "image/gif" => ImageFormat::Gif,
            "image/bmp" => ImageFormat::Bmp,
            _ => anyhow::bail!("不支持的图片格式"),
        };
        ensure!(
            image::guess_format(self.bytes)? == format,
            "图片内容与声明格式不一致"
        );
        let (width, height) =
            ImageReader::with_format(Cursor::new(self.bytes), format).into_dimensions()?;
        ensure!(
            width > 0 && height > 0 && u64::from(width) * u64::from(height) <= 64_000_000,
            "图片像素超出允许范围"
        );
        ImageReader::with_format(Cursor::new(self.bytes), format).decode()?;
        ensure!(
            self.name.chars().count() <= 255 && !self.name.chars().any(char::is_control),
            "图片名称无效"
        );
        Ok(())
    }
}

#[derive(Default)]
pub struct Fields<'a> {
    pub note: Option<&'a str>,
    pub tags: Option<&'a [String]>,
    pub unread: Option<bool>,
    pub expected_revision: Option<i64>,
}

pub struct Creation<'a> {
    pub fields: Fields<'a>,
    pub image: Option<ImageData<'a>>,
    pub at: Option<f64>,
    pub retry: Option<(&'a str, &'a str)>,
    pub screenshot: bool,
    pub editor: Option<(&'a [u8], &'a Value)>,
    pub new_tag: Option<&'a str>,
}

pub enum ImageChange<'a> {
    Keep,
    Remove,
    Set(ImageData<'a>),
}

struct DraftUpload {
    file: fs::File,
    filename: String,
    mime: String,
    added: Instant,
}

pub struct Timeline {
    root: PathBuf,
    images: PathBuf,
    wsl_images: OnceLock<Option<String>>,
    resolve_wsl_path: Option<fn(&Path) -> Option<String>>,
    media: Mutex<()>,
    uploads: Mutex<HashMap<String, DraftUpload>>,
}

impl Timeline {
    pub fn open(root: &Path) -> Result<Self> {
        let images = root.join("images");
        fs::create_dir_all(&images)?;
        verify_entry(root, true)?;
        verify_entry(&images, true)?;
        let store = Self {
            root: root.to_owned(),
            images,
            wsl_images: OnceLock::new(),
            resolve_wsl_path: None,
            media: Mutex::new(()),
            uploads: Mutex::new(HashMap::new()),
        };
        let db = store.connect()?;
        db.pragma_update(None, "journal_mode", "WAL")?;
        db.execute_batch(include_str!("timeline.sql"))?;
        store.cleanup(&db)?;
        Ok(store)
    }

    pub fn backup_dataset(&self, source: &Path, output: &Path) -> Result<()> {
        let _media = self.media.lock().unwrap();
        crate::data::backup_dataset(source, output)
    }

    pub fn with_wsl_path_resolver(mut self, resolve: fn(&Path) -> Option<String>) -> Self {
        self.resolve_wsl_path = Some(resolve);
        self
    }

    pub fn resolve_wsl_images(&self) -> Option<&str> {
        let resolve = self.resolve_wsl_path?;
        self.wsl_images
            .get_or_init(|| resolve(&self.images))
            .as_deref()
    }

    pub fn root(&self) -> &Path {
        &self.root
    }

    fn connect(&self) -> Result<Connection> {
        let path = self.root.join(TIMELINE_DB);
        if path.try_exists()? {
            verify_entry(&path, false)?;
        }
        let db = Connection::open(path)?;
        db.busy_timeout(Duration::from_secs(5))?;
        db.pragma_update(None, "foreign_keys", true)?;
        Ok(db)
    }

    fn cleanup(&self, db: &Connection) -> Result<()> {
        let mut statement = db.prepare("SELECT name FROM pending_image_cleanup")?;
        let names = statement
            .query_map([], |row| row.get::<_, String>(0))?
            .collect::<rusqlite::Result<Vec<_>>>()?;
        for name in names {
            ensure!(
                Path::new(&name).file_name().and_then(|v| v.to_str()) == Some(&name),
                "清理路径无效"
            );
            let path = self.images.join(&name);
            match fs::symlink_metadata(&path) {
                Ok(_) => {
                    verify_entry(&path, false)?;
                    fs::remove_file(path)?;
                }
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => (),
                Err(error) => return Err(error.into()),
            }
            db.execute("DELETE FROM pending_image_cleanup WHERE name=?1", [&name])?;
        }
        Ok(())
    }

    fn install(&self, file: &str, bytes: &[u8]) -> Result<Installed> {
        let mut staging = tempfile::NamedTempFile::new_in(&self.images)?;
        staging.write_all(bytes)?;
        staging.as_file().sync_all()?;
        let path = self.images.join(file);
        staging.persist_noclobber(&path)?;
        Ok(Installed {
            path,
            committed: false,
        })
    }

    fn metadata(&self, db: &Connection, mut node: Node) -> Result<Node> {
        node.tags = Self::tags_for(db, std::iter::once(node.id.as_str()))?
            .remove(&node.id)
            .unwrap_or_default();
        self.image_metadata(node)
    }

    fn tags_for<'a>(
        db: &Connection,
        ids: impl Iterator<Item = &'a str>,
    ) -> Result<HashMap<String, Vec<Tag>>> {
        let ids = serde_json::to_string(&ids.collect::<Vec<_>>())?;
        let mut statement = db.prepare(
            "SELECT tags.id,tags.name,tags.color,link.node_id FROM json_each(?1) item
             JOIN timeline_tags link ON link.node_id=item.value
             JOIN tags ON tags.id=link.tag_id ORDER BY tags.created_at,tags.id",
        )?;
        let mut rows = statement.query([ids])?;
        let mut tags = HashMap::<String, Vec<Tag>>::new();
        while let Some(row) = rows.next()? {
            tags.entry(row.get(3)?).or_default().push(read_tag(row)?);
        }
        Ok(tags)
    }

    fn image_metadata(&self, mut node: Node) -> Result<Node> {
        if let Some(mime) = node.mime() {
            let filename = image_filename(&node.id, &node.version, mime)?;
            let path = self.images.join(&filename).to_string_lossy().into_owned();
            if cfg!(windows) {
                node.windows_path = Some(path.clone());
            }
            node.path = Some(path);
            node.url = Some(if node.version == "0" {
                format!("/api/draft/images/{}", node.id)
            } else {
                format!("/api/draft/images/{}?v={}", node.id, node.version)
            });
        }
        Ok(node)
    }

    // Resolving WSL can launch a distro. Keep it outside write transactions.
    fn with_wsl_path(&self, mut node: Node) -> Node {
        if let Some(filename) = node
            .path
            .as_deref()
            .and_then(|path| Path::new(path).file_name())
            && let Some(root) = self.resolve_wsl_images()
        {
            node.path = Some(format!("{root}/{}", filename.to_string_lossy()));
        }
        node
    }

    pub fn list(&self, filter: Filter<'_>) -> Result<Value> {
        let keyword = filter.keyword.unwrap_or("").trim();
        ensure!(
            keyword.chars().count() <= MAX_KEYWORD,
            "搜索词不能超过 {MAX_KEYWORD} 个字符"
        );
        let tag = tag_text(filter.tag.unwrap_or(""))?.to_ascii_lowercase();
        ensure!(
            (1..=100).contains(&filter.limit),
            "每页须为 1 至 100 条记录"
        );
        ensure!(
            !filter.count_only || (!filter.notes_only && filter.before.is_none()),
            "仅计数时不使用分页游标或备注模式"
        );
        let mut conditions = vec!["t.deleting=0"];
        let mut bindings: Vec<(&str, &dyn rusqlite::ToSql)> = Vec::new();
        let sequence;
        if let Some(value) = filter.sequence {
            ensure!(value > 0, "sequence 须为正整数");
            sequence = value;
            conditions.push("t.sequence=:sequence");
            bindings.push((":sequence", &sequence));
        }
        let (from, to, inclusive);
        if let Some(bounds) = filter.bounds {
            (from, to, inclusive) = bounds;
            ensure!(
                from.is_finite() && to.is_finite() && from <= to,
                "时间范围无效"
            );
            conditions.push(if inclusive {
                "t.created_at>=:from AND t.created_at<=:to"
            } else {
                "t.created_at>=:from AND t.created_at<:to"
            });
            bindings.extend([(":from", &from as &dyn rusqlite::ToSql), (":to", &to)]);
        }
        if !keyword.is_empty() {
            conditions.push(concat!("(instr(lower(t.note),lower(:keyword))>0 OR EXISTS (",
                "SELECT 1 FROM image_editor e, json_each(CASE WHEN json_valid(e.marks) THEN e.marks END) mark ",
                "WHERE e.node_id=t.image_id AND mark.type='object' AND json_extract(mark.value,'$.tool')='text' ",
                "AND instr(lower(json_extract(mark.value,'$.text')),lower(:keyword))>0))"));
            bindings.push((":keyword", &keyword));
        }
        if !tag.is_empty() {
            conditions.push("EXISTS (SELECT 1 FROM timeline_tags l JOIN tags ON tags.id=l.tag_id WHERE l.node_id=t.id AND instr(tags.name_key,:tag)>0)");
            bindings.push((":tag", &tag));
        }
        let tag_id;
        if let Some(value) = filter.tag_id {
            check_id(value)?;
            tag_id = value;
            conditions.push(
                "EXISTS (SELECT 1 FROM timeline_tags l WHERE l.node_id=t.id AND l.tag_id=:tag_id)",
            );
            bindings.push((":tag_id", &tag_id));
        }
        if filter.has_note.is_some() || filter.unread.is_some() {
            bindings.push((":whitespace", &NOTE_WHITESPACE));
        }
        let has_note;
        if let Some(value) = filter.has_note {
            has_note = value;
            conditions.push("(trim(t.note,:whitespace)<>'')=:has_note");
            bindings.push((":has_note", &has_note));
        }
        let unread;
        let unread_sql = format!("{UNREAD}=:unread");
        if let Some(value) = filter.unread {
            unread = value;
            conditions.push(&unread_sql);
            bindings.push((":unread", &unread));
        }
        let (before_at, before_id);
        if let Some(before) = filter.before {
            let (timestamp, id) = before.split_once('~').context("截图时间轴分页游标无效")?;
            before_at = timestamp.parse::<f64>()?;
            before_id = id;
            ensure!(
                before.len() <= 80 && before_at.is_finite() && valid_id(id),
                "截图时间轴分页游标无效"
            );
            conditions.push("(t.created_at,t.id)<(:before_at,:before_id)");
            bindings.extend([
                (":before_at", &before_at as &dyn rusqlite::ToSql),
                (":before_id", &before_id),
            ]);
        }
        let db = self.connect()?;
        let tx = db.unchecked_transaction()?;
        let condition = conditions.join(" AND ");
        if filter.count_only {
            let count: i64 = tx.query_row(
                &format!("SELECT count(*) FROM timeline t WHERE {condition}"),
                &bindings[..],
                |r| r.get(0),
            )?;
            return Ok(json!({"count":count}));
        }
        let matching = if keyword.is_empty() {
            "0"
        } else {
            ANNOTATION_MATCH
        };
        let maximum = (filter.limit + 1) as i64;
        bindings.push((":maximum", &maximum));
        let mut statement = tx.prepare(&format!(
            "SELECT {NODE_COLUMNS},{matching} {NODE_FROM} WHERE {condition} ORDER BY t.created_at DESC,t.id DESC LIMIT :maximum"
        ))?;
        let mut rows = statement.query(&bindings[..])?;
        let mut nodes = Vec::with_capacity(filter.limit + 1);
        while let Some(row) = rows.next()? {
            let mut node = Node::row(row)?;
            node.annotation_match = row.get(10)?;
            nodes.push(node);
        }
        let more = nodes.len() > filter.limit;
        nodes.truncate(filter.limit);
        let cursor = nodes
            .last()
            .filter(|_| more)
            .map(|node| format!("{}~{}", node.created_at, node.id));
        let mut tags = if filter.notes_only || nodes.is_empty() {
            HashMap::new()
        } else {
            Self::tags_for(&tx, nodes.iter().map(|node| node.id.as_str()))?
        };
        let legacy_text = !filter.notes_only
            && tx
                .query_row(
                    &format!("SELECT 1 FROM blocks WHERE {LEGACY_TEXT} LIMIT 1"),
                    [],
                    |_| Ok(()),
                )
                .optional()?
                .is_some();
        drop(rows);
        drop(statement);
        tx.commit()?;
        let mut page = Vec::with_capacity(nodes.len());
        for mut node in nodes {
            page.push(if filter.notes_only {
                json!({"sequence":node.sequence,"created_at":node.created_at,"note":node.note})
            } else {
                node.tags = tags.remove(&node.id).unwrap_or_default();
                serde_json::to_value(self.with_wsl_path(self.image_metadata(node)?))?
            });
        }
        let mut result = json!({"items":page,"next_before":cursor});
        if legacy_text {
            result["legacy_text_url"] = json!("/api/draft/timeline/legacy-text");
        }
        Ok(result)
    }

    pub fn get(&self, id: &str) -> Result<Node> {
        check_id(id)?;
        let db = self.connect()?;
        Ok(self.with_wsl_path(self.metadata(&db, get_node(&db, id)?)?))
    }

    pub fn by_sequence(&self, sequence: i64) -> Result<Node> {
        ensure!(sequence > 0, "sequence 须为正整数");
        let db = self.connect()?;
        let node = db
            .query_row(
                &format!("SELECT {NODE_COLUMNS} {NODE_FROM} WHERE t.sequence=?1 AND t.deleting=0"),
                [sequence],
                Node::row,
            )
            .optional()?
            .ok_or_else(|| missing("找不到这条记录"))?;
        Ok(self.with_wsl_path(self.metadata(&db, node)?))
    }

    pub fn stage_upload(&self, image: ImageData<'_>) -> Result<String> {
        image.validate()?;
        let mut uploads = self.uploads.lock().unwrap();
        uploads.retain(|_, upload| upload.added.elapsed() < Duration::from_secs(900));
        if uploads.len() >= 16
            && let Some(oldest) = uploads
                .iter()
                .min_by_key(|(_, upload)| upload.added)
                .map(|(id, _)| id.clone())
        {
            uploads.remove(&oldest);
        }
        let mut file = tempfile::tempfile()?;
        file.write_all(image.bytes)?;
        let id = id();
        uploads.insert(
            id.clone(),
            DraftUpload {
                file,
                filename: image.name.to_owned(),
                mime: image.mime.to_owned(),
                added: Instant::now(),
            },
        );
        Ok(id)
    }

    pub fn create_from_upload(
        &self,
        upload_id: &str,
        fields: Fields<'_>,
        new_tag: Option<&str>,
    ) -> Result<Node> {
        check_id(upload_id)?;
        let key = format!("web-upload:{upload_id}");
        let fingerprint = format!(
            "{:x}",
            Sha256::digest(serde_json::to_vec(&(fields.note, fields.tags, new_tag))?)
        );
        let mut uploads = self.uploads.lock().unwrap();
        if let Some(sequence) = Self::previous_creation(&self.connect()?, &key, &fingerprint)? {
            return self.by_sequence(sequence);
        }
        let upload = uploads
            .get_mut(upload_id)
            .filter(|upload| upload.added.elapsed() < Duration::from_secs(900))
            .ok_or_else(|| missing("临时图片已失效，请重试上传"))?;
        let mut bytes = Vec::new();
        upload.file.rewind()?;
        upload.file.read_to_end(&mut bytes)?;
        let node = self.create(Creation {
            fields,
            image: Some(ImageData {
                bytes: &bytes,
                mime: &upload.mime,
                name: &upload.filename,
            }),
            at: None,
            retry: Some((&key, &fingerprint)),
            screenshot: false,
            editor: None,
            new_tag,
        })?;
        uploads.remove(upload_id);
        Ok(node)
    }

    fn previous_creation(db: &Connection, key: &str, fingerprint: &str) -> Result<Option<i64>> {
        let previous = db
            .query_row(
                "SELECT fingerprint,sequence FROM mcp_timeline_creations WHERE key=?1",
                [key],
                |row| Ok((row.get::<_, String>(0)?, row.get::<_, i64>(1)?)),
            )
            .optional()?;
        if let Some((saved, sequence)) = previous {
            ensure!(saved == fingerprint, "idempotency_key 已用于不同的新建请求");
            return Ok(Some(sequence));
        }
        Ok(None)
    }

    pub fn create(&self, input: Creation<'_>) -> Result<Node> {
        let note = input.fields.note.unwrap_or("");
        check_note(note)?;
        ensure!(
            !blank(note) || input.image.is_some(),
            "请先输入备注或添加图片"
        );
        if let Some(image) = &input.image {
            image.validate()?;
        }
        if let Some((base, marks)) = input.editor {
            let image = input.image.as_ref().context("涂鸦需要截图")?;
            ImageData {
                bytes: base,
                ..*image
            }
            .validate()?;
            validate_marks(marks)?;
        }
        let _media = self.media.lock().unwrap();
        let mut db = self.connect()?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        if let Some((key, fingerprint)) = input.retry
            && let Some(sequence) = Self::previous_creation(&tx, key, fingerprint)?
        {
            drop(tx);
            return self.by_sequence(sequence);
        }
        let id = id();
        let at = input.at.unwrap_or_else(now);
        ensure!(at.is_finite(), "创建时间无效");
        let mut installed = if let Some(image) = &input.image {
            let file = image_filename(&id, "0", image.mime)?;
            tx.execute(
                "INSERT INTO images VALUES (?1,?2,?3,?4)",
                params![id, image.name, image.mime, input.screenshot],
            )?;
            let original = input.editor.map_or(image.bytes, |(base, _)| base);
            Some(self.install(&file, original)?)
        } else {
            None
        };
        tx.execute(
            "INSERT INTO timeline (id,image_id,created_at,note,note_revision) VALUES (?1,?2,?3,?4,?5)",
            params![id, installed.as_ref().map(|_| &id), at, note, i64::from(!blank(note))],
        )?;
        let sequence = tx.last_insert_rowid();
        let mut rendered = None;
        if let Some((_, marks)) = input.editor {
            let image = input.image.as_ref().context("涂鸦需要截图")?;
            let version = crate::timeline::id();
            let file = image_filename(&id, &version, image.mime)?;
            rendered = Some(self.install(&file, image.bytes)?);
            tx.execute(
                "INSERT INTO image_versions VALUES (?1,?2,1,?3)",
                params![id, version, image.mime],
            )?;
            tx.execute(
                "INSERT INTO image_editor VALUES (?1,'0',?2)",
                params![id, serde_json::to_string(marks)?],
            )?;
        }
        let mut tags = input.fields.tags.unwrap_or_default().to_vec();
        if let Some(name) = input.new_tag {
            tags.push(capture_tag(&tx, name)?);
        }
        apply_fields(
            &tx,
            &id,
            &Fields {
                note: None,
                tags: Some(&tags),
                ..input.fields
            },
        )?;
        if let Some((key, fingerprint)) = input.retry {
            tx.execute(
                "INSERT INTO mcp_timeline_creations VALUES (?1,?2,?3)",
                params![key, fingerprint, sequence],
            )?;
        }
        let node = self.metadata(&tx, get_node(&tx, &id)?)?;
        tx.commit()?;
        if let Some(asset) = &mut installed {
            asset.committed = true;
        }
        if let Some(asset) = &mut rendered {
            asset.committed = true;
        }
        drop(_media);
        Ok(self.with_wsl_path(node))
    }

    pub fn update(&self, id: &str, fields: Fields<'_>, image: ImageChange<'_>) -> Result<Node> {
        self.update_image(id, fields, image, None, None, false)
    }

    pub fn attach(&self, id: &str, fields: Fields<'_>, image: ImageData<'_>) -> Result<Node> {
        self.update_image(id, fields, ImageChange::Set(image), None, None, true)
    }

    pub fn annotate(
        &self,
        id: &str,
        version: Option<&str>,
        png: &[u8],
        marks: Option<&Value>,
    ) -> Result<Node> {
        let node = self.get(id)?;
        ensure!(node.mime().is_some(), "找不到草稿图片");
        if let Some(marks) = marks {
            validate_marks(marks)?;
        }
        self.update_image(
            id,
            Fields::default(),
            ImageChange::Set(ImageData {
                bytes: png,
                mime: "image/png",
                name: &node.name,
            }),
            Some(version.unwrap_or(&node.version)),
            marks,
            false,
        )
    }

    fn update_image(
        &self,
        id: &str,
        fields: Fields<'_>,
        image: ImageChange<'_>,
        expected_version: Option<&str>,
        marks: Option<&Value>,
        attach_only: bool,
    ) -> Result<Node> {
        check_id(id)?;
        if let ImageChange::Set(ref image) = image {
            image.validate()?;
        }
        let _media = self.media.lock().unwrap();
        let mut db = self.connect()?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let current = get_node(&tx, id)?;
        current.check_revision(fields.expected_revision)?;
        ensure!(
            !attach_only || current.original_mime.is_none(),
            "这条记录已经有图片"
        );
        if expected_version.is_some_and(|version| version != current.version) {
            return Err(conflict("截图图片已更新，请重新打开图像编辑"));
        }
        apply_fields(&tx, id, &fields)?;
        let mut installed = None;
        match image {
            ImageChange::Keep => (),
            ImageChange::Remove => queue_image_deletion(&tx, &current)?,
            ImageChange::Set(image) => {
                if current.original_mime.is_none() {
                    tx.execute(
                        "INSERT INTO images VALUES (?1,?2,?3,0)",
                        params![id, image.name, image.mime],
                    )?;
                    tx.execute("UPDATE timeline SET image_id=id WHERE id=?1", [id])?;
                } else {
                    tx.execute(
                        "UPDATE images SET name=?2 WHERE id=?1",
                        params![id, image.name],
                    )?;
                }
                let version = crate::timeline::id();
                let file = image_filename(id, &version, image.mime)?;
                installed = Some(self.install(&file, image.bytes)?);
                tx.execute("UPDATE image_versions SET active=0 WHERE node_id=?1", [id])?;
                tx.execute(
                    "INSERT INTO image_versions VALUES (?1,?2,1,?3)",
                    params![id, version, image.mime],
                )?;
                if let Some(marks) =
                    marks.filter(|marks| marks.as_array().is_some_and(|list| !list.is_empty()))
                {
                    let base = tx
                        .query_row(
                            "SELECT base_version FROM image_editor WHERE node_id=?1",
                            [id],
                            |row| row.get::<_, String>(0),
                        )
                        .optional()?
                        .unwrap_or(current.version);
                    tx.execute(
                        "INSERT INTO image_editor VALUES (?1,?2,?3) ON CONFLICT(node_id)
                         DO UPDATE SET base_version=excluded.base_version, marks=excluded.marks",
                        params![id, base, serde_json::to_string(marks)?],
                    )?;
                } else {
                    tx.execute("DELETE FROM image_editor WHERE node_id=?1", [id])?;
                }
            }
        }
        let node = self.metadata(&tx, get_node(&tx, id)?)?;
        tx.commit()?;
        if let Some(asset) = &mut installed {
            asset.committed = true;
        }
        self.cleanup(&db)?;
        drop(_media);
        Ok(self.with_wsl_path(node))
    }

    pub fn delete(&self, id: &str, expected_revision: Option<i64>) -> Result<()> {
        check_id(id)?;
        let _media = self.media.lock().unwrap();
        let mut db = self.connect()?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let node = get_node(&tx, id)?;
        node.check_revision(expected_revision)?;
        queue_image_deletion(&tx, &node)?;
        tx.execute("DELETE FROM timeline WHERE id=?1", [id])?;
        tx.commit()?;
        self.cleanup(&db)?;
        Ok(())
    }

    pub fn editor(&self, id: &str, version: &str) -> Result<Value> {
        let db = self.connect()?;
        let node = get_node(&db, id)?;
        let (mime, _, marks) = image_source(&db, &node, Some(version))?;
        Ok(json!({"marks":marks,"mime":mime}))
    }

    pub fn image(&self, id: &str, editor: Option<&str>) -> Result<(String, Vec<u8>)> {
        check_id(id)?;
        let db = self.connect()?;
        let node = get_node(&db, id)?;
        let (mime, version, _) = image_source(&db, &node, editor)?;
        let file = self.images.join(image_filename(id, &version, &mime)?);
        verify_entry(&file, false).map_err(|_| missing("受管图片已丢失或无法读取"))?;
        ensure!(
            fs::metadata(&file)?.len() <= MAX_IMAGE_BYTES as u64,
            "受管图片超出允许大小"
        );
        Ok((mime, fs::read(file)?))
    }

    pub fn legacy_text(&self) -> Result<String> {
        let db = self.connect()?;
        let mut query = db.prepare(&format!(
            "SELECT text FROM blocks WHERE {LEGACY_TEXT} ORDER BY position"
        ))?;
        let result: String = query
            .query_map([], |r| r.get::<_, String>(0))?
            .collect::<rusqlite::Result<String>>()?;
        if result.is_empty() {
            return Err(missing("暂无可下载的旧草稿文字"));
        }
        Ok(result)
    }

    pub fn tags(&self, keyword: &str, id: Option<&str>) -> Result<Vec<Tag>> {
        if let Some(id) = id {
            check_id(id)?;
        }
        let keyword = tag_text(keyword)?.to_ascii_lowercase();
        let db = self.connect()?;
        let mut statement = db.prepare(
            "SELECT id,name,color FROM tags WHERE (?1 IS NULL OR id=?1) AND instr(name_key,?2)>0 ORDER BY created_at,id",
        )?;
        Ok(statement
            .query_map(params![id, keyword], read_tag)?
            .collect::<rusqlite::Result<_>>()?)
    }

    pub fn save_tag(
        &self,
        id: Option<&str>,
        name: Option<&str>,
        color: Option<&str>,
    ) -> Result<Tag> {
        let mut db = self.connect()?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        let tag = save_tag(&tx, id, name, color)?;
        tx.commit()?;
        Ok(tag)
    }

    pub fn delete_tag(&self, id: &str) -> Result<()> {
        check_id(id)?;
        let db = self.connect()?;
        if db.execute("DELETE FROM tags WHERE id=?1", [id])? == 0 {
            return Err(missing("找不到该标签"));
        }
        Ok(())
    }

    pub fn set_tags(&self, id: &str, tags: &[String], new_tag: Option<&str>) -> Result<Node> {
        check_id(id)?;
        let mut db = self.connect()?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        get_node(&tx, id)?;
        let mut tags = tags.to_vec();
        if let Some(name) = new_tag {
            tags.push(capture_tag(&tx, name)?);
        }
        apply_fields(
            &tx,
            id,
            &Fields {
                tags: Some(&tags),
                ..Fields::default()
            },
        )?;
        let node = self.metadata(&tx, get_node(&tx, id)?)?;
        tx.commit()?;
        Ok(self.with_wsl_path(node))
    }

    pub fn select(&self, ids: &[String]) -> Result<Vec<Node>> {
        ensure!((1..=256).contains(&ids.len()), "请选择 1 至 256 条记录");
        let mut seen = BTreeSet::new();
        let db = self.connect()?;
        let tx = db.unchecked_transaction()?;
        ids.iter()
            .filter(|id| seen.insert(*id))
            .map(|id| {
                check_id(id)?;
                Ok(self.with_wsl_path(self.metadata(&tx, get_node(&tx, id)?)?))
            })
            .collect()
    }

    pub fn mark_copied(&self, selected: &[Node]) -> Result<()> {
        let mut db = self.connect()?;
        let tx = db.transaction_with_behavior(TransactionBehavior::Immediate)?;
        {
            let mut update = tx.prepare(
                "UPDATE timeline SET read_revision=note_revision WHERE id=?1 AND deleting=0
                 AND note_revision=?2 AND read_revision=?3 AND read_revision<note_revision",
            )?;
            for node in selected {
                update.execute(params![node.id, node.note_revision, node.read_revision])?;
            }
        }
        tx.commit()?;
        Ok(())
    }

    pub fn export_html(&self, ids: &[String]) -> Result<String> {
        let mut output = "<!doctype html><html lang=\"zh-CN\"><meta charset=\"utf-8\"><title>Focus Time 截图时间轴</title><style>body{max-width:900px;margin:2rem auto;font:16px system-ui}article{margin:2rem 0}img{max-width:100%}pre{white-space:pre-wrap}</style><h1>Focus Time 截图时间轴</h1>".to_owned();
        let mut image_bytes = 0;
        for node in self.select(ids)? {
            output.push_str(&format!(
                "<article><h2>#{} · {}</h2>",
                node.sequence,
                escape_html(&node.name)
            ));
            if node.mime().is_some() {
                let (mime, bytes) = self.image(&node.id, None)?;
                image_bytes += bytes.len();
                ensure!(
                    image_bytes <= 32 * 1024 * 1024,
                    "导出的图片合计不能超过 32 MiB"
                );
                output.push_str(&format!(
                    "<img alt=\"\" src=\"data:{mime};base64,{}\">",
                    STANDARD.encode(bytes)
                ));
            }
            output.push_str(&format!("<pre>{}</pre></article>", escape_html(&node.note)));
        }
        output.push_str("</html>");
        Ok(output)
    }

    pub fn option<T: for<'de> Deserialize<'de>>(&self, key: &str) -> Result<Option<T>> {
        let db = self.connect()?;
        let value: Option<String> = db
            .query_row(
                "SELECT value FROM desktop_settings WHERE key=?1",
                [key],
                |row| row.get(0),
            )
            .optional()?;
        value
            .map(|value| serde_json::from_str(&value).map_err(Into::into))
            .transpose()
    }

    pub fn set_option(&self, key: &str, value: impl Serialize) -> Result<()> {
        self.connect()?.execute(
            "INSERT OR REPLACE INTO desktop_settings VALUES (?1,?2)",
            params![key, serde_json::to_string(&value)?],
        )?;
        Ok(())
    }

    pub fn mcp_token(&self) -> Result<Option<String>> {
        Ok(self
            .connect()?
            .query_row("SELECT token FROM mcp_access WHERE id=1", [], |row| {
                row.get(0)
            })?)
    }

    pub fn set_mcp_token(&self, token: Option<&str>) -> Result<()> {
        self.connect()?
            .execute("UPDATE mcp_access SET token=?1 WHERE id=1", [token])?;
        Ok(())
    }

    pub fn tool_enabled(&self, name: &str) -> Result<Option<bool>> {
        Ok(self
            .connect()?
            .query_row(
                "SELECT enabled FROM mcp_tool_settings WHERE name=?1",
                [name],
                |row| row.get(0),
            )
            .optional()?)
    }

    pub fn set_tool_enabled(&self, name: &str, enabled: bool) -> Result<()> {
        self.connect()?.execute(
            "INSERT OR REPLACE INTO mcp_tool_settings VALUES (?1,?2)",
            params![name, enabled],
        )?;
        Ok(())
    }
}

struct Installed {
    path: PathBuf,
    committed: bool,
}

impl Drop for Installed {
    fn drop(&mut self) {
        if !self.committed {
            let _ = fs::remove_file(&self.path);
        }
    }
}

fn get_node(db: &Connection, id: &str) -> Result<Node> {
    db.query_row(
        &format!("SELECT {NODE_COLUMNS} {NODE_FROM} WHERE t.id=?1 AND t.deleting=0"),
        [id],
        Node::row,
    )
    .optional()?
    .ok_or_else(|| missing("找不到这条记录"))
}

fn read_tag(row: &Row<'_>) -> rusqlite::Result<Tag> {
    Ok(Tag {
        id: row.get(0)?,
        name: row.get(1)?,
        color: row
            .get::<_, Option<String>>(2)?
            .unwrap_or_else(|| PALETTE[0].into()),
    })
}

fn save_tag(
    db: &Connection,
    existing: Option<&str>,
    name: Option<&str>,
    color: Option<&str>,
) -> Result<Tag> {
    let name = name.map(tag_text).transpose()?;
    ensure!(
        name.is_none_or(|value| !value.is_empty()),
        "标签名称不能为空"
    );
    let color = color
        .map(|value| {
            ensure!(
                value.len() == 7
                    && value.starts_with('#')
                    && value[1..].bytes().all(|c| c.is_ascii_hexdigit()),
                "标签颜色须为 #RRGGBB"
            );
            Ok::<_, anyhow::Error>(value.to_ascii_lowercase())
        })
        .transpose()?;
    if let Some(existing) = existing {
        check_id(existing)?;
        ensure!(name.is_some() || color.is_some(), "请提供标签名称或颜色");
        if db.execute(
            "UPDATE tags SET name=coalesce(?2,name),name_key=coalesce(lower(?2),name_key),color=coalesce(?3,color) WHERE id=?1",
            params![existing, name, color],
        )? == 0 {
            return Err(missing("找不到该标签"));
        }
        return Ok(db.query_row(
            "SELECT id,name,color FROM tags WHERE id=?1",
            [existing],
            read_tag,
        )?);
    }
    let name = name.context("请提供标签名称")?;
    let color = match color {
        Some(color) => color,
        None => {
            let used: BTreeSet<_> = db
                .prepare("SELECT color FROM tags WHERE color IS NOT NULL")?
                .query_map([], |row| row.get::<_, String>(0))?
                .collect::<rusqlite::Result<_>>()?;
            PALETTE
                .iter()
                .find(|color| !used.contains(**color))
                .copied()
                .unwrap_or(PALETTE[0])
                .to_owned()
        }
    };
    let id = id();
    db.execute(
        "INSERT INTO tags VALUES (?1,?2,lower(?2),?3,?4)",
        params![id, name, now(), color],
    )?;
    Ok(Tag {
        id,
        name: name.into(),
        color,
    })
}

fn capture_tag(db: &Connection, name: &str) -> Result<String> {
    let key = tag_text(name)?.to_ascii_lowercase();
    let existing = db
        .query_row("SELECT id FROM tags WHERE name_key=?1", [&key], |row| {
            row.get::<_, String>(0)
        })
        .optional()?;
    match existing {
        Some(id) => Ok(id),
        None => Ok(save_tag(db, None, Some(name), None)?.id),
    }
}
fn apply_fields(db: &Connection, id: &str, fields: &Fields<'_>) -> Result<()> {
    if let Some(note) = fields.note {
        check_note(note)?;
        db.execute(
            "UPDATE timeline SET read_revision=CASE WHEN ?3 AND note<>?2 THEN note_revision+1 ELSE read_revision END,
             note_revision=note_revision+(note<>?2),note=?2 WHERE id=?1", params![id, note, blank(note)],
        )?;
    }
    if let Some(tags) = fields.tags {
        let tags: BTreeSet<_> = tags.iter().collect();
        ensure!(tags.len() <= 256, "标签数量超出允许范围");
        db.execute("DELETE FROM timeline_tags WHERE node_id=?1", [id])?;
        for tag in tags {
            check_id(tag)?;
            if db.execute(
                "INSERT INTO timeline_tags SELECT ?1,id FROM tags WHERE id=?2",
                params![id, tag],
            )? == 0
            {
                return Err(missing("找不到该标签"));
            }
        }
    }
    if let Some(unread) = fields.unread {
        db.execute(
            "UPDATE timeline SET read_revision=CASE WHEN ?2 THEN -1 ELSE note_revision END WHERE id=?1",
            params![id, unread],
        )?;
    }
    Ok(())
}

fn image_source(
    db: &Connection,
    node: &Node,
    editor: Option<&str>,
) -> Result<(String, String, Option<Value>)> {
    let mime = node.mime().ok_or_else(|| missing("找不到草稿图片"))?;
    if let Some(editor) = editor {
        if editor != node.version {
            return Err(conflict("截图图片已更新，请重新打开图像编辑"));
        }
        let base: Option<(String, String, Option<String>)> = db.query_row(
            "SELECT e.base_version,e.marks,v.mime FROM image_editor e
             LEFT JOIN image_versions v ON v.node_id=e.node_id AND v.version=e.base_version WHERE e.node_id=?1",
            [&node.id], |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
        ).optional()?;
        if let Some((version, marks, base_mime)) = base {
            let selected_mime = if version == "0" {
                node.original_mime.as_deref().unwrap_or("image/png")
            } else {
                base_mime.as_deref().unwrap_or("image/png")
            };
            return Ok((
                selected_mime.to_owned(),
                version,
                Some(serde_json::from_str(&marks)?),
            ));
        }
    }
    Ok((mime.to_owned(), node.version.clone(), None))
}

fn queue_image_deletion(db: &Connection, node: &Node) -> Result<()> {
    if let Some(mime) = &node.original_mime {
        let mut filenames = vec![image_filename(&node.id, "0", mime)?];
        let mut statement = db
            .prepare("SELECT version,mime FROM image_versions WHERE node_id=?1 AND version<>'0'")?;
        let mut rows = statement.query([&node.id])?;
        while let Some(row) = rows.next()? {
            filenames.push(image_filename(
                &node.id,
                &row.get::<_, String>(0)?,
                row.get::<_, Option<String>>(1)?
                    .as_deref()
                    .unwrap_or("image/png"),
            )?);
        }
        for name in filenames {
            db.execute(
                "INSERT OR IGNORE INTO pending_image_cleanup VALUES (?1)",
                [&name],
            )?;
        }
        db.execute("DELETE FROM blocks WHERE image_id=?1", [&node.id])?;
        db.execute("DELETE FROM images WHERE id=?1", [&node.id])?;
    }
    Ok(())
}

fn validate_marks(marks: &Value) -> Result<()> {
    let entries = marks.as_array().context("须提供涂鸦列表")?;
    ensure!(
        serde_json::to_vec(marks)?.len() <= 2 * 1024 * 1024,
        "涂鸦数据超出允许大小"
    );
    let number = |value: &Value| value.as_f64().filter(|v| v.abs() <= f64::from(i32::MAX));
    for entry in entries {
        let tool = entry["tool"].as_str().context("涂鸦工具无效")?;
        ensure!(
            matches!(
                tool,
                "brush" | "rectangle" | "ellipse" | "line" | "arrow" | "text"
            ),
            "涂鸦工具无效"
        );
        let color = entry["color"].as_str().context("涂鸦颜色无效")?;
        ensure!(
            color.len() == 7
                && color.starts_with('#')
                && color[1..].bytes().all(|c| c.is_ascii_hexdigit()),
            "涂鸦颜色无效"
        );
        let points = entry["points"].as_array().context("涂鸦坐标无效")?;
        ensure!(
            !points.is_empty() && (tool == "brush" || points.len() == 2),
            "涂鸦坐标无效"
        );
        for point in points {
            ensure!(
                number(&point["x"]).is_some() && number(&point["y"]).is_some(),
                "涂鸦坐标无效"
            );
        }
        if tool == "text" {
            let text = entry["text"].as_str().context("涂鸦文字无效")?;
            let lines = entry["lines"].as_array().context("涂鸦文字无效")?;
            ensure!(
                !text.is_empty()
                    && text.chars().count() <= 1024
                    && !lines.is_empty()
                    && lines.iter().all(Value::is_string)
                    && number(&points[1]["x"]) > number(&points[0]["x"])
                    && number(&points[1]["y"]) > number(&points[0]["y"]),
                "涂鸦文字无效"
            );
        } else {
            ensure!(
                number(&entry["weight"]).is_some_and(|width| width > 0.0),
                "涂鸦线宽无效"
            );
        }
    }
    Ok(())
}

pub fn escape_html(input: &str) -> String {
    input
        .replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
        .replace('\'', "&#39;")
}
