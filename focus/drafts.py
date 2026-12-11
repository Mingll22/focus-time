import base64
import hashlib
import io
import json
import logging
import math
import os
import re
import secrets
import sqlite3
import stat
import struct
import subprocess
import tempfile
import threading
import time
import unicodedata
import uuid
import zlib
from contextlib import closing, contextmanager
from datetime import date, datetime
from html import escape
from pathlib import Path, PureWindowsPath
from urllib.parse import unquote, urlsplit

from .tracker import midnight


MAX_IMAGE_BYTES = 24 * 1024 * 1024
MAX_EDITOR_BYTES = 2 * 1024 * 1024
MAX_SELECTION_NODES = 256
MAX_EXPORT_IMAGE_BYTES = 32 * 1024 * 1024
MAX_NOTE_CHARS = 20_000
MAX_KEYWORD_CHARS = 2000
MAX_TAG_CHARS = 64
TAG_COLOR_PATTERN = r"^#[0-9a-fA-F]{6}$"
TAG_COLORS = (
    "#db707d", "#d88053", "#d0a34a", "#a7ad52",
    "#78aa62", "#58a77f", "#4ca4a0", "#4f9abd",
    "#6d94d6", "#8587d3", "#a57cc9", "#c37ab5",
    "#a8655b", "#ba8c6a", "#728fa0", "#a18496",
)
_TAG_CASE = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
# Match the timeline editor's String.trim() when classifying saved notes.
_NOTE_WHITESPACE = ("\t\n\v\f\r \xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007"
                    "\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff")
MAX_TIMELINE_PAGE = 100
MAX_IMAGE_PIXELS = 64_000_000
IMAGE_TYPES = {
    "image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/bmp": ".bmp",
}
UPLOAD_TYPES = {mime: mime for mime in IMAGE_TYPES} | {"image/x-ms-bmp": "image/bmp"}
IMAGE_SUFFIXES = {*IMAGE_TYPES.values(), ".jpeg"}
IMAGE_ID = re.compile(r"[0-9a-f]{32}")
MANAGED_STEM = re.compile(r"([0-9a-f]{32})(?:-[0-9a-f]{32})?")
ORIGINAL_VERSION = "0"
WINDOWS_DRIVE = re.compile(r"[a-zA-Z]:[/\\]")
WSL_SHARE = re.compile(r"\\\\(?:wsl\.localhost|wsl\$)\\[^\\]+\\", re.IGNORECASE)


class DraftDeleteError(Exception):
    pass


class DraftImageConflict(Exception):
    pass


class DraftNoteConflict(Exception):
    pass


class DraftImageMissing(LookupError):
    pass


def _check_dimensions(width, height):
    if not (0 < width <= 16384 and 0 < height <= 16384 and width * height <= MAX_IMAGE_PIXELS):
        raise ValueError("图片尺寸超出限制")


def _check_png(data):
    if len(data) < 45 or data[8:16] != b"\0\0\0\rIHDR":
        raise ValueError("PNG 文件头无效")
    _check_dimensions(*struct.unpack_from(">II", data, 16))
    depth, color, compression, filtering, interlace = data[24:29]
    depths = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
    if depth not in depths.get(color, ()) or compression or filtering or interlace not in (0, 1):
        raise ValueError("PNG 文件头无效")
    view = memoryview(data)
    offset, has_pixels = 8, False
    while offset + 12 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, offset)
        end = offset + 12 + length
        if end > len(data):
            break
        crc, = struct.unpack_from(">I", data, end - 4)
        if zlib.crc32(view[offset + 4:end - 4]) != crc:
            raise ValueError("PNG 数据校验失败")
        if kind == b"IDAT" and length:
            has_pixels = True
        if kind == b"IEND" and length == 0 and end == len(data) and has_pixels:
            return
        offset = end
    raise ValueError("PNG 文件不完整")


def _check_jpeg(data):
    if not data.endswith(b"\xff\xd9"):
        raise ValueError("JPEG 文件不完整")
    offset, has_frame = 2, False
    frame_markers = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
    while offset + 4 < len(data) and data[offset] == 0xFF:
        while offset < len(data) and data[offset] == 0xFF:
            offset += 1
        if offset + 3 >= len(data):
            break
        marker = data[offset]
        length, = struct.unpack_from(">H", data, offset + 1)
        end = offset + 1 + length
        if length < 2 or end >= len(data):
            break
        if marker in frame_markers and length >= 8:
            height, width = struct.unpack_from(">HH", data, offset + 4)
            _check_dimensions(width, height)
            has_frame = True
        if marker == 0xDA and length >= 6 and has_frame and end < len(data) - 2:
            return
        offset = end
    raise ValueError("JPEG 文件结构无效")


def _gif_end_of_blocks(data, offset):
    while offset < len(data):
        length = data[offset]
        offset += 1
        if not length:
            return offset
        offset += length
    raise ValueError("GIF 文件不完整")


def _check_gif(data):
    if len(data) < 14:
        raise ValueError("GIF 文件不完整")
    _check_dimensions(*struct.unpack_from("<HH", data, 6))
    flags = data[10]
    offset = 13 + (3 << ((flags & 7) + 1) if flags & 0x80 else 0)
    has_frame = False
    while offset < len(data):
        marker = data[offset]
        if marker == 0x3B and offset == len(data) - 1 and has_frame:
            return
        if marker == 0x21 and offset + 2 < len(data):
            offset = _gif_end_of_blocks(data, offset + 2)
            continue
        if marker != 0x2C or offset + 10 >= len(data):
            break
        _check_dimensions(*struct.unpack_from("<HH", data, offset + 5))
        flags = data[offset + 9]
        offset += 10 + (3 << ((flags & 7) + 1) if flags & 0x80 else 0)
        if offset + 2 >= len(data) or not 2 <= data[offset] <= 8 or not data[offset + 1]:
            break
        offset = _gif_end_of_blocks(data, offset + 1)
        has_frame = True
    raise ValueError("GIF 文件结构无效")


def _check_bmp(data):
    if len(data) < 26:
        raise ValueError("BMP 文件不完整")
    size, offset, header = struct.unpack_from("<I4xII", data, 2)
    if size != len(data) or not 14 + header <= offset < size:
        raise ValueError("BMP 文件结构无效")
    if header == 12:
        width, height, planes, bits = struct.unpack_from("<HHHH", data, 18)
        compression, compressed_size = 0, 0
    elif header in (40, 52, 56, 108, 124):
        width, height, planes, bits, compression, compressed_size = struct.unpack_from("<iiHHII", data, 18)
    else:
        raise ValueError("BMP 文件头无效")
    _check_dimensions(width, abs(height))
    bit_depths = {0: (1, 4, 8, 16, 24, 32), 1: (8,), 2: (4,), 3: (16, 32), 6: (16, 32)}
    if planes != 1 or bits not in bit_depths.get(compression, ()):
        raise ValueError("BMP 像素格式无效")
    pixels_size = compressed_size if compression in (1, 2) else ((width * bits + 31) // 32) * 4 * abs(height)
    if not 0 < pixels_size <= size - offset:
        raise ValueError("BMP 文件不完整")


def _image_mime(data):
    if not 0 < len(data) <= MAX_IMAGE_BYTES:
        raise ValueError("图片大小须在 24 MiB 以内")
    for signatures, mime, validate in (
        ((b"\x89PNG\r\n\x1a\n",), "image/png", _check_png),
        ((b"\xff\xd8\xff",), "image/jpeg", _check_jpeg),
        ((b"GIF87a", b"GIF89a"), "image/gif", _check_gif),
        ((b"BM",), "image/bmp", _check_bmp),
    ):
        if data.startswith(signatures):
            validate(data)
            return mime
    raise ValueError("仅支持 PNG、JPEG、GIF 和 BMP 图片")


def _wsl_call(*args):
    if os.name == "nt":
        command = ["wsl.exe", "--exec", *args]
        flags = subprocess.CREATE_NO_WINDOW
    else:
        command, flags = args, 0
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                                timeout=4, creationflags=flags, check=True)
        return result.stdout.decode("utf-8").rstrip("\r\n")
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None


def _source_path(source):
    if not isinstance(source, str) or not source or len(source) > 32767:
        raise ValueError("请输入本机图片的绝对路径")
    if source.lower().startswith("file:"):
        uri = urlsplit(source)
        if uri.netloc.lower() not in ("", "localhost") or uri.query or uri.fragment:
            raise ValueError("仅支持本机 file:// 图片路径")
        source = unquote(uri.path, errors="strict")
        if source.startswith("/") and WINDOWS_DRIVE.match(source[1:]):
            source = source[1:]
    if any(ord(char) < 32 for char in source):
        raise ValueError("图片路径含无效字符")
    if WINDOWS_DRIVE.match(source):
        if ":" in source[2:] or PureWindowsPath(source).is_reserved():
            raise ValueError("图片路径含无效字符")
        if os.name != "nt":
            source = _wsl_call("wslpath", "-u", source)
    elif source.startswith("/") and not source.startswith("//"):
        if os.name == "nt":
            source = _wsl_call("wslpath", "-w", source)
    else:
        raise ValueError("请输入本机图片的绝对路径")
    if not source or not Path(source).is_absolute():
        raise ValueError("当前环境无法访问此路径")
    return Path(source)


def _read_local_image(path):
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise OSError("图片路径须指向文件")
        return stream.read(MAX_IMAGE_BYTES + 1)


def _install_image(file, data):
    temporary = file.with_suffix(".part")
    with temporary.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(file)


def _editor_marks(marks):
    def number(value):
        return type(value) in (int, float) and -(2**31 - 1) <= value <= 2**31 - 1

    if not isinstance(marks, list):
        raise ValueError("涂鸦数据须为列表")
    for mark in marks:
        if not isinstance(mark, dict):
            raise ValueError("涂鸦对象无效")
        tool, color, points = mark.get("tool"), mark.get("color"), mark.get("points")
        if (tool not in ("text", "brush", "rectangle", "ellipse", "line", "arrow")
                or not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color)
                or not isinstance(points, list) or not points or (tool != "brush" and len(points) != 2)):
            raise ValueError("涂鸦对象无效")
        if not all(isinstance(point, dict) and number(point.get("x")) and number(point.get("y"))
                   for point in points):
            raise ValueError("涂鸦坐标无效")
        if tool == "text":
            text, lines = mark.get("text"), mark.get("lines")
            if (not isinstance(text, str) or not 0 < len(text) <= 1024 or not isinstance(lines, list)
                    or not lines or not all(isinstance(line, str) for line in lines)
                    or points[1]["x"] <= points[0]["x"] or points[1]["y"] <= points[0]["y"]):
                raise ValueError("涂鸦文字无效")
        elif not number(mark.get("weight")) or mark["weight"] <= 0:
            raise ValueError("涂鸦线宽无效")
    data = json.dumps(marks, ensure_ascii=False, separators=(",", ":"))
    if len(data.encode("utf-8")) > MAX_EDITOR_BYTES:
        raise ValueError("涂鸦数据超过 2 MiB")
    return data if marks else None


def _node_id(value):
    if not isinstance(value, str) or not IMAGE_ID.fullmatch(value):
        raise ValueError("记录编号无效")
    return value


def _tag_text(value, *, allow_empty=False):
    if not isinstance(value, str) or len(value) > MAX_TAG_CHARS or any(ord(c) < 32 for c in value):
        raise ValueError(f"标签须为不超过 {MAX_TAG_CHARS} 个字符的单行文字")
    text = value.strip()
    if not text and not allow_empty:
        raise ValueError("请输入标签名称")
    return text


def _capture_tag_key(value):
    return "".join(unicodedata.normalize("NFKC", value).casefold().split())


def _tag_color(value):
    if not isinstance(value, str) or not re.fullmatch(TAG_COLOR_PATTERN, value):
        raise ValueError("标签颜色须为 #RRGGBB 格式")
    return value.lower()


def _unused_tag_color(used):
    available = [color for color in TAG_COLORS if color not in used]
    if available:
        return secrets.choice(available)
    start = secrets.randbelow(1 << 24)
    for offset in range(min(len(used) + 1, 1 << 24)):
        candidate = f"#{(start + offset) % (1 << 24):06x}"
        if candidate not in used:
            return candidate
    raise ValueError("所有标签颜色均已使用")


def _note(value):
    if not isinstance(value, str) or len(value) > MAX_NOTE_CHARS or "\0" in value:
        raise ValueError(f"备注最多 {MAX_NOTE_CHARS} 个字符")
    value.encode("utf-8", errors="strict")
    return value


def _legacy_notes(db):
    leading = []
    notes = {}
    current = leading
    for row in db.execute("SELECT position, text, image_id FROM blocks ORDER BY position"):
        if row["image_id"] is not None:
            current = notes.setdefault(row["image_id"], [])
            current.extend(leading)
            leading.clear()
        else:
            current.append(row)
    return notes


_TIMELINE_SCHEMA = """
    CREATE TABLE IF NOT EXISTS timeline (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
        id TEXT NOT NULL UNIQUE,
        image_id TEXT UNIQUE REFERENCES images(id) ON DELETE SET NULL,
        created_at REAL NOT NULL,
        note TEXT NOT NULL,
        note_revision INTEGER NOT NULL DEFAULT 0,
        read_revision INTEGER NOT NULL DEFAULT 0,
        deleting INTEGER NOT NULL DEFAULT 0 CHECK (deleting IN (0, 1)),
        CHECK (image_id IS NULL OR image_id = id)
    )
"""
_NODE_COLUMNS = """
    timeline.id, timeline.sequence, coalesce(images.name, '文字记录') AS name, images.mime, timeline.created_at, timeline.note,
    timeline.note_revision, timeline.read_revision,
    coalesce(image_versions.version, '0') AS version, image_versions.mime AS version_mime
"""
_NODE_JOIN = """
    FROM timeline LEFT JOIN images ON images.id = timeline.image_id
    LEFT JOIN image_versions ON image_versions.node_id = images.id AND image_versions.active = 1
"""
_ANNOTATION_KEYWORD_MATCH = """
    EXISTS (
        SELECT 1 FROM image_editor AS editor,
            json_each(CASE WHEN json_valid(editor.marks) THEN editor.marks END) AS mark
        WHERE editor.node_id = timeline.image_id AND mark.type = 'object'
          AND json_extract(mark.value, '$.tool') = 'text'
          AND instr(lower(json_extract(mark.value, '$.text')), lower(?)) > 0
    )
"""
_LEGACY_TEXT_FILTER = "text <> '' AND NOT EXISTS (SELECT 1 FROM blocks WHERE image_id IS NOT NULL)"


def _draft_root(focus_db):
    focus_db = focus_db.resolve()
    legacy = focus_db.with_name(focus_db.name + ".draft")
    # Reserve hyphens for dots and escape underscores so distinct database names stay distinct.
    name = focus_db.name.translate(str.maketrans({".": "-", "-": "_h", "_": "__"}))
    root = focus_db.with_name(name + "-draft")
    if os.path.lexists(legacy):
        if os.path.lexists(root):
            raise FileExistsError(f"旧截图目录和新截图目录同时存在：{legacy}、{root}")
        if not legacy.is_dir() or legacy.resolve() != legacy:
            raise OSError(f"旧截图目录无法验证：{legacy}")
        legacy.rename(root)
    return root


class Drafts:
    def __init__(self, focus_db):
        root = _draft_root(focus_db)
        self.images = root / "images"
        self.images.mkdir(parents=True, exist_ok=True)
        if self.images.resolve() != self.images:
            raise OSError("受管图片目录无法验证")
        self.database = root / "draft.sqlite3"
        self._mapping_lock = threading.Lock()
        self._media_lock = threading.Lock()
        self._upload_lock = threading.Lock()
        self._uploads = {}
        self._wsl_root = None
        self._wsl_retry_at = 0
        with closing(self._connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS draft (
                    id INTEGER PRIMARY KEY CHECK (id = 1), revision INTEGER NOT NULL
                );
                INSERT OR IGNORE INTO draft VALUES (1, 0);
                CREATE TABLE IF NOT EXISTS images (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, mime TEXT NOT NULL, screenshot INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS blocks (
                    position INTEGER PRIMARY KEY, text TEXT, image_id TEXT REFERENCES images(id),
                    CHECK ((text IS NULL) <> (image_id IS NULL))
                );
                CREATE TABLE IF NOT EXISTS image_versions (
                    node_id TEXT NOT NULL REFERENCES images(id) ON DELETE CASCADE,
                    version TEXT NOT NULL,
                    active INTEGER NOT NULL CHECK (active IN (0, 1)), mime TEXT,
                    PRIMARY KEY (node_id, version)
                );
                CREATE UNIQUE INDEX IF NOT EXISTS image_versions_active ON image_versions (node_id) WHERE active = 1;
                CREATE TABLE IF NOT EXISTS image_editor (
                    node_id TEXT PRIMARY KEY REFERENCES images(id) ON DELETE CASCADE,
                    base_version TEXT NOT NULL,
                    marks TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS mcp_access (
                    id INTEGER PRIMARY KEY CHECK (id = 1), token TEXT
                );
                INSERT OR IGNORE INTO mcp_access VALUES (1, NULL);
                CREATE TABLE IF NOT EXISTS mcp_tool_settings (
                    name TEXT PRIMARY KEY, enabled INTEGER NOT NULL CHECK (enabled IN (0, 1))
                );
            """)
            with db:
                db.execute("BEGIN IMMEDIATE")
                self._migrate_timeline(db)
                if not any(col["name"] == "mime" for col in db.execute("PRAGMA table_info(image_versions)")):
                    db.execute("ALTER TABLE image_versions ADD COLUMN mime TEXT")
                self._migrate_legacy(db)
                db.execute("""
                    CREATE TABLE IF NOT EXISTS tags (
                        id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE,
                        created_at REAL NOT NULL, color TEXT
                    )
                """)
                tag_columns = {column["name"] for column in db.execute("PRAGMA table_info(tags)")}
                if "created_at" not in tag_columns:
                    db.execute("ALTER TABLE tags ADD COLUMN created_at REAL NOT NULL DEFAULT 0")
                if "color" not in tag_columns:
                    db.execute("ALTER TABLE tags ADD COLUMN color TEXT")
                uncolored = db.execute("SELECT id FROM tags WHERE color IS NULL ORDER BY rowid").fetchall()
                if uncolored:
                    used = {row[0] for row in db.execute("SELECT color FROM tags WHERE color IS NOT NULL")}
                    for tag in uncolored:
                        color = _unused_tag_color(used)
                        db.execute("UPDATE tags SET color = ? WHERE id = ?", (color, tag["id"]))
                        used.add(color)
                db.execute("""
                    CREATE TABLE IF NOT EXISTS timeline_tags (
                        node_id TEXT NOT NULL REFERENCES timeline(id) ON DELETE CASCADE,
                        tag_id TEXT NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
                        PRIMARY KEY (node_id, tag_id)
                    )
                """)
                db.execute("CREATE INDEX IF NOT EXISTS timeline_tags_by_tag ON timeline_tags (tag_id, node_id)")
                # Keep the sequence after deletion so a delayed retry cannot recreate a removed record.
                db.execute("""
                    CREATE TABLE IF NOT EXISTS mcp_timeline_creations (
                        key TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, sequence INTEGER NOT NULL
                    )
                """)
            pending = db.execute("SELECT id FROM timeline WHERE deleting = 1").fetchall()
            for row in pending:
                try:
                    self._finish_delete(db, row["id"])
                except DraftDeleteError:
                    logging.exception("恢复截图删除失败，截图在时间轴中保留")
            unfinished = db.execute("SELECT DISTINCT node_id FROM image_versions WHERE active = 0").fetchall()
            for row in unfinished:
                self._retry_version_cleanup(db, row["node_id"])

    def _connect(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def mcp_token(self):
        with closing(self._connect()) as db:
            return db.execute("SELECT token FROM mcp_access WHERE id = 1").fetchone()[0]

    def mcp_tool_settings(self):
        with closing(self._connect()) as db:
            return {row["name"]: bool(row["enabled"]) for row in db.execute("SELECT name, enabled FROM mcp_tool_settings")}

    def set_mcp_tool_enabled(self, name, enabled):
        with closing(self._connect()) as db, db:
            db.execute("INSERT INTO mcp_tool_settings (name, enabled) VALUES (?, ?) "
                       "ON CONFLICT(name) DO UPDATE SET enabled = excluded.enabled", (name, int(enabled)))

    def set_mcp_enabled(self, enabled):
        if type(enabled) is not bool:
            raise ValueError("enabled 须为布尔值")
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            token = db.execute("SELECT token FROM mcp_access WHERE id = 1").fetchone()[0]
            token = (token or secrets.token_urlsafe(32)) if enabled else None
            db.execute("UPDATE mcp_access SET token = ? WHERE id = 1", (token,))
        return token

    @staticmethod
    def _migrate_timeline(db):
        columns = {column["name"] for column in db.execute("PRAGMA table_info(timeline)")}
        old_schema = columns and "sequence" not in columns
        if old_schema:
            db.execute("ALTER TABLE timeline RENAME TO legacy_timeline")
        db.execute(_TIMELINE_SCHEMA)
        if old_schema:
            id_column = "id" if "id" in columns else "image_id"
            db.execute(f"""
                INSERT INTO timeline (id, image_id, created_at, note, deleting)
                SELECT {id_column}, image_id, created_at, note, deleting FROM legacy_timeline
                ORDER BY created_at, {id_column}
            """)
            db.execute("DROP TABLE legacy_timeline")
        elif columns and "note_revision" not in columns:
            db.execute("ALTER TABLE timeline ADD COLUMN note_revision INTEGER NOT NULL DEFAULT 0")
            db.execute("ALTER TABLE timeline ADD COLUMN read_revision INTEGER NOT NULL DEFAULT 0")
        db.execute("""
            CREATE INDEX IF NOT EXISTS timeline_created_at ON timeline (created_at DESC, id DESC) WHERE deleting = 0
        """)

    def _migrate_legacy(self, db):
        # Keep legacy rows readable during source rollback and only initialize new metadata.
        old_images = db.execute("""
            SELECT images.id, images.mime, '0' AS version FROM images
            LEFT JOIN timeline ON timeline.id = images.id WHERE timeline.id IS NULL
        """).fetchall()
        if not old_images:
            return
        legacy_notes = _legacy_notes(db)
        dated_images = []
        for image in old_images:
            try:
                created_at = self._managed_file(image).stat().st_mtime
            except (OSError, DraftImageMissing):
                created_at = 0.0
            dated_images.append((created_at, image["id"]))
        for created_at, image_id in sorted(dated_images):
            note = "\n".join(row["text"] for row in legacy_notes.get(image_id, []))
            db.execute("INSERT INTO timeline (id, image_id, created_at, note) VALUES (?, ?, ?, ?)",
                       (image_id, image_id, created_at, note))

    @staticmethod
    def _effective_mime(image):
        if image["version"] == ORIGINAL_VERSION:
            return image["mime"]
        return (image["version_mime"] if "version_mime" in image.keys() else None) or "image/png"

    def _image_file(self, image):
        image_id = image["id"]
        version = image["version"]
        extension = IMAGE_TYPES.get(self._effective_mime(image))
        if not isinstance(image_id, str) or not IMAGE_ID.fullmatch(image_id) or not extension:
            raise DraftImageMissing("受管图片路径无法验证")
        if version != ORIGINAL_VERSION:
            if not isinstance(version, str) or not IMAGE_ID.fullmatch(version):
                raise DraftImageMissing("受管图片版本无法验证")
            return self.images / f"{image_id}-{version}{extension}"
        return self.images / (image_id + extension)

    def list_tags(self, *, keyword="", tag_id=None):
        key = _tag_text(keyword, allow_empty=True).translate(_TAG_CASE)
        if tag_id is not None:
            tag_id = _node_id(tag_id)
        with closing(self._connect()) as db:
            return [dict(row) for row in db.execute("""
                SELECT id, name, color FROM tags WHERE (? IS NULL OR id = ?) AND (? = '' OR instr(name_key, ?) > 0)
                ORDER BY created_at DESC, rowid DESC
            """, (tag_id, tag_id, key, key))]

    @staticmethod
    def _insert_tag(db, name, color=None):
        if color is None:
            used = {row[0] for row in db.execute("SELECT color FROM tags WHERE color IS NOT NULL")}
            color = _unused_tag_color(used)
        tag_id = uuid.uuid4().hex
        db.execute("INSERT INTO tags (id, name, name_key, created_at, color) VALUES (?, ?, ?, ?, ?)",
                   (tag_id, name, name.translate(_TAG_CASE), time.time(), color))
        return {"id": tag_id, "name": name, "color": color}

    def save_tag(self, name=None, tag_id=None, *, color=None):
        if tag_id is None or name is not None:
            name = _tag_text(name)
        elif color is None:
            raise ValueError("请提供标签名称或颜色")
        if color is not None:
            color = _tag_color(color)
        try:
            with closing(self._connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                if tag_id is None:
                    return self._insert_tag(db, name, color)
                tag_id = _node_id(tag_id)
                key = name.translate(_TAG_CASE) if name is not None else None
                updated = db.execute("""
                    UPDATE tags SET name = coalesce(?, name), name_key = coalesce(?, name_key),
                                    color = coalesce(?, color) WHERE id = ?
                """, (name, key, color, tag_id))
                if not updated.rowcount:
                    raise DraftImageMissing("找不到这个标签")
                return dict(db.execute("SELECT id, name, color FROM tags WHERE id = ?", (tag_id,)).fetchone())
        except sqlite3.IntegrityError as exc:
            raise ValueError("已有同名标签") from exc

    def create_capture_tag(self, name):
        name = _tag_text(name)
        key = _capture_tag_key(name)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("SELECT id, name, color FROM tags ORDER BY created_at DESC, rowid DESC")
            for tag in rows:
                if _capture_tag_key(tag["name"]) == key:
                    return dict(tag)
            return self._insert_tag(db, name)

    def delete_tag(self, tag_id):
        with closing(self._connect()) as db, db:
            if not db.execute("DELETE FROM tags WHERE id = ?", (_node_id(tag_id),)).rowcount:
                raise DraftImageMissing("找不到这个标签")

    @staticmethod
    def _set_tags(db, node_id, tag_ids):
        if not isinstance(tag_ids, list):
            raise ValueError("请提供标签编号列表")
        tag_ids = list(dict.fromkeys(_node_id(tag_id) for tag_id in tag_ids))
        db.execute("DELETE FROM timeline_tags WHERE node_id = ?", (node_id,))
        try:
            db.executemany("INSERT INTO timeline_tags VALUES (?, ?)", [(node_id, tag_id) for tag_id in tag_ids])
        except sqlite3.IntegrityError as exc:
            raise ValueError("所选标签已删除，请重新选择") from exc

    @staticmethod
    def _tags_for(db, node_ids):
        if not node_ids:
            return {}
        placeholders = ",".join("?" for _ in node_ids)
        rows = db.execute(f"""
            SELECT link.node_id, tags.id, tags.name, tags.color FROM timeline_tags AS link
            JOIN tags ON tags.id = link.tag_id WHERE link.node_id IN ({placeholders})
            ORDER BY tags.created_at DESC, tags.rowid DESC
        """, node_ids)
        result = {}
        for row in rows:
            result.setdefault(row["node_id"], []).append({
                "id": row["id"], "name": row["name"], "color": row["color"],
            })
        return result

    def set_node_tags(self, node_id, tag_ids, *, new_tag_name=None):
        node_id = _node_id(node_id)
        if not isinstance(tag_ids, list):
            raise ValueError("请提供标签编号列表")
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            node = self._get_node(db, node_id)
            if node is None:
                raise DraftImageMissing("找不到这条记录")
            self._apply_node_fields(db, node_id, tag_ids=tag_ids, new_tag_name=new_tag_name)
            tags = self._tags_for(db, [node_id]).get(node_id, [])
        return self._metadata(node, tags)

    def _metadata(self, image, tags=None):
        if tags is None:
            with closing(self._connect()) as db:
                tags = self._tags_for(db, [image["id"]]).get(image["id"], [])
        note_state = {
            "tags": tags,
            "note_revision": image["note_revision"],
            "unread": image["read_revision"] < 0 or (
                bool(image["note"].strip(_NOTE_WHITESPACE)) and image["note_revision"] > image["read_revision"]
            ),
        }
        if image["mime"] is None:
            return {
                "id": image["id"], "sequence": image["sequence"], "name": image["name"], "url": None, "path": None, "windows_path": None,
                "created_at": image["created_at"], "note": image["note"], **note_state,
            }
        file = self._image_file(image)
        path, windows_path = str(file), None
        if os.name == "nt":
            windows_path = path
            with self._mapping_lock:
                if self._wsl_root is None and time.monotonic() >= self._wsl_retry_at:
                    mapped = _wsl_call("wslpath", "-u", str(self.images))
                    if mapped and mapped.startswith("/") and _wsl_call("test", "-r", mapped) is not None:
                        self._wsl_root = mapped.rstrip("/")
                    self._wsl_retry_at = time.monotonic() + 30
                if self._wsl_root is not None:
                    path = self._wsl_root + "/" + file.name
        url = f'/api/draft/images/{image["id"]}'
        if image["version"] != ORIGINAL_VERSION:
            url += f'?v={image["version"]}'
        return {
            "id": image["id"], "sequence": image["sequence"], "name": image["name"], "url": url,
            "path": path, "windows_path": windows_path, "created_at": image["created_at"], "note": image["note"],
            **note_state,
        }

    def _begin_timeline_create(self, db, idempotency):
        if idempotency is None:
            return None
        db.execute("BEGIN IMMEDIATE")
        return self._previous_creation(db, idempotency)

    @staticmethod
    def _previous_creation(db, idempotency):
        key, fingerprint = idempotency
        previous = db.execute("SELECT fingerprint, sequence FROM mcp_timeline_creations WHERE key = ?", (key,)).fetchone()
        if previous is None:
            return None
        if previous["fingerprint"] != fingerprint:
            raise ValueError("idempotency_key 已用于不同的新建请求")
        node = db.execute(f"SELECT {_NODE_COLUMNS} {_NODE_JOIN} WHERE timeline.sequence = ? AND deleting = 0",
                          (previous["sequence"],)).fetchone()
        if node is None:
            raise DraftImageMissing(f"此幂等键对应的记录 #{previous['sequence']} 已删除或正在删除")
        return node

    @staticmethod
    def _record_timeline_create(db, idempotency, sequence):
        if idempotency is not None:
            db.execute("INSERT INTO mcp_timeline_creations VALUES (?, ?, ?)", (*idempotency, sequence))

    @staticmethod
    def _check_revision(node, expected_revision):
        if node is None:
            raise DraftImageMissing("找不到这条记录")
        if expected_revision is not None and node["note_revision"] != expected_revision:
            raise DraftNoteConflict(f"备注已更新，当前版本为 {node['note_revision']}，请重新读取")

    def _apply_node_fields(self, db, node_id, *, note=None, tag_ids=None, unread=None, new_tag_name=None):
        if note is not None:
            db.execute("""
                UPDATE timeline SET
                    read_revision = CASE WHEN :blank AND note <> :note THEN note_revision + 1 ELSE read_revision END,
                    note_revision = note_revision + (note <> :note), note = :note
                WHERE id = :id
            """, {"id": node_id, "note": note, "blank": not note.strip(_NOTE_WHITESPACE)})
        if new_tag_name is not None:
            name = _tag_text(new_tag_name)
            if tag_ids is not None and not isinstance(tag_ids, list):
                raise ValueError("请提供标签编号列表")
            existing = db.execute("SELECT id FROM tags WHERE name_key = ?", (name.translate(_TAG_CASE),)).fetchone()
            tag = existing if existing is not None else self._insert_tag(db, name)
            tag_ids = [*(tag_ids or []), tag["id"]]
        if tag_ids is not None:
            self._set_tags(db, node_id, tag_ids)
        if unread is not None:
            # A negative read revision also lets an image-only record be explicitly unread.
            db.execute("UPDATE timeline SET read_revision = CASE WHEN ? THEN -1 ELSE note_revision END WHERE id = ?",
                       (unread, node_id))

    def create_note(self, note, *, created_at=None, idempotency=None, tag_ids=None, unread=None, new_tag_name=None):
        note = _note(note)
        if not note.strip():
            raise ValueError("请先输入备注或添加图片")
        node_id = uuid.uuid4().hex
        created_at = time.time() if created_at is None else created_at
        with closing(self._connect()) as db, db:
            node = self._begin_timeline_create(db, idempotency)
            if node is None:
                db.execute("INSERT INTO timeline (id, created_at, note, note_revision) VALUES (?, ?, ?, 1)",
                           (node_id, created_at, note))
                self._apply_node_fields(db, node_id, tag_ids=tag_ids, unread=unread, new_tag_name=new_tag_name)
                node = self._get_node(db, node_id)
                self._record_timeline_create(db, idempotency, node["sequence"])
        return self._metadata(node)

    def _add_image(self, data, name, expected_mime=None, screenshot=False, reuse_upload=False, note=None, node_id=None,
                   created_at=None, editor=None, tag_id=None, idempotency=None, tag_ids=None, unread=None,
                   new_tag_name=None):
        mime = _image_mime(data)
        if expected_mime and mime != expected_mime:
            raise ValueError("图片内容与声明格式不一致")
        name = re.split(r"[/\\]", name)[-1]
        name = "".join(char for char in name if ord(char) >= 32).strip()[:255]
        if node_id is not None:
            return self._attach_image(_node_id(node_id), data, name or "图片" + IMAGE_TYPES[mime], mime, note)
        if reuse_upload and tag_ids is None and new_tag_name is None:
            existing = self._matching_upload(name, mime, data)
            if existing is not None:
                return self._metadata(existing)
        version = uuid.uuid4().hex if editor else ORIGINAL_VERSION
        image = {
            "id": uuid.uuid4().hex, "name": name or "图片" + IMAGE_TYPES[mime],
            "mime": mime, "created_at": time.time() if created_at is None else created_at, "note": note or "", "version": version,
        }
        files = [(self._image_file(image), data)]
        if editor:
            base_png, marks = editor
            if _image_mime(base_png) != "image/png" or base_png[16:24] != data[16:24]:
                raise ValueError("底图须为与渲染图尺寸相同的 PNG")
            files.append((self._image_file({**image, "version": ORIGINAL_VERSION}), base_png))

        installed = []
        try:
            with closing(self._connect()) as db, db:
                node = self._begin_timeline_create(db, idempotency)
                if node is None:
                    for file, content in files:
                        _install_image(file, content)
                        installed.append(file)
                    db.execute("INSERT INTO images VALUES (?, ?, ?, ?)", (image["id"], image["name"], mime, screenshot))
                    db.execute("INSERT INTO timeline (id, image_id, created_at, note, note_revision) VALUES (?, ?, ?, ?, ?)",
                               (image["id"], image["id"], image["created_at"], image["note"], bool(image["note"].strip())))
                    self._apply_node_fields(db, image["id"], tag_ids=[tag_id] if tag_id is not None else tag_ids,
                                            unread=unread, new_tag_name=new_tag_name)
                    if editor:
                        db.execute("INSERT INTO image_versions (node_id, version, active) VALUES (?, ?, 0), (?, ?, 1)",
                                   (image["id"], ORIGINAL_VERSION, image["id"], version))
                        db.execute("INSERT INTO image_editor VALUES (?, ?, ?)", (image["id"], ORIGINAL_VERSION, marks))
                    node = self._get_node(db, image["id"])
                    self._record_timeline_create(db, idempotency, node["sequence"])
        except Exception:
            for file, _ in files:
                file.with_suffix(".part").unlink(missing_ok=True)
            for file in installed:
                file.unlink(missing_ok=True)
            raise
        return self._metadata(node)

    def _attach_image(self, node_id, data, name, mime, note):
        image = {"id": node_id, "mime": mime, "version": ORIGINAL_VERSION}
        with self._media_lock, closing(self._connect()) as db:
            self._retry_version_cleanup(db, node_id)
            with db:
                db.execute("BEGIN IMMEDIATE")
                node = self._get_node(db, node_id)
                if node is None:
                    raise DraftImageMissing("找不到这条记录")
                if node["mime"] is not None:
                    raise DraftImageConflict("这条记录已有图片")
                if db.execute("SELECT 1 FROM images WHERE id = ?", (node_id,)).fetchone():
                    raise DraftImageConflict("上次添加的图片文件仍在使用，请稍后重试")
                file = self._unallocated_file(image)
                # The image stays invisible until the managed file and its timeline link are ready.
                db.execute("INSERT INTO images VALUES (?, ?, ?, 0)", (node_id, name, mime))
                db.execute("INSERT INTO image_versions (node_id, version, active) VALUES (?, ?, 0)", (node_id, ORIGINAL_VERSION))
            try:
                _install_image(file, data)
                with db:
                    updated = db.execute("""
                        UPDATE timeline SET image_id = id
                        WHERE id = ? AND deleting = 0 AND image_id IS NULL
                    """, (node_id,))
                    if not updated.rowcount:
                        raise DraftImageConflict("记录已更新，请刷新后重试")
                    self._apply_node_fields(db, node_id, note=note)
                    db.execute("DELETE FROM image_versions WHERE node_id = ? AND version = ? AND active = 0",
                               (node_id, ORIGINAL_VERSION))
                    node = self._get_node(db, node_id)
            except Exception:
                self._retry_version_cleanup(db, node_id)
                raise
        return self._metadata(node)

    def add_screenshot(self, png_bytes, *, note="", base_png=None, marks=None, tag_id=None):
        editor = None
        if base_png is not None or marks is not None:
            if base_png is None or marks is None:
                raise ValueError("可编辑截图须同时包含底图和涂鸦")
            encoded_marks = _editor_marks(marks)
            if not encoded_marks:
                raise ValueError("可编辑截图缺少涂鸦对象")
            editor = (base_png, encoded_marks)
        name = datetime.now().strftime("截图 %Y-%m-%d %H-%M-%S.png")
        return self._add_image(png_bytes, name, expected_mime="image/png", screenshot=True,
                               note=_note(note), editor=editor, tag_id=tag_id)

    def import_bytes(self, data, name, content_type, *, node_id=None, note=None, created_at=None,
                     idempotency=None, tag_ids=None, unread=None, new_tag_name=None):
        return self._add_image(data, name, expected_mime=UPLOAD_TYPES[content_type], reuse_upload=note is None,
                               node_id=node_id, note=_note(note) if note is not None else None, created_at=created_at,
                               idempotency=idempotency, tag_ids=tag_ids, unread=unread, new_tag_name=new_tag_name)

    def stage_upload(self, data, filename, content_type):
        if _image_mime(data) != UPLOAD_TYPES[content_type]:
            raise ValueError("图片内容与声明格式不一致")
        with self._upload_lock:
            now = time.monotonic()
            expired = [key for key, (_, _, _, added) in self._uploads.items() if now - added >= 900]
            for key in expired:
                self._uploads.pop(key)[0].close()
            if len(self._uploads) >= 16:
                self._uploads.pop(next(iter(self._uploads)))[0].close()
            temporary = tempfile.TemporaryFile()
            try:
                temporary.write(data)
                upload_id = uuid.uuid4().hex
                self._uploads[upload_id] = (temporary, filename, content_type, now)
            except Exception:
                temporary.close()
                raise
        return upload_id

    def create_from_upload(self, upload_id, note, *, tag_ids=None, new_tag_name=None):
        upload_id = _node_id(upload_id)
        fingerprint = hashlib.sha256(json.dumps([note, tag_ids, new_tag_name]).encode("utf-8")).hexdigest()
        idempotency = (f"web-upload:{upload_id}", fingerprint)
        with self._upload_lock:
            with closing(self._connect()) as db:
                previous = self._previous_creation(db, idempotency)
            if previous is not None:
                return self._metadata(previous)
            if upload_id not in self._uploads:
                raise DraftImageMissing("临时图片已失效，请重试上传")
            temporary, filename, content_type, added = self._uploads[upload_id]
            if time.monotonic() - added >= 900:
                self._uploads.pop(upload_id)[0].close()
                raise DraftImageMissing("临时图片已失效，请重试上传")
            temporary.seek(0)
            node = self.import_bytes(temporary.read(), filename, content_type, note=note,
                                     idempotency=idempotency, tag_ids=tag_ids, new_tag_name=new_tag_name)
            self._uploads.pop(upload_id)[0].close()
            return node

    def node_id_for_sequence(self, sequence, *, include_deleting=False):
        with closing(self._connect()) as db:
            row = db.execute("SELECT id FROM timeline WHERE sequence = ? AND (deleting = 0 OR ?)",
                             (sequence, include_deleting)).fetchone()
        if row is None:
            raise DraftImageMissing("找不到这条记录")
        return row["id"]

    def import_path(self, value, *, node_id=None, note=None, tag_ids=None, new_tag_name=None):
        note = _note(note) if note is not None else None
        source = _source_path(value)
        if source.suffix.lower() not in IMAGE_SUFFIXES:
            raise ValueError("仅支持 PNG、JPEG、GIF 和 BMP 图片路径")
        try:
            resolved = source.resolve(strict=True)
            if os.name == "nt" and not (WINDOWS_DRIVE.match(str(resolved)) or WSL_SHARE.match(str(resolved))):
                raise ValueError("仅支持本机图片路径")
            if not resolved.is_file():
                raise ValueError("图片路径须指向文件")
            managed_name = MANAGED_STEM.fullmatch(resolved.stem)
            if (node_id is None and note is None and tag_ids is None and new_tag_name is None
                    and resolved.parent == self.images and managed_name):
                with self._media_lock:
                    image = self._lookup_node(managed_name[1])
                    if image is not None and image["mime"] is not None and self._image_file(image) == resolved:
                        return self._metadata(image)
            data = _read_local_image(resolved)
        except (OSError, RuntimeError) as exc:
            raise ValueError("找不到本机图片或无法读取") from exc
        return self._add_image(data, source.name, node_id=node_id, note=note,
                               tag_ids=tag_ids, new_tag_name=new_tag_name)

    def _unallocated_file(self, image):
        file = self._image_file(image)
        if os.path.lexists(file) or os.path.lexists(file.with_suffix(".part")):
            raise OSError("受管图片路径已被占用")
        return file

    def _managed_file(self, image, *, missing_ok=False):
        return self._verified_file(self._image_file(image), missing_ok=missing_ok)

    def _verified_file(self, file, *, missing_ok=False):
        try:
            if file.resolve() != file:
                raise DraftImageMissing("受管图片路径无法验证")
        except RuntimeError as exc:
            raise DraftImageMissing("受管图片路径无法验证") from exc
        try:
            info = file.lstat()
        except FileNotFoundError as exc:
            if missing_ok:
                return file
            raise DraftImageMissing("受管图片已丢失或无法读取") from exc
        is_reparse_point = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        if not stat.S_ISREG(info.st_mode) or is_reparse_point:
            raise DraftImageMissing("受管图片路径无法验证")
        return file

    @staticmethod
    def _get_node(db, node_id):
        return db.execute(f"SELECT {_NODE_COLUMNS} {_NODE_JOIN} WHERE timeline.id = ? AND deleting = 0",
                          (node_id,)).fetchone()

    def _lookup_node(self, node_id):
        with closing(self._connect()) as db:
            return self._get_node(db, node_id)

    def _matching_upload(self, name, mime, data):
        stem, _, suffix = name.rpartition(".")
        managed_name = MANAGED_STEM.fullmatch(stem)
        if not managed_name or "." + suffix != IMAGE_TYPES[mime]:
            return None
        with self._media_lock:
            image = self._lookup_node(managed_name[1])
            if image is not None and image["mime"] is not None and self._image_file(image).name == name:
                try:
                    if _read_local_image(self._managed_file(image)) == data:
                        return image
                except (OSError, DraftImageMissing):
                    pass
        return None

    def _read_image(self, image):
        try:
            data = _read_local_image(self._managed_file(image))
        except OSError as exc:
            raise DraftImageMissing("受管图片已丢失或无法读取") from exc
        if not 0 < len(data) <= MAX_IMAGE_BYTES:
            raise DraftImageMissing("受管图片大小无效")
        return data

    def _editor_image(self, db, image_id, version):
        image = self._get_node(db, _node_id(image_id))
        if image is None or image["mime"] is None:
            raise DraftImageMissing("找不到草稿图片")
        if version != image["version"]:
            raise DraftImageConflict("截图图片已更新，请重新打开图像编辑")
        state = db.execute("""
            SELECT e.base_version, e.marks, v.mime
            FROM image_editor AS e LEFT JOIN image_versions AS v ON v.node_id = e.node_id AND v.version = e.base_version
            WHERE e.node_id = ?
        """, (image_id,)).fetchone()
        return image, state

    def editor_state(self, image_id, version):
        with self._media_lock, closing(self._connect()) as db:
            image, state = self._editor_image(db, image_id, version)
        source = {**image, "version": state["base_version"], "version_mime": state["mime"]} if state else image
        return {"marks": json.loads(state["marks"]) if state else None, "mime": self._effective_mime(source)}

    def read_image(self, image_id, *, editor_version=None):
        with self._media_lock, closing(self._connect()) as db:
            if editor_version is not None:
                image, state = self._editor_image(db, image_id, editor_version)
                if state is not None:
                    image = {**image, "version": state["base_version"], "version_mime": state["mime"]}
            else:
                image = self._get_node(db, image_id) if IMAGE_ID.fullmatch(image_id) else None
                if image is None or image["mime"] is None:
                    raise DraftImageMissing("找不到草稿图片")
            return self._read_image(image), self._effective_mime(image)

    def timeline(self, before=None, limit=30, start=None, end=None, q=None, *,
                 has_note=None, unread=None, sequence=None, timestamp_start=None, timestamp_end=None,
                 tag=None, tag_id=None, count_only=False, notes_only=False):
        if not 1 <= limit <= MAX_TIMELINE_PAGE:
            raise ValueError(f"每页须为 1 至 {MAX_TIMELINE_PAGE} 条记录")
        filters, args = [], []
        if sequence is not None:
            filters.append("timeline.sequence = ?")
            args.append(sequence)
        if timestamp_start is not None:
            filters.append("timeline.created_at >= ? AND timeline.created_at <= ?")
            args.extend((timestamp_start, timestamp_end))
        if start is not None or end is not None:
            if (not isinstance(start, str) or not isinstance(end, str)
                    or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", start)
                    or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", end)):
                raise ValueError("日期范围须同时提供 YYYY-MM-DD 格式的开始和结束日期")
            first, last = date.fromisoformat(start), date.fromisoformat(end)
            if last < first:
                raise ValueError("结束日期不能早于开始日期")
            # Add seconds to the timestamp so 9999-12-31 remains a valid end date.
            filters.append("timeline.created_at >= ? AND timeline.created_at < ?")
            args.extend((midnight(first), midnight(last) + 86400))
        if q is not None:
            q = q.strip()
            if len(q) > MAX_KEYWORD_CHARS or "\0" in q:
                raise ValueError(f"搜索词不能超过 {MAX_KEYWORD_CHARS} 个字符")
            if q:
                filters.append(f"(instr(lower(timeline.note), lower(?)) > 0 OR {_ANNOTATION_KEYWORD_MATCH})")
                args.extend((q, q))
        if has_note is not None:
            filters.append("(trim(timeline.note, ?) <> '') = ?")
            args.extend((_NOTE_WHITESPACE, has_note))
        if unread is not None:
            filters.append("""(timeline.read_revision < 0 OR
                            (timeline.note_revision > timeline.read_revision AND trim(timeline.note, ?) <> '')) = ?""")
            args.extend((_NOTE_WHITESPACE, unread))
        if tag is not None:
            tag = _tag_text(tag, allow_empty=True).translate(_TAG_CASE)
            if tag:
                filters.append("""EXISTS (SELECT 1 FROM timeline_tags AS link JOIN tags ON tags.id = link.tag_id
                                  WHERE link.node_id = timeline.id AND instr(tags.name_key, ?) > 0)""")
                args.append(tag)
        if tag_id is not None:
            filters.append("""EXISTS (SELECT 1 FROM timeline_tags AS link
                              WHERE link.node_id = timeline.id AND link.tag_id = ?)""")
            args.append(_node_id(tag_id))
        if count_only and (before is not None or notes_only):
            raise ValueError("仅计数时不使用分页游标或备注模式")
        if before is not None:
            timestamp, _, node_id = before.partition("~")
            try:
                created_at = float(timestamp)
                _node_id(node_id)
                if len(before) > 80 or not math.isfinite(created_at):
                    raise ValueError
            except ValueError as exc:
                raise ValueError("截图时间轴分页游标无效") from exc
            filters.append("(timeline.created_at, timeline.id) < (?, ?)")
            args.extend((created_at, node_id))
        conditions = "".join(f" AND {condition}" for condition in filters)
        where = f"WHERE deleting = 0 {conditions}"
        columns, source = ("id, sequence, created_at, note", "FROM timeline") if notes_only else (_NODE_COLUMNS, _NODE_JOIN)
        with closing(self._connect()) as db:
            if count_only:
                return {"count": db.execute(f"SELECT count(*) FROM timeline {where}", args).fetchone()[0]}
            # The web timeline uses this flag to keep an edited note in the search results
            # when its image still matches. Never send the stored marks with the list.
            if q and not notes_only:
                columns += f", {_ANNOTATION_KEYWORD_MATCH} AS annotation_match"
                args.insert(0, q)
            db.execute("BEGIN")
            rows = db.execute(f"""
                SELECT {columns} {source} {where}
                ORDER BY created_at DESC, timeline.id DESC LIMIT ?
            """, (*args, limit + 1)).fetchall()
            page = rows[:limit]
            cursor = f'{page[-1]["created_at"]}~{page[-1]["id"]}' if len(rows) > limit else None
            if notes_only:
                return {"items": [{"sequence": row["sequence"], "created_at": row["created_at"], "note": row["note"]}
                                  for row in page], "next_before": cursor}
            has_legacy_text = db.execute(f"SELECT 1 FROM blocks WHERE {_LEGACY_TEXT_FILTER} LIMIT 1").fetchone()
            tags = self._tags_for(db, [row["id"] for row in page])
        items = [self._metadata(row, tags.get(row["id"], [])) for row in page]
        if q:
            for item, row in zip(items, page):
                if row["annotation_match"]:
                    item["annotation_match"] = True
        result = {"items": items, "next_before": cursor}
        if has_legacy_text:
            result["legacy_text_url"] = "/api/draft/timeline/legacy-text"
        return result

    def legacy_text(self):
        with closing(self._connect()) as db:
            fragments = db.execute(f"SELECT text FROM blocks WHERE {_LEGACY_TEXT_FILTER} ORDER BY position")
            text = "".join(row["text"] for row in fragments)
        if not text:
            raise DraftImageMissing("暂无可下载的旧草稿文字")
        return text

    def update_note(self, node_id, note, *, expected_revision=None):
        return self.update_node(node_id, note=_note(note), expected_revision=expected_revision)

    def update_node(self, node_id, *, note=None, tag_ids=None, unread=None,
                    expected_revision=None, image=...):
        node_id = _node_id(node_id)
        if note is not None:
            note = _note(note)

        def apply_fields(db, current):
            self._check_revision(current, expected_revision)
            self._apply_node_fields(db, node_id, note=note, tag_ids=tag_ids, unread=unread)

        if image is not ...:
            if image is None:
                return self._detach_node_image(node_id, apply_fields)
            data, mime = image
            if _image_mime(data) != mime:
                raise ValueError("图片内容与声明格式不一致")
            return self._write_image_version(node_id, data, mime, name="图片" + IMAGE_TYPES[mime],
                                             apply_fields=apply_fields)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            apply_fields(db, self._get_node(db, node_id))
            updated = self._get_node(db, node_id)
        return self._metadata(updated)

    def _detach_node_image(self, node_id, apply_fields):
        with self._media_lock, closing(self._connect()) as db:
            with db:
                db.execute("BEGIN IMMEDIATE")
                current = self._get_node(db, node_id)
                apply_fields(db, current)
                if current["mime"] is not None:
                    self._retire_active_image(db, current)
                    db.execute("DELETE FROM image_editor WHERE node_id = ?", (node_id,))
                    db.execute("UPDATE timeline SET image_id = NULL WHERE id = ?", (node_id,))
                    self._remove_legacy_image_reference(db, node_id)
                updated = self._get_node(db, node_id)
            self._retry_version_cleanup(db, node_id)
        return self._metadata(updated)

    @staticmethod
    def _retire_active_image(db, image):
        if image["version"] == ORIGINAL_VERSION:
            db.execute("INSERT INTO image_versions (node_id, version, active) VALUES (?, ?, 0)",
                       (image["id"], ORIGINAL_VERSION))
        else:
            db.execute("UPDATE image_versions SET active = 0 WHERE node_id = ? AND active = 1", (image["id"],))

    @staticmethod
    def _remove_legacy_image_reference(db, node_id):
        notes = _legacy_notes(db).get(node_id, [])
        db.executemany("DELETE FROM blocks WHERE position = ?", ((row["position"],) for row in notes))
        db.execute("DELETE FROM blocks WHERE image_id = ?", (node_id,))

    def replace_image(self, image_id, data, expected_version=None, *, marks=None):
        image_id = _node_id(image_id)
        if expected_version is not None and expected_version != ORIGINAL_VERSION and not IMAGE_ID.fullmatch(expected_version):
            raise ValueError("截图图片版本无效")
        if _image_mime(data) != "image/png":
            raise ValueError("编辑后的图片须为 PNG")
        if marks is not None:
            if expected_version is None:
                raise ValueError("保存涂鸦须指定截图版本")
            marks = _editor_marks(marks)
        return self._write_image_version(image_id, data, "image/png", expected_version=expected_version, marks=marks)

    def _write_image_version(self, image_id, data, mime, *, expected_version=None, marks=None,
                             name=None, apply_fields=None):
        version = uuid.uuid4().hex
        with self._media_lock, closing(self._connect()) as db:
            if name is not None:
                self._retry_version_cleanup(db, image_id)
            # Record staged ownership before touching the file so startup can recover an interrupted write.
            with db:
                db.execute("BEGIN IMMEDIATE")
                image = self._get_node(db, image_id)
                if image is None or (image["mime"] is None and name is None):
                    raise DraftImageMissing("找不到这条记录或它的图片")
                if expected_version is not None and image["version"] != expected_version:
                    raise DraftImageConflict("截图图片已更新，请重新打开图像编辑")
                if image["mime"] is None:
                    if db.execute("SELECT 1 FROM images WHERE id = ?", (image_id,)).fetchone():
                        raise DraftImageConflict("上次移除的图片仍在使用，请稍后重试")
                    db.execute("INSERT INTO images VALUES (?, ?, ?, 0)", (image_id, name, mime))
                elif name is None:
                    self._managed_file(image)
                file = self._unallocated_file({**image, "version": version, "version_mime": mime})
                db.execute("INSERT INTO image_versions (node_id, version, active, mime) VALUES (?, ?, 0, ?)",
                           (image_id, version, mime))
            try:
                _install_image(file, data)
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    current = self._get_node(db, image_id)
                    if current is None:
                        raise DraftImageMissing("找不到这条记录")
                    if (current["mime"] is None) != (image["mime"] is None) or current["version"] != image["version"]:
                        raise DraftImageConflict("截图图片已更新，请重新读取")
                    if apply_fields is not None:
                        apply_fields(db, current)
                    if image["mime"] is not None:
                        self._retire_active_image(db, image)
                    db.execute("UPDATE image_versions SET active = 1 WHERE node_id = ? AND version = ?", (image_id, version))
                    if name is not None:
                        db.execute("UPDATE images SET name = ? WHERE id = ?", (name, image_id))
                        db.execute("UPDATE timeline SET image_id = id WHERE id = ?", (image_id,))
                    if marks:
                        db.execute("""
                            INSERT INTO image_editor (node_id, base_version, marks) VALUES (?, ?, ?)
                            ON CONFLICT (node_id) DO UPDATE SET marks = excluded.marks
                        """, (image_id, image["version"], marks))
                    else:
                        db.execute("DELETE FROM image_editor WHERE node_id = ?", (image_id,))
                    updated = self._get_node(db, image_id)
            finally:
                self._retry_version_cleanup(db, image_id)
        return self._metadata(updated)

    def _remove_inactive_versions(self, db, image_id, *, best_effort=False):
        inactive = db.execute("""
            SELECT images.id, images.mime, image_versions.version, image_versions.mime AS version_mime, timeline.image_id
            FROM image_versions JOIN images ON images.id = image_versions.node_id
            JOIN timeline ON timeline.id = images.id
            WHERE node_id = ? AND active = 0
              AND NOT EXISTS (
                  SELECT 1 FROM image_editor
                  WHERE image_editor.node_id = image_versions.node_id AND base_version = image_versions.version
              )
        """, (image_id,)).fetchall()
        for image in inactive:
            try:
                file = self._image_file(image)
                if image["version"] != ORIGINAL_VERSION or image["image_id"] is None:
                    self._verified_file(file.with_suffix(".part"), missing_ok=True).unlink(missing_ok=True)
                self._verified_file(file, missing_ok=True).unlink(missing_ok=True)
            except (OSError, DraftImageMissing):
                if not best_effort:
                    raise
                logging.exception("清理已替换的受管图片失败，将在下次启动或图片变更时重试")
            else:
                db.execute("DELETE FROM image_versions WHERE node_id = ? AND version = ?",
                           (image_id, image["version"]))
        if inactive and inactive[0]["image_id"] is None:
            db.execute("""
                DELETE FROM images WHERE id = ? AND NOT EXISTS (
                    SELECT 1 FROM image_versions WHERE node_id = images.id
                )
            """, (image_id,))

    def _retry_version_cleanup(self, db, image_id):
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                self._remove_inactive_versions(db, image_id, best_effort=True)
        except sqlite3.Error:
            logging.exception("无法提交受管图片清理，下次启动或图片变更时重试")

    def delete(self, node_id, *, expected_revision=None):
        node_id = _node_id(node_id)
        with self._media_lock, closing(self._connect()) as db:
            # A durable intent lets a retry finish if the process exits after unlink but before commit.
            with db:
                db.execute("BEGIN IMMEDIATE")
                if expected_revision is not None:
                    current = db.execute("SELECT note_revision FROM timeline WHERE id = ?", (node_id,)).fetchone()
                    self._check_revision(current, expected_revision)
                pending = db.execute("UPDATE timeline SET deleting = 1 WHERE id = ?", (node_id,)).rowcount
            if pending:
                self._finish_delete(db, node_id)

    def _finish_delete(self, db, node_id):
        failure = None
        with db:
            db.execute("BEGIN IMMEDIATE")
            node = db.execute(f"SELECT {_NODE_COLUMNS}, deleting {_NODE_JOIN} WHERE timeline.id = ?",
                              (node_id,)).fetchone()
            if node is None:
                return
            if not node["deleting"]:
                raise DraftDeleteError("无法删除受管图片，请重试")
            active_removed = False
            try:
                self._remove_inactive_versions(db, node_id)
                if node["mime"] is not None:
                    self._managed_file(node, missing_ok=True).unlink(missing_ok=True)
                    active_removed = True
                    if db.execute("DELETE FROM image_editor WHERE node_id = ?", (node_id,)).rowcount:
                        self._remove_inactive_versions(db, node_id)
            except (OSError, DraftImageMissing) as exc:
                if not active_removed:
                    db.execute("UPDATE timeline SET deleting = 0 WHERE id = ?", (node_id,))
                failure = exc
            else:
                db.execute("DELETE FROM timeline WHERE id = ?", (node_id,))
                if node["mime"] is not None:
                    self._remove_legacy_image_reference(db, node_id)
                    db.execute("DELETE FROM images WHERE id = ?", (node_id,))
        if failure is not None:
            raise DraftDeleteError("无法删除受管图片，请确认文件可访问后重试") from failure

    def _selection(self, ids):
        if not isinstance(ids, list) or not 1 <= len(ids) <= MAX_SELECTION_NODES:
            raise ValueError(f"请选择 1 至 {MAX_SELECTION_NODES} 条记录")
        ids = [_node_id(node_id) for node_id in ids]
        placeholders = ", ".join("?" for _ in ids)
        with closing(self._connect()) as db:
            rows = db.execute(f"""
                SELECT {_NODE_COLUMNS} {_NODE_JOIN} WHERE deleting = 0 AND timeline.id IN ({placeholders})
            """, ids)
            nodes = {node["id"]: node for node in rows}
        if any(node_id not in nodes for node_id in ids):
            raise DraftImageMissing("所选记录中有记录已不存在")
        return [nodes[node_id] for node_id in ids]

    @contextmanager
    def resolve_copy(self, ids):
        # The native host reads these files asynchronously before reporting copy completion.
        with self._media_lock:
            blocks = []
            nodes = self._selection(ids)
            for node in nodes:
                note = node["note"]
                if node["mime"] is not None:
                    self._managed_file(node)
                    blocks.append({"image": self._metadata(node)})
                if note.strip():
                    if (blocks and "text" in blocks[-1] and not blocks[-1]["text"].endswith(("\n", "\r"))
                            and not note.startswith(("\n", "\r"))):
                        note = "\n" + note
                    blocks.append({"text": note})
            if not blocks:
                raise ValueError("所选记录没有可复制的内容")
            revisions = {node["id"]: node["note_revision"] for node in nodes}
            yield blocks, revisions
            # A newer edit or an explicit read-state change can arrive during the clipboard write.
            with closing(self._connect()) as db, db:
                db.executemany("""
                    UPDATE timeline SET read_revision = note_revision
                    WHERE id = ? AND deleting = 0 AND note_revision = ? AND read_revision = ?
                      AND read_revision < note_revision
                """, ((node["id"], node["note_revision"], node["read_revision"]) for node in nodes))

    def export_html(self, ids):
        remaining = MAX_EXPORT_IMAGE_BYTES
        document = io.BytesIO()
        document.write("""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8">
<title>Focus Time 时间轴</title>
<style>
body { width: min(900px, 92vw); margin: 2rem auto; font: 1rem/1.6 system-ui, sans-serif; }
article { margin: 0 0 2rem; }
img { display: block; max-width: 100%; height: auto; }
p { white-space: pre-wrap; overflow-wrap: anywhere; }
</style>
<body>
""".encode())
        with self._media_lock:
            nodes = [node for node in self._selection(ids) if node["mime"] is not None or node["note"].strip()]
            if not nodes:
                raise ValueError("所选记录没有可导出的内容")
            for node in nodes:
                document.write(b"<article>")
                if node["mime"] is not None:
                    data = self._read_image(node)
                    remaining -= len(data)
                    if remaining < 0:
                        raise ValueError("导出的图片数据超过 32 MiB，请分批导出")
                    name = escape(node["name"], quote=True)
                    mime = self._effective_mime(node)
                    document.write(f'<img alt="{name}" src="data:{mime};base64,'.encode())
                    document.write(base64.b64encode(data))
                    document.write(b'">')
                if node["note"].strip():
                    document.write(f'<p>{escape(node["note"])}</p>'.encode())
                document.write(b"</article>\n")
        document.write(b'</body></html>\n')
        return document.getvalue()
