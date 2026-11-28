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
from pathlib import Path, PureWindowsPath
from urllib.parse import unquote, urlsplit


MAX_IMAGE_BYTES = 24 * 1024 * 1024
MAX_DRAFT_BYTES = 1024 * 1024
MAX_DRAFT_BLOCKS = 256
MAX_IMAGE_PIXELS = 64_000_000
IMAGE_TYPES = {
    "image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/bmp": ".bmp",
}
UPLOAD_TYPES = {mime: mime for mime in IMAGE_TYPES} | {"image/x-ms-bmp": "image/bmp"}
IMAGE_SUFFIXES = {*IMAGE_TYPES.values(), ".jpeg"}
IMAGE_ID = re.compile(r"[0-9a-f]{32}")
WINDOWS_DRIVE = re.compile(r"[a-zA-Z]:[/\\]")
WSL_SHARE = re.compile(r"\\\\(?:wsl\.localhost|wsl\$)\\[^\\]+\\", re.IGNORECASE)


class DraftConflict(Exception):
    def __init__(self, revision):
        super().__init__("草稿已在其他页面更新")
        self.revision = revision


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


def _parse_blocks(blocks):
    if not isinstance(blocks, list) or len(blocks) > MAX_DRAFT_BLOCKS:
        raise ValueError("草稿最多包含 256 个图文块")
    result = []
    for block in blocks:
        if isinstance(block, dict) and set(block) == {"text"}:
            text = block["text"]
            if isinstance(text, str) and "\0" not in text:
                text.encode("utf-8", errors="strict")
                result.append((text, None))
                continue
        if isinstance(block, dict) and set(block) == {"image"}:
            image_id = block["image"]
            if isinstance(image_id, str) and IMAGE_ID.fullmatch(image_id):
                result.append((None, image_id))
                continue
        raise ValueError("草稿块须包含文本或已导入图片的编号")
    return result


class Drafts:
    def __init__(self, focus_db):
        focus_db = focus_db.resolve()
        root = focus_db.with_name(focus_db.name + ".draft")
        self.images = root / "images"
        self.images.mkdir(parents=True, exist_ok=True)
        self.database = root / "draft.sqlite3"
        self._mapping_lock = threading.Lock()
        self._wsl_root = None
        self._wsl_retry_at = 0
        with closing(self._connect()) as db, db:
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
            """)

    def _connect(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def _image_file(self, image):
        return self.images / (image["id"] + IMAGE_TYPES[image["mime"]])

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
        return {"id": image["id"], "name": image["name"], "url": f'/api/draft/images/{image["id"]}',
                "path": path, "windows_path": windows_path}

    def _add_image(self, data, name, expected_mime=None, screenshot=False, reuse_upload=False):
        mime = _image_mime(data)
        if expected_mime and mime != expected_mime:
            raise ValueError("图片内容与声明格式不一致")
        name = re.split(r"[/\\]", name)[-1]
        name = "".join(char for char in name if ord(char) >= 32).strip()[:255]
        if reuse_upload:
            existing = self._matching_upload(name, mime, data)
            if existing is not None:
                return self._metadata(existing)
        image = {"id": uuid.uuid4().hex, "name": name or "图片" + IMAGE_TYPES[mime], "mime": mime}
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
                db.execute("INSERT INTO images VALUES (?, ?, ?, ?)",
                           (image["id"], image["name"], mime, screenshot))
        except Exception:
            temporary.unlink(missing_ok=True)
            if installed:
                file.unlink(missing_ok=True)
            raise
        return self._metadata(image)

    def add_screenshot(self, png_bytes):
        name = datetime.now().strftime("截图 %Y-%m-%d %H-%M-%S.png")
        return self._add_image(png_bytes, name, expected_mime="image/png", screenshot=True)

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

    def _managed_file(self, image):
        file = self._image_file(image)
        if not file.is_file() or file.resolve() != file:
            raise DraftImageMissing("受管图片已丢失或无法读取")
        return file

    def _lookup_image(self, image_id):
        with closing(self._connect()) as db:
            return db.execute("SELECT id, name, mime FROM images WHERE id = ?", (image_id,)).fetchone()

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

    def read_image(self, image_id):
        if not IMAGE_ID.fullmatch(image_id):
            raise DraftImageMissing("找不到草稿图片")
        image = self._lookup_image(image_id)
        if image is None:
            raise DraftImageMissing("找不到草稿图片")
        try:
            data = _read_local_image(self._managed_file(image))
        except OSError as exc:
            raise DraftImageMissing("受管图片已丢失或无法读取") from exc
        if not 0 < len(data) <= MAX_IMAGE_BYTES:
            raise DraftImageMissing("受管图片大小无效")
        return data, image["mime"]

    def latest_screenshots(self):
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT id, name, mime FROM images WHERE screenshot = 1 ORDER BY rowid DESC LIMIT 24"
            ).fetchall()
        return [self._metadata(image) for image in rows]

    def read(self):
        with closing(self._connect()) as db:
            rows = db.execute("""
                SELECT draft.revision, blocks.position, blocks.text, images.id, images.name, images.mime
                FROM draft LEFT JOIN blocks ON 1
                LEFT JOIN images ON blocks.image_id = images.id
                ORDER BY blocks.position
            """).fetchall()
        blocks = [
            {"text": row["text"]} if row["text"] is not None else {"image": self._metadata(row)}
            for row in rows if row["position"] is not None
        ]
        return {"revision": rows[0]["revision"], "blocks": blocks}

    def save(self, revision, blocks):
        if type(revision) is not int or not 0 <= revision < (1 << 63) - 1:
            raise ValueError("草稿版本须为有效整数")
        blocks = _parse_blocks(blocks)
        try:
            with closing(self._connect()) as db, db:
                changed = db.execute("UPDATE draft SET revision = revision + 1 WHERE revision = ?", (revision,))
                if not changed.rowcount:
                    raise DraftConflict(db.execute("SELECT revision FROM draft").fetchone()["revision"])
                db.execute("DELETE FROM blocks")
                db.executemany("INSERT INTO blocks VALUES (?, ?, ?)",
                               ((position, text, image_id) for position, (text, image_id) in enumerate(blocks)))
        except sqlite3.IntegrityError as exc:
            raise ValueError("草稿引用的图片不存在") from exc
        return revision + 1

    def resolve_copy(self, blocks):
        blocks = _parse_blocks(blocks)
        ids = {image_id for _, image_id in blocks if image_id}
        images = {}
        if ids:
            placeholders = ", ".join("?" for _ in ids)
            with closing(self._connect()) as db:
                rows = db.execute(f"SELECT id, name, mime FROM images WHERE id IN ({placeholders})", tuple(ids)).fetchall()
            for row in rows:
                self._managed_file(row)
                images[row["id"]] = self._metadata(row)
        if ids != images.keys():
            raise ValueError("草稿引用的图片不存在")
        return [{"text": text} if image_id is None else {"image": images[image_id]} for text, image_id in blocks]
