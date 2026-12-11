import argparse
import base64
import csv
import hmac
import io
import json
import logging
import os
import sqlite3
import threading
import time
import uuid
import webbrowser
from contextlib import ExitStack, closing
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .drafts import (
    MAX_EDITOR_BYTES, MAX_IMAGE_BYTES, TAG_COLORS, UPLOAD_TYPES, DraftDeleteError, DraftImageConflict, DraftImageMissing, Drafts,
)
from .events import InputEvents
from . import mcp
from .native import WindowsActivity
from .tracker import INPUT_IDLE_ALGORITHM, Tracker, TZ
from .windows_draft import HOTKEY_TEXT, KEY_INDICATOR_DEFAULTS, WindowsDrafts

ROOT = Path(__file__).resolve().parent.parent


class RequestTooLarge(ValueError):
    pass


class Collector:
    def __init__(self, tracker):
        self.tracker, self.native = tracker, WindowsActivity()
        self.events = InputEvents(recording=not tracker.settings["paused"])
        self.run_id = uuid.uuid4().hex
        self.stop_event = threading.Event()
        self.sample_lock = threading.RLock()
        self.pending_events = []
        self.thread = threading.Thread(target=self.run, name="collector", daemon=True)

    def sample(self):
        with self.sample_lock:
            error, idle, locked = None, 0, False
            try:
                locked = self.native.read_locked()
                idle = self.events.idle_seconds()
                if idle is None:
                    # No qualifying input has been observed since this process started.
                    idle = self.tracker.settings["idle_minutes"] * 60
                if self.events.error:
                    raise RuntimeError(self.events.error)
                if not self.events.thread.is_alive():
                    raise RuntimeError("键鼠事件采集线程已停止")
            except Exception as exc:
                error = str(exc)
            events = self.events.drain()
            if not self.tracker.settings["paused"]:
                self.pending_events.extend(events)
            self.tracker.add_events(self.pending_events)
            self.pending_events.clear()
            self.tracker.sample(time.time(), time.monotonic(), idle, locked, error, self.run_id,
                                algorithm=INPUT_IDLE_ALGORITHM)

    def configure(self, changes):
        with self.sample_lock:
            self.sample()
            settings = self.tracker.configure(changes)
            self.sample()
            return settings

    def pause(self, value):
        with self.sample_lock:
            changing = value != self.tracker.settings["paused"]
            if changing and value:
                # Seal the input queue before draining the last pre-pause events.
                self.events.set_recording(False)
            try:
                self.sample()
                if changing:
                    self.tracker.set_paused(value)
                    self.sample()
            finally:
                self.events.set_recording(not self.tracker.settings["paused"])
            return self.tracker.status(time.time())

    def start(self):
        self.events.start()
        self.sample()
        self.thread.start()

    def run(self):
        while not self.stop_event.wait(2):
            try:
                self.sample()
            except Exception:
                logging.exception("采集写入失败")
                # The status endpoint becomes stale; never show unpersisted time as tracked.

    def stop(self):
        self.stop_event.set()
        self.thread.join(5)
        try:
            self.sample()
        finally:
            self.events.stop()
            if not self.tracker.settings["paused"]:
                self.pending_events.extend(self.events.drain())
            self.tracker.add_events(self.pending_events)
            self.pending_events.clear()


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, address, tracker, collector=None, *, drafts=None, native_drafts=None):
        self.tracker, self.collector = tracker, collector
        self.drafts, self.native_drafts = drafts, native_drafts
        self.draft_error = None
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self, fmt, *args):
        if urlparse(getattr(self, "path", "")).path in ("/mcp", "/api/draft/mcp"):
            logging.info("MCP endpoint request completed")
        else:
            logging.info(fmt, *args)

    def send_bytes(self, body, content_type="application/json; charset=utf-8", status=200,
                   filename=None, same_origin=False):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data: blob:; frame-ancestors 'none'")
        if same_origin:
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    def json(self, value, status=200):
        self.send_bytes(json.dumps(value, ensure_ascii=False, allow_nan=False).encode(), status=status)

    def safe_host(self):
        expected = f"127.0.0.1:{self.server.server_port}"
        if self.headers.get("Host") != expected:
            self.json({"error": "请使用本机 127.0.0.1 地址访问"}, 403)
            return False
        if self.headers.get_all("Origin", []) not in ([], [f"http://{expected}"]):
            self.json({"error": "拒绝跨站请求"}, 403)
            return False
        return True

    def draft_store(self):
        if self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
            self.json({"error": "拒绝跨站请求"}, 403)
        elif self.server.draft_error:
            self.json({"error": self.server.draft_error}, 503)
        elif self.server.drafts is None:
            self.json({"error": "未找到"}, 404)
        else:
            return self.server.drafts

    def native_status(self):
        native = self.server.native_drafts
        if native:
            status = native.status()
            if status.get("error") is None:
                status.pop("error", None)
            return status
        return {"available": False, "hotkey": HOTKEY_TEXT, "hotkey_registered": False,
                "hotkey_configurable": False,
                "error": "Windows 桌面剪贴板不可用"}

    def mcp_settings(self, drafts, token):
        settings = drafts.mcp_tool_settings() if token is not None else {}
        return {"enabled": token is not None, "url": f"http://127.0.0.1:{self.server.server_port}/mcp", "token": token,
                "tools": [{**tool, "enabled": mcp.tool_enabled(settings, tool["name"])} for tool in mcp.TOOLS] if token is not None else []}

    def mcp_request(self, method):
        drafts = self.draft_store()
        if drafts is None:
            return
        token = drafts.mcp_token()
        if token is None:
            self.json({"error": "未找到"}, 404)
            return
        authorization = self.headers.get("Authorization", "")
        if not authorization.isascii() or not hmac.compare_digest(authorization, "Bearer " + token):
            self.send_response(401)
            self.send_header("WWW-Authenticate", "Bearer")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        version = self.headers.get("MCP-Protocol-Version")
        if version is not None and version not in mcp.VERSIONS:
            self.json({"error": "不支持的 MCP 协议版本"}, 400)
            return
        if method in ("GET", "DELETE"):
            self.send_response(405)
            self.send_header("Allow", "POST")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            self.json({"error": "仅接受 application/json"}, 415)
            return
        try:
            body = json.loads(self.read_body(mcp.MAX_REQUEST_BYTES))
        except (ValueError, UnicodeDecodeError):
            self.json({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}, 400)
            return
        status, result = mcp.handle(body, drafts, f"http://127.0.0.1:{self.server.server_port}")
        if result is None:
            self.send_bytes(b"", status=status)
        else:
            self.json(result, status)

    def do_DELETE(self):
        if not self.safe_host():
            return
        if urlparse(self.path).path == "/mcp":
            self.mcp_request("DELETE")
        else:
            self.json({"error": "未找到"}, 404)

    def get_draft(self, path, query):
        drafts = self.draft_store()
        if drafts is None:
            return
        if path == "/api/draft/timeline":
            params = parse_qs(query, keep_blank_values=True)
            before = params.get("before", [None])[0]
            limit = int(params.get("limit", ["30"])[0])
            filters = {}
            for key in ("has_note", "unread"):
                values = params.get(key)
                if values is not None:
                    if values not in (["true"], ["false"]):
                        raise ValueError(f"{key} 须为 true 或 false")
                    filters[key] = values == ["true"]
            self.json({**drafts.timeline(before=before, limit=limit,
                                         start=params.get("start", [None])[0],
                                         end=params.get("end", [None])[0],
                                         q=params.get("q", [None])[0],
                                         tag=params.get("tag", [None])[0],
                                         tag_id=params.get("tag_id", [None])[0], **filters),
                       "native": self.native_status()})
        elif path == "/api/draft/tags":
            self.json({"items": drafts.list_tags(), "palette": TAG_COLORS})
        elif path == "/api/draft/timeline/legacy-text":
            self.send_bytes(drafts.legacy_text().encode(), "text/plain; charset=utf-8",
                            filename="focus-time-legacy-draft.txt", same_origin=True)
        elif path == "/api/draft/key-indicator":
            native = self.server.native_drafts
            self.json(native.key_indicator_status() if native else {"available": False, "settings": KEY_INDICATOR_DEFAULTS})
        elif path == "/api/draft/hotkey":
            self.json(self.native_status())
        elif path == "/api/draft/mcp":
            self.json(self.mcp_settings(drafts, drafts.mcp_token()))
        elif path == "/api/draft/timeline/editor":
            params = parse_qs(query, keep_blank_values=True)
            image_id = params.get("id", [None])[0]
            version = params.get("v", [None])[0]
            self.json(drafts.editor_state(image_id, version))
        elif path.startswith("/api/draft/images/"):
            params = parse_qs(query, keep_blank_values=True)
            data, mime = drafts.read_image(path.removeprefix("/api/draft/images/"),
                                          editor_version=params.get("editor", [None])[0])
            self.send_bytes(data, mime, same_origin=True)
        else:
            self.json({"error": "未找到"}, 404)

    def do_GET(self):
        if not self.safe_host():
            return
        try:
            path = urlparse(self.path)
            if path.path == "/mcp":
                self.mcp_request("GET")
                return
            if path.path == "/api/draft" or path.path.startswith("/api/draft/"):
                self.get_draft(path.path, path.query)
                return
            query = parse_qs(path.query)
            today = datetime.now(TZ).date().isoformat()
            start, end = query.get("start", [today])[0], query.get("end", [today])[0]
            tracker = self.server.tracker
            if path.path == "/api/input-summary":
                self.json(tracker.input_summary(start, end))
            elif path.path == "/api/status":
                self.json(tracker.status(time.time()))
            elif path.path == "/api/report":
                inputs = query.get("inputs", ["0"])[0]
                if inputs not in ("0", "1"):
                    raise ValueError("inputs 须为 0 或 1")
                report = tracker.report(start, end)
                if inputs == "1":
                    report["input_counts"] = tracker.event_summary(start, end)
                self.json(report)
            elif path.path == "/api/day":
                value = query.get("date", [today])[0]
                detail = tracker.day(value, time.time())
                detail["input_counts"] = tracker.event_summary(value, value)
                self.json(detail)
            elif path.path == "/api/export":
                report = tracker.report(start, end)
                stream = io.StringIO(newline="")
                writer = csv.writer(stream)
                writer.writerow(["date", "active_seconds", "observed_seconds", "sessions", "longest_seconds"])
                for day in report["days"]:
                    writer.writerow(day.values())
                self.send_bytes(stream.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8", filename=f"focus-{start}-{end}.csv")
            elif path.path == "/api/events":
                table = query.get("type", ["input_events"])[0]
                after = int(query.get("after", ["0"])[0])
                view = query.get("view", ["raw"])[0]
                category = query.get("category", ["all"])[0]
                order = query.get("order", ["desc" if view == "activity" else "asc"])[0]
                if view == "activity":
                    if table != "input_events" or order != "desc" or after != 0:
                        raise ValueError("活动列表仅支持最新的键鼠事件")
                    self.json({"items": tracker.recent_events(start, end, category)})
                elif view == "raw":
                    if category != "all":
                        raise ValueError("category 仅适用于活动列表")
                    self.json(tracker.event_page(start, end, table, after, order))
                else:
                    raise ValueError("view 须为 raw 或 activity")
            elif path.path in ("/", "/index.html", "/locale.js", "/hotkey-settings.js", "/app.js", "/draft.js", "/desktop-transport.js", "/screenshot_editor.js", "/vendor/markdown-it.js", "/styles.css", "/favicon.svg"):
                file = ROOT / "web" / ("index.html" if path.path == "/" else path.path[1:])
                if not file.exists():
                    self.json({"message": "采集与统计服务已启动", "status": "/api/status", "report": "/api/report"})
                else:
                    mime = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".svg": "image/svg+xml"}[file.suffix]
                    self.send_bytes(file.read_bytes(), mime + "; charset=utf-8")
            else:
                self.json({"error": "未找到"}, 404)
        except DraftImageConflict as exc:
            self.json({"error": str(exc)}, 409)
        except DraftImageMissing as exc:
            self.json({"error": str(exc)}, 404)
        except (ValueError, TypeError) as exc:
            self.json({"error": str(exc)}, 400)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            logging.exception("请求失败")
            self.json({"error": "读取失败，请查看本机服务日志"}, 500)

    def read_body(self, limit):
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) > 1 or self.headers.get("Transfer-Encoding"):
            raise ValueError("请求体长度无效")
        length = int(lengths[0]) if lengths else 0
        if length < 0:
            raise ValueError("请求体长度无效")
        if length > limit:
            raise RequestTooLarge("请求体过大")
        body = self.rfile.read(length)
        if len(body) != length:
            raise ValueError("请求体不完整")
        return body

    def read_json(self, limit):
        body = json.loads(self.read_body(limit) or b"{}")
        if not isinstance(body, dict):
            raise ValueError("请求体须为对象")
        return body

    def post_draft(self, path, query, content_type):
        drafts = self.draft_store()
        if drafts is None:
            return
        params = parse_qs(query, keep_blank_values=True)
        node_id = params.get("id", [None])[0]
        if path == "/api/draft/timeline/image":
            version = params.get("v", [None])[0]
            if content_type == "application/json":
                body = self.read_json(MAX_IMAGE_BYTES * 4 // 3 + MAX_EDITOR_BYTES + 128)
                png, marks = body.get("png"), body.get("marks")
                if not isinstance(png, str) or not isinstance(marks, list):
                    raise ValueError("须提供 PNG 和涂鸦列表")
                data = base64.b64decode(png, validate=True)
                if len(data) > MAX_IMAGE_BYTES:
                    raise ValueError("单张图片不能超过 24 MiB")
            elif content_type == "image/png":
                data, marks = self.read_body(MAX_IMAGE_BYTES), None
            else:
                self.json({"error": "仅接受 image/png 或 application/json"}, 415)
                return
            self.json(drafts.replace_image(node_id, data, expected_version=version, marks=marks))
            return
        if path == "/api/draft/uploads":
            if content_type not in UPLOAD_TYPES:
                self.json({"error": "须使用支持的图片类型"}, 415)
                return
            filename = params.get("filename", [""])[0]
            if not filename:
                raise ValueError("缺少图片文件名")
            upload_id = drafts.stage_upload(self.read_body(MAX_IMAGE_BYTES), filename, content_type)
            self.json({"upload_id": upload_id})
            return
        if path == "/api/draft/import" and content_type in UPLOAD_TYPES:
            name = params.get("filename", params.get("name", [""]))[0]
            note = self.headers.get("X-Focus-Note")
            self.json(drafts.import_bytes(self.read_body(MAX_IMAGE_BYTES), name, content_type, node_id=node_id,
                                          note=unquote(note, errors="strict") if note is not None else None))
            return
        if content_type != "application/json":
            message = "仅接受 JSON 或支持的图片类型" if path == "/api/draft/import" else "仅接受 application/json"
            self.json({"error": message}, 415)
            return
        body_limits = {
            "/api/draft/hotkey": 4096,
            "/api/draft/import": 1024 * 1024,
            "/api/draft/timeline/create": 512 * 1024,
            "/api/draft/timeline/note": 512 * 1024,
        }
        body = self.read_json(body_limits.get(path, 32 * 1024))
        if path == "/api/draft/mcp":
            if set(body) == {"enabled"} and type(body["enabled"]) is bool:
                token = drafts.set_mcp_enabled(body["enabled"])
            elif (set(body) == {"tool", "enabled"} and type(body["enabled"]) is bool
                  and isinstance(body["tool"], str) and body["tool"] in mcp.HANDLERS):
                drafts.set_mcp_tool_enabled(body["tool"], body["enabled"])
                token = drafts.mcp_token()
            else:
                raise ValueError("请求体须包含有效的 enabled 和工具名称")
            self.json(self.mcp_settings(drafts, token))
        elif path == "/api/draft/import":
            tags = {"tag_ids": body.get("tag_ids"), "new_tag_name": body.get("new_tag_name")}
            if node_id is not None and any(value is not None for value in tags.values()):
                raise ValueError("请通过记录标签接口修改已有记录的标签")
            self.json(drafts.import_path(body.get("path"), node_id=node_id, note=body.get("note"), **tags))
        elif path == "/api/draft/timeline/create":
            note = body.get("note", "")
            tags = {"tag_ids": body.get("tag_ids"), "new_tag_name": body.get("new_tag_name")}
            if body.get("upload_id") is not None:
                self.json(drafts.create_from_upload(body["upload_id"], note, **tags))
            else:
                self.json(drafts.create_note(note, **tags))
        elif path == "/api/draft/tags":
            if (set(body) - {"id", "name", "color"} or
                    any(not isinstance(body[key], str) for key in body)):
                raise ValueError("请提供有效的标签名称、颜色或编号")
            self.json(drafts.save_tag(body.get("name"), body.get("id"), color=body.get("color")))
        elif path == "/api/draft/tags/delete":
            drafts.delete_tag(body.get("id"))
            self.json({"deleted": True})
        elif path == "/api/draft/timeline/tags":
            self.json(drafts.set_node_tags(body.get("id"), body.get("tag_ids"), new_tag_name=body.get("new_tag_name")))
        elif path == "/api/draft/timeline/note":
            self.json(drafts.update_note(body.get("id"), body.get("note")))
        elif path == "/api/draft/timeline/delete":
            drafts.delete(body.get("id"))
            self.json({"deleted": True})
        elif path == "/api/draft/timeline/export":
            self.send_bytes(drafts.export_html(body.get("ids")), "text/html; charset=utf-8",
                            filename="focus-time-screenshots.html", same_origin=True)
        elif path == "/api/draft/key-indicator":
            native = self.server.native_drafts
            if native is None or not native.status()["available"]:
                self.json({"error": "锁定键提示需要 Windows 桌面组件"}, 503)
                return
            try:
                if body == {"preview": True} and body["preview"] is True:
                    native.preview_key_indicator()
                    self.json({"shown": True})
                else:
                    self.json(native.configure_key_indicator(body))
            except RuntimeError as exc:
                self.json({"error": str(exc)}, 409)
        elif path == "/api/draft/hotkey":
            native = self.native_status()
            if not native["hotkey_configurable"]:
                self.json({"error": native.get("error") or "当前服务未启用截图快捷键设置"}, 503)
                return
            try:
                self.server.native_drafts.configure_hotkey(body.get("hotkey"))
            except RuntimeError as exc:
                self.json({"error": str(exc)}, 503)
            else:
                self.json(self.native_status())
        elif path == "/api/draft/timeline/copy":
            try:
                with drafts.resolve_copy(body.get("ids")) as (blocks, revisions):
                    native = self.native_status()
                    if not native["available"]:
                        raise RuntimeError(native.get("error") or "Windows 桌面剪贴板暂不可用")
                    self.server.native_drafts.copy(blocks)
            except (OSError, RuntimeError) as exc:
                self.json({"error": str(exc)}, 503)
                return
            self.json({"copied": True, "note_revisions": revisions})
        else:
            self.json({"error": "未找到"}, 404)

    def do_POST(self):
        if not self.safe_host():
            return
        try:
            path = urlparse(self.path)
            if path.path == "/mcp":
                self.mcp_request("POST")
                return
            content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            if path.path == "/api/draft" or path.path.startswith("/api/draft/"):
                self.post_draft(path.path, path.query, content_type)
                return
            if content_type != "application/json":
                self.json({"error": "仅接受 application/json"}, 415)
                return
            body = self.read_json(4096)
            if path.path == "/api/settings":
                self.json(self.server.collector.configure(body) if self.server.collector else self.server.tracker.configure(body))
            elif path.path in ("/api/pause", "/api/resume"):
                value = path.path == "/api/pause"
                if self.server.collector:
                    self.json(self.server.collector.pause(value))
                else:
                    self.server.tracker.set_paused(value)
                    self.json(self.server.tracker.status(time.time()))
            elif path.path == "/api/stop":
                self.json({"stopping": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
            else:
                self.json({"error": "未找到"}, 404)
        except DraftDeleteError as exc:
            logging.warning("删除截图失败", exc_info=True)
            self.json({"error": str(exc)}, 409)
        except DraftImageConflict as exc:
            self.json({"error": str(exc)}, 409)
        except DraftImageMissing as exc:
            self.json({"error": str(exc)}, 404)
        except RequestTooLarge as exc:
            self.json({"error": str(exc)}, 413)
        except (ValueError, TypeError) as exc:
            self.json({"error": str(exc)}, 400)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            logging.exception("保存失败")
            self.json({"error": "保存失败，请查看本机服务日志"}, 500)


def parse_args():
    parser = argparse.ArgumentParser(description="工作专注时间：本机采集与网页服务")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data", type=Path, default=ROOT / "data" / "focus.sqlite3")
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--no-focus-collector", action="store_true", help="为独立预览关闭专注采集")
    parser.add_argument("--no-screenshot-hotkey", action="store_true", help="禁用 Windows 全局截图快捷键，保留剪贴板")
    return parser.parse_args()


def configure_logging(data):
    data.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=data.parent / "service.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", encoding="utf-8")


def main():
    args = parse_args()
    configure_logging(args.data)
    with ExitStack() as cleanup:
        tracker = cleanup.enter_context(closing(Tracker(args.data)))
        server = cleanup.enter_context(Server(("127.0.0.1", args.port), tracker))
        collector = None if args.no_focus_collector else Collector(tracker)
        server.collector = collector
        try:
            server.drafts = Drafts(args.data)
        except (OSError, sqlite3.Error):
            logging.exception("草稿存储初始化失败")
            server.draft_error = "草稿存储无法打开，请查看本机服务日志"
        if os.name == "nt" and server.drafts:
            server.native_drafts = WindowsDrafts(
                server.drafts.add_screenshot, list_tags=server.drafts.list_tags,
                create_tag=server.drafts.create_capture_tag,
                hotkey_path=server.drafts.database.with_name("screenshot-hotkey.txt"),
                register_hotkey=not args.no_screenshot_hotkey,
            )
            cleanup.callback(server.native_drafts.close)
            server.native_drafts.start()
        try:
            if collector:
                collector.start()
            logging.info("工作专注时间启动 http://127.0.0.1:%s", args.port)
            if args.open:
                webbrowser.open(f"http://127.0.0.1:{args.port}")
            server.serve_forever(poll_interval=.5)
        except KeyboardInterrupt:
            pass
        finally:
            if collector and collector.thread.is_alive():
                collector.stop()
            elif collector:
                collector.events.stop()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        logging.exception("Focus Time 服务异常退出")
        raise SystemExit(1)
