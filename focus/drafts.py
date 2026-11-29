import base64
import io
import logging
import math
import os
import re
import sqlite3
import stat
import struct
import subprocess
import threading
import time
import uuid
import zlib
from contextlib import closing
from datetime import datetime
from html import escape
from pathlib import Path, PureWindowsPath
from urllib.parse import unquote, urlsplit


MAX_IMAGE_BYTES = 24 * 1024 * 1024
MAX_SELECTION_IMAGES = 256
MAX_EXPORT_IMAGE_BYTES = 32 * 1024 * 1024
MAX_NOTE_CHARS = 2000
MAX_TIMELINE_PAGE = 100
MAX_IMAGE_PIXELS = 64_000_000
IMAGE_TYPES = {
    "image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/bmp": ".bmp",
}
UPLOAD_TYPES = {mime: mime for mime in IMAGE_TYPES} | {"image/x-ms-bmp": "image/bmp"}
IMAGE_SUFFIXES = {*IMAGE_TYPES.values(), ".jpeg"}
IMAGE_ID = re.compile(r"[0-9a-f]{32}")
WINDOWS_DRIVE = re.compile(r"[a-zA-Z]:[/\\]")
WSL_SHARE = re.compile(r"\\\\(?:wsl\.localhost|wsl\$)\\[^\\]+\\", re.IGNORECASE)


class DraftDeleteError(Exception):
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


def _image_id(value):
    if not isinstance(value, str) or not IMAGE_ID.fullmatch(value):
        raise ValueError("截图编号无效")
    return value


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


_NODE_COLUMNS = "images.id, images.name, images.mime, timeline.created_at, timeline.note"
_NODE_JOIN = "FROM timeline JOIN images ON images.id = timeline.image_id"
_LEGACY_TEXT_FILTER = "text <> '' AND NOT EXISTS (SELECT 1 FROM blocks WHERE image_id IS NOT NULL)"


class Drafts:
    def __init__(self, focus_db):
        focus_db = focus_db.resolve()
        root = focus_db.with_name(focus_db.name + ".draft")
        self.images = root / "images"
        self.images.mkdir(parents=True, exist_ok=True)
        if self.images.resolve() != self.images:
            raise OSError("受管图片目录无法验证")
        self.database = root / "draft.sqlite3"
        self._mapping_lock = threading.Lock()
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
                CREATE TABLE IF NOT EXISTS timeline (
                    image_id TEXT PRIMARY KEY REFERENCES images(id) ON DELETE CASCADE,
                    created_at REAL NOT NULL,
                    note TEXT NOT NULL,
                    deleting INTEGER NOT NULL DEFAULT 0 CHECK (deleting IN (0, 1))
                );
                CREATE INDEX IF NOT EXISTS timeline_created_at ON timeline (created_at DESC, image_id DESC)
                    WHERE deleting = 0;
            """)
            with db:
                db.execute("BEGIN IMMEDIATE")
                self._migrate_legacy(db)
            pending = db.execute("SELECT image_id FROM timeline WHERE deleting = 1").fetchall()
            for row in pending:
                try:
                    self._finish_delete(db, row["image_id"])
                except DraftDeleteError:
                    logging.exception("恢复截图删除失败，截图在时间轴中保留")

    def _connect(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def _migrate_legacy(self, db):
        # Keep legacy rows readable during source rollback and only initialize new metadata.
        old_images = db.execute("""
            SELECT images.id, images.mime FROM images LEFT JOIN timeline ON image_id = images.id
            WHERE image_id IS NULL
        """).fetchall()
        if not old_images:
            return
        legacy_notes = _legacy_notes(db)
        for image in old_images:
            try:
                created_at = self._managed_file(image).stat().st_mtime
            except (OSError, DraftImageMissing):
                created_at = 0.0
            note = "\n".join(row["text"] for row in legacy_notes.get(image["id"], []))
            db.execute("INSERT INTO timeline (image_id, created_at, note) VALUES (?, ?, ?)",
                       (image["id"], created_at, note))

    def _image_file(self, image):
        image_id = image["id"]
        extension = IMAGE_TYPES.get(image["mime"])
        if not isinstance(image_id, str) or not IMAGE_ID.fullmatch(image_id) or not extension:
            raise DraftImageMissing("受管图片路径无法验证")
        return self.images / (image_id + extension)

    def _metadata(self, image):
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
        return {
            "id": image["id"], "name": image["name"], "url": f'/api/draft/images/{image["id"]}',
            "path": path, "windows_path": windows_path, "created_at": image["created_at"], "note": image["note"],
        }

    def _add_image(self, data, name, expected_mime=None, screenshot=False, reuse_upload=False, note=""):
        mime = _image_mime(data)
        if expected_mime and mime != expected_mime:
            raise ValueError("图片内容与声明格式不一致")
        name = re.split(r"[/\\]", name)[-1]
        name = "".join(char for char in name if ord(char) >= 32).strip()[:255]
        if reuse_upload:
            existing = self._matching_upload(name, mime, data)
            if existing is not None:
                return self._metadata(existing)
        image = {
            "id": uuid.uuid4().hex, "name": name or "图片" + IMAGE_TYPES[mime],
            "mime": mime, "created_at": time.time(), "note": note,
        }
        file = self._image_file(image)
        temporary = file.with_suffix(".part")
        installed = False
        try:
            with temporary.open("xb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            temporary.replace(file)
            installed = True
            with closing(self._connect()) as db, db:
                db.execute("INSERT INTO images VALUES (?, ?, ?, ?)", (image["id"], image["name"], mime, screenshot))
                db.execute("INSERT INTO timeline (image_id, created_at, note) VALUES (?, ?, ?)",
                           (image["id"], image["created_at"], image["note"]))
        except Exception:
            temporary.unlink(missing_ok=True)
            if installed:
                file.unlink(missing_ok=True)
            raise
        return self._metadata(image)

    def add_screenshot(self, png_bytes, *, note=""):
        name = datetime.now().strftime("截图 %Y-%m-%d %H-%M-%S.png")
        return self._add_image(png_bytes, name, expected_mime="image/png", screenshot=True, note=_note(note))

    def import_bytes(self, data, name, content_type):
        return self._add_image(data, name, expected_mime=UPLOAD_TYPES[content_type], reuse_upload=True)

    def import_path(self, value):
        source = _source_path(value)
        if source.suffix.lower() not in IMAGE_SUFFIXES:
            raise ValueError("仅支持 PNG、JPEG、GIF 和 BMP 图片路径")
        try:
            resolved = source.resolve(strict=True)
            if os.name == "nt" and not (WINDOWS_DRIVE.match(str(resolved)) or WSL_SHARE.match(str(resolved))):
                raise ValueError("仅支持本机图片路径")
            if not resolved.is_file():
                raise ValueError("图片路径须指向文件")
            if resolved.parent == self.images and IMAGE_ID.fullmatch(resolved.stem):
                image = self._lookup_image(resolved.stem)
                if image is not None and self._image_file(image) == resolved:
                    return self._metadata(image)
            data = _read_local_image(resolved)
        except (OSError, RuntimeError) as exc:
            raise ValueError("找不到本机图片或无法读取") from exc
        return self._add_image(data, source.name)

    def _managed_file(self, image, *, missing_ok=False):
        file = self._image_file(image)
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

    def _lookup_image(self, image_id):
        with closing(self._connect()) as db:
            return db.execute(f"SELECT {_NODE_COLUMNS} {_NODE_JOIN} WHERE image_id = ? AND deleting = 0",
                              (image_id,)).fetchone()

    def _matching_upload(self, name, mime, data):
        image_id, _, suffix = name.rpartition(".")
        if not IMAGE_ID.fullmatch(image_id) or "." + suffix != IMAGE_TYPES[mime]:
            return None
        image = self._lookup_image(image_id)
        if image is not None and image["mime"] == mime:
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

    def read_image(self, image_id):
        image = self._lookup_image(image_id) if IMAGE_ID.fullmatch(image_id) else None
        if image is None:
            raise DraftImageMissing("找不到草稿图片")
        return self._read_image(image), image["mime"]

    def timeline(self, before=None, limit=30):
        if not 1 <= limit <= MAX_TIMELINE_PAGE:
            raise ValueError(f"每页须为 1 至 {MAX_TIMELINE_PAGE} 张截图")
        boundary, args = "", ()
        if before is not None:
            timestamp, _, image_id = before.partition("~")
            try:
                created_at = float(timestamp)
                _image_id(image_id)
                if len(before) > 80 or not math.isfinite(created_at):
                    raise ValueError
            except ValueError as exc:
                raise ValueError("截图时间轴分页游标无效") from exc
            boundary, args = "AND (created_at, image_id) < (?, ?)", (created_at, image_id)
        with closing(self._connect()) as db:
            rows = db.execute(f"""
                SELECT {_NODE_COLUMNS} {_NODE_JOIN} WHERE deleting = 0 {boundary}
                ORDER BY created_at DESC, image_id DESC LIMIT ?
            """, (*args, limit + 1)).fetchall()
            has_legacy_text = db.execute(f"SELECT 1 FROM blocks WHERE {_LEGACY_TEXT_FILTER} LIMIT 1").fetchone()
        page = rows[:limit]
        cursor = f'{page[-1]["created_at"]}~{page[-1]["id"]}' if len(rows) > limit else None
        result = {"items": [self._metadata(image) for image in page], "next_before": cursor}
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

    def update_note(self, image_id, note):
        image_id, note = _image_id(image_id), _note(note)
        with closing(self._connect()) as db, db:
            updated = db.execute("UPDATE timeline SET note = ? WHERE image_id = ? AND deleting = 0",
                                 (note, image_id))
            if not updated.rowcount:
                raise DraftImageMissing("找不到这张截图")
            image = db.execute(f"SELECT {_NODE_COLUMNS} {_NODE_JOIN} WHERE image_id = ?", (image_id,)).fetchone()
        return self._metadata(image)

    def delete(self, image_id):
        image_id = _image_id(image_id)
        with closing(self._connect()) as db:
            # A durable intent lets a retry finish if the process exits after unlink but before commit.
            with db:
                pending = db.execute("UPDATE timeline SET deleting = 1 WHERE image_id = ?", (image_id,)).rowcount
            if pending:
                self._finish_delete(db, image_id)

    def _finish_delete(self, db, image_id):
        failure = None
        with db:
            db.execute("BEGIN IMMEDIATE")
            image = db.execute(f"SELECT images.id, images.mime, deleting {_NODE_JOIN} WHERE image_id = ?",
                               (image_id,)).fetchone()
            if image is None:
                return
            if not image["deleting"]:
                raise DraftDeleteError("无法删除受管图片，请重试")
            try:
                self._managed_file(image, missing_ok=True).unlink(missing_ok=True)
            except (OSError, DraftImageMissing) as exc:
                db.execute("UPDATE timeline SET deleting = 0 WHERE image_id = ?", (image_id,))
                failure = exc
            else:
                notes = _legacy_notes(db).get(image_id, [])
                db.executemany("DELETE FROM blocks WHERE position = ?", ((row["position"],) for row in notes))
                db.execute("DELETE FROM blocks WHERE image_id = ?", (image_id,))
                db.execute("DELETE FROM images WHERE id = ?", (image_id,))
        if failure is not None:
            raise DraftDeleteError("无法删除受管图片，请确认文件可访问后重试") from failure

    def _selection(self, ids):
        if not isinstance(ids, list) or not 1 <= len(ids) <= MAX_SELECTION_IMAGES:
            raise ValueError(f"请选择 1 至 {MAX_SELECTION_IMAGES} 张截图")
        ids = [_image_id(image_id) for image_id in ids]
        placeholders = ", ".join("?" for _ in ids)
        with closing(self._connect()) as db:
            rows = db.execute(f"""
                SELECT {_NODE_COLUMNS} {_NODE_JOIN} WHERE deleting = 0 AND image_id IN ({placeholders})
            """, ids)
            images = {image["id"]: image for image in rows}
        if any(image_id not in images for image_id in ids):
            raise DraftImageMissing("所选截图中有图片已不存在")
        return [images[image_id] for image_id in ids]

    def resolve_copy(self, ids):
        blocks = []
        for image in self._selection(ids):
            self._managed_file(image)
            blocks.append({"image": self._metadata(image)})
            if image["note"]:
                blocks.append({"text": image["note"]})
        return blocks

    def export_html(self, ids):
        remaining = MAX_EXPORT_IMAGE_BYTES
        document = io.BytesIO()
        document.write("""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8">
<title>Focus Time 截图</title>
<style>
body { width: min(900px, 92vw); margin: 2rem auto; font: 1rem/1.6 system-ui, sans-serif; }
article { margin: 0 0 2rem; }
img { display: block; max-width: 100%; height: auto; }
p { white-space: pre-wrap; overflow-wrap: anywhere; }
</style>
<body>
""".encode())
        for image in self._selection(ids):
            data = self._read_image(image)
            remaining -= len(data)
            if remaining < 0:
                raise ValueError("导出的图片数据超过 32 MiB，请分批导出")
            name = escape(image["name"], quote=True)
            document.write(f'<article><img alt="{name}" src="data:{image["mime"]};base64,'.encode())
            document.write(base64.b64encode(data))
            document.write(b'">')
            if image["note"]:
                document.write(f'<p>{escape(image["note"])}</p>'.encode())
            document.write(b'</article>\n')
        document.write(b'</body></html>\n')
        return document.getvalue()
