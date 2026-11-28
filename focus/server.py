import argparse
import csv
import io
import json
import logging
import threading
import time
import uuid
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .events import InputEvents
from .native import WindowsActivity
from .tracker import Tracker, TZ

ROOT = Path(__file__).resolve().parent.parent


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
                                algorithm="grace-backdate-keys-buttons-wheel-v2")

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

    def __init__(self, address, tracker, collector=None):
        self.tracker, self.collector = tracker, collector
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self, fmt, *args):
        logging.info(fmt, *args)

    def send_bytes(self, body, content_type="application/json; charset=utf-8", status=200, filename=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; frame-ancestors 'none'")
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
        origin = self.headers.get("Origin")
        if origin and origin != f"http://{expected}":
            self.json({"error": "拒绝跨站请求"}, 403)
            return False
        return True

    def do_GET(self):
        if not self.safe_host():
            return
        try:
            path = urlparse(self.path)
            query = parse_qs(path.query)
            today = datetime.now(TZ).date().isoformat()
            start, end = query.get("start", [today])[0], query.get("end", [today])[0]
            tracker = self.server.tracker
            if path.path == "/api/activity":
                self.json(tracker.activity(start, end))
            elif path.path == "/api/input-summary":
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
            elif path.path in ("/", "/index.html", "/app.js", "/styles.css", "/favicon.svg"):
                file = ROOT / "web" / ("index.html" if path.path == "/" else path.path[1:])
                if not file.exists():
                    self.json({"message": "采集与统计服务已启动", "status": "/api/status", "report": "/api/report"})
                else:
                    mime = {".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".svg": "image/svg+xml"}[file.suffix]
                    self.send_bytes(file.read_bytes(), mime + "; charset=utf-8")
            else:
                self.json({"error": "未找到"}, 404)
        except (ValueError, TypeError) as exc:
            self.json({"error": str(exc)}, 400)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            logging.exception("请求失败")
            self.json({"error": "读取失败，请查看本机服务日志"}, 500)

    def do_POST(self):
        if not self.safe_host():
            return
        try:
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                self.json({"error": "仅接受 application/json"}, 415)
                return
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= 4096:
                raise ValueError("请求体过大")
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError("请求体须为对象")
            if self.path == "/api/settings":
                self.json(self.server.collector.configure(body) if self.server.collector else self.server.tracker.configure(body))
            elif self.path in ("/api/pause", "/api/resume"):
                value = self.path == "/api/pause"
                if self.server.collector:
                    self.json(self.server.collector.pause(value))
                else:
                    self.server.tracker.set_paused(value)
                    self.json(self.server.tracker.status(time.time()))
            elif self.path == "/api/stop":
                self.json({"stopping": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
            else:
                self.json({"error": "未找到"}, 404)
        except (ValueError, TypeError) as exc:
            self.json({"error": str(exc)}, 400)
        except Exception:
            logging.exception("保存失败")
            self.json({"error": "保存失败，请查看本机服务日志"}, 500)


def main():
    parser = argparse.ArgumentParser(description="工作专注时间：本机采集与网页服务")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data", type=Path, default=ROOT / "data" / "focus.sqlite3")
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--no-focus-collector", action="store_true", help="为独立预览关闭专注采集")
    args = parser.parse_args()
    args.data.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=args.data.parent / "service.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", encoding="utf-8")
    tracker = Tracker(args.data)
    server = Server(("127.0.0.1", args.port), tracker)
    collector = None if args.no_focus_collector else Collector(tracker)
    server.collector = collector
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
        server.server_close()
        tracker.close()


if __name__ == "__main__":
    main()
