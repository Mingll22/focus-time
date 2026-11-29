import base64
import http.client
import json
import os
import sqlite3
import struct
import tempfile
import threading
import unittest
import zlib
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import quote

from focus.drafts import MAX_IMAGE_BYTES, MAX_NOTE_CHARS, Drafts, _wsl_call
from focus.server import Server
from focus.tracker import Tracker
from focus.windows_draft import parse_hotkey


def png(width=1, height=1, pixel=b"\xff\0\0"):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\0" + pixel))
            + chunk(b"IEND", b""))


GIF = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")
JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwg"
    "JC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAABAAEBAREA/8QAFAABAAAAAAAAAAAAAAAA"
    "AAAACP/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AP7//2Q=="
)
BMP = (struct.pack("<2sI4xI", b"BM", 58, 54)
       + struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 0, 0, 0, 0)
       + b"\0\0\xff\0")


class DraftApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.focus_db = self.root / "focus.sqlite3"
        self.tracker = Tracker(self.focus_db)
        self.addCleanup(self.tracker.close)
        self.start_server()
        self.addCleanup(self.stop_server)

    def start_server(self):
        self.drafts = Drafts(self.focus_db)
        self.server = Server(("127.0.0.1", 0), self.tracker, drafts=self.drafts)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        self.thread.start()

    def stop_server(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()

    def request(self, method, path, body=None, headers=None):
        if isinstance(body, dict):
            body = json.dumps(body, ensure_ascii=False).encode()
        headers = {"Content-Type": "application/json", **(headers or {})}
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=15)
        try:
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            return response.status, response.read(), dict(response.getheaders())
        finally:
            connection.close()

    def import_image(self, image, mime="image/png", name="截图.png"):
        status, body, _ = self.request("POST", f"/api/draft/import?name={quote(name)}", image,
                                       {"Content-Type": mime})
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def import_path(self, path):
        status, body, _ = self.request("POST", "/api/draft/import", {"path": path})
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def timeline(self, query=""):
        status, body, _ = self.request("GET", "/api/draft/timeline" + query)
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def seed_legacy(self, images, blocks):
        self.stop_server()
        self.focus_db = self.root / "legacy.sqlite3"
        root = self.focus_db.with_name(self.focus_db.name + ".draft")
        files = root / "images"
        files.mkdir(parents=True)
        with closing(sqlite3.connect(root / "draft.sqlite3")) as db, db:
            db.executescript("""
                CREATE TABLE draft (id INTEGER PRIMARY KEY CHECK (id = 1), revision INTEGER NOT NULL);
                INSERT INTO draft VALUES (1, 3);
                CREATE TABLE images (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, mime TEXT NOT NULL, screenshot INTEGER NOT NULL
                );
                CREATE TABLE blocks (
                    position INTEGER PRIMARY KEY, text TEXT, image_id TEXT REFERENCES images(id),
                    CHECK ((text IS NULL) <> (image_id IS NULL))
                );
            """)
            for image_id, timestamp, screenshot in images:
                file = files / (image_id + ".png")
                file.write_bytes(png())
                os.utime(file, (timestamp, timestamp))
                db.execute("INSERT INTO images VALUES (?, ?, ?, ?)",
                           (image_id, image_id + ".png", "image/png", screenshot))
            db.executemany("INSERT INTO blocks VALUES (?, ?, ?)",
                           ((position, text, image_id) for position, (text, image_id) in enumerate(blocks)))
        self.start_server()

    def test_nodes_survive_source_move_and_service_restart(self):
        directory = self.root / "InputTemp"
        directory.mkdir()
        original = directory / "微信 图片 #1.jpeg"
        original.write_bytes(JPEG)
        first = self.import_image(png())
        second = self.import_path(original.as_uri())
        self.assertEqual(second["name"], original.name)
        self.assertEqual(set(second), {"id", "name", "url", "path", "windows_path", "created_at", "note"})
        self.assertEqual(self.import_path(second["path"]), second)
        second["note"] = "图后 <备注>"
        status, body, _ = self.request("POST", "/api/draft/timeline/note", {"id": second["id"], "note": second["note"]})
        self.assertEqual((status, json.loads(body)), (200, second))
        original.rename(directory / "moved.jpeg")
        self.stop_server()
        self.start_server()
        state = self.timeline()
        self.assertEqual(set(state), {"items", "next_before", "native"})
        self.assertEqual(state["items"], [second, first])
        self.assertIsNone(state["next_before"])
        self.assertFalse(state["native"]["available"])
        self.assertEqual(self.request("GET", first["url"])[:2], (200, png()))
        self.assertEqual(self.request("GET", second["url"])[:2], (200, JPEG))
        other = Drafts(self.root / "focus.db")
        self.assertEqual(other.timeline(), {"items": [], "next_before": None})
        self.assertNotEqual(other.images, self.drafts.images)

    def test_timeline_keyset_handles_equal_times_and_a_new_capture(self):
        timestamp = 1700000000.125
        with patch("focus.drafts.time.time", return_value=timestamp):
            original = [self.drafts.add_screenshot(png()) for _ in range(4)]
        original.sort(key=lambda item: item["id"], reverse=True)
        page = self.timeline("?limit=2")
        self.assertEqual(page["items"], original[:2])
        self.assertEqual(page["items"][0]["created_at"], timestamp)
        self.assertIsInstance(page["next_before"], str)
        self.drafts.add_screenshot(png())
        self.drafts.delete(original[1]["id"])
        older = self.timeline(f'?limit=2&before={quote(page["next_before"])}')
        self.assertEqual(older["items"], original[2:])
        self.assertIsNone(older["next_before"])
        for invalid in ("?limit=0", "?limit=101", "?limit=5.5", "?before=", "?before=no",
                        "?before=nan~" + original[0]["id"]):
            self.assertEqual(self.request("GET", "/api/draft/timeline" + invalid)[0], 400)

    def test_capture_stores_a_note_and_rolls_back_failed_writes(self):
        capture = self.drafts.add_screenshot(png(), note="选区说明")
        self.assertEqual(self.timeline()["items"], [capture])
        self.assertEqual(capture["note"], "选区说明")
        with self.assertRaises(ValueError):
            self.drafts.add_screenshot(png(), note="字" * (MAX_NOTE_CHARS + 1))
        with closing(sqlite3.connect(self.drafts.database)) as db, db:
            db.execute("""CREATE TRIGGER fail_capture BEFORE INSERT ON timeline
                          BEGIN SELECT RAISE(ABORT, 'save failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.drafts.add_screenshot(png(), note="写入失败的备注")
        self.assertEqual(self.timeline()["items"], [capture])
        self.assertEqual(len(list(self.drafts.images.iterdir())), 1)
        with closing(sqlite3.connect(self.drafts.database)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM images").fetchone()[0], 1)

    def test_note_validation_and_clearing(self):
        image = self.drafts.add_screenshot(png(), note="原备注")
        path = "/api/draft/timeline/note"
        for note in (None, 1, "过" * (MAX_NOTE_CHARS + 1), "\0"):
            self.assertEqual(self.request("POST", path, {"id": image["id"], "note": note})[0], 400)
        self.assertEqual(self.request("POST", path, {"id": "f" * 32, "note": "不存在"})[0], 404)
        self.assertEqual(self.timeline()["items"], [image])
        for note in ("描" * MAX_NOTE_CHARS, ""):
            code, body, _ = self.request("POST", path, {"id": image["id"], "note": note})
            self.assertEqual((code, json.loads(body)), (200, {**image, "note": note}))
        self.assertEqual(self.timeline()["items"][0]["note"], "")

    def test_migrates_every_legacy_image_once_with_adjacent_notes_and_file_times(self):
        first, second, unattached = ("a" * 32, "b" * 32, "c" * 32)
        leading = "图前 " + "字" * MAX_NOTE_CHARS
        self.seed_legacy([(first, 1700000000, True), (second, 1700000001, False), (unattached, 1700000002, True)],
                         [(leading, None), (None, first), ("第一张图后", None), (None, second),
                          ("第二张图后", None), (None, first), ("重复的第一张图后", None)])
        timeline = self.timeline()
        newest, next_image, oldest = timeline["items"]
        self.assertEqual([item["id"] for item in timeline["items"]], [unattached, second, first])
        self.assertNotIn("legacy_text_url", timeline)
        self.assertEqual((newest["created_at"], newest["note"]), (1700000002, ""))
        self.assertEqual(next_image["note"], "第二张图后")
        self.assertEqual(oldest["note"], leading + "\n第一张图后\n重复的第一张图后")
        self.assertEqual(self.import_path(oldest["path"]), oldest)
        self.assertEqual(self.request("GET", oldest["url"])[:2], (200, png()))
        self.drafts.update_note(first, "新备注")
        newest_legacy = "d" * 32
        legacy_file = self.drafts.images / (newest_legacy + ".png")
        legacy_file.write_bytes(png())
        with closing(sqlite3.connect(self.drafts.database)) as db, db:
            # An older runtime still writes the original image schema during source rollback.
            db.execute("INSERT INTO images VALUES (?, ?, ?, ?)", (newest_legacy, "old.png", "image/png", 1))
        self.stop_server()
        self.start_server()
        self.assertEqual(self.timeline()["items"][0]["id"], newest_legacy)
        self.assertEqual(self.timeline()["items"][-1]["note"], "新备注")
        self.drafts.delete(first)
        with closing(sqlite3.connect(self.drafts.database)) as db:
            self.assertEqual(db.execute("SELECT text, image_id FROM blocks ORDER BY position").fetchall(),
                             [(None, second), ("第二张图后", None)])

    def test_unpaired_legacy_text_remains_downloadable_without_fake_nodes(self):
        original = "旧草稿原文\n<标签>\n"
        self.seed_legacy([], [(original, None)])
        state = self.timeline()
        self.assertEqual(state["items"], [])
        code, body, headers = self.request("GET", state["legacy_text_url"])
        self.assertEqual((code, body.decode()), (200, original))
        self.assertEqual(headers["Content-Type"], "text/plain; charset=utf-8")
        self.assertIn("attachment", headers["Content-Disposition"])

    def test_raster_formats_check_bytes_and_payload_limits(self):
        for mime, data in (("image/png", png()), ("image/jpeg", JPEG), ("image/gif", GIF), ("image/bmp", BMP)):
            with self.subTest(mime=mime):
                image = self.import_image(data, mime=mime)
                status, body, headers = self.request("GET", image["url"])
                self.assertEqual((status, body, headers["Content-Type"]), (200, data, mime))
                self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
                self.assertEqual(headers["Cross-Origin-Resource-Policy"], "same-origin")
        invalid = (("image/png", b"<html>plain text</html>"), ("image/png", GIF),
                   ("image/png", png(width=65535)), ("image/png", png()[:-3]), ("image/gif", GIF[:-1]))
        for mime, data in invalid:
            self.assertEqual(self.request("POST", "/api/draft/import", data, {"Content-Type": mime})[0], 400)
        self.assertEqual(self.request("POST", "/api/draft/import", b"<svg/>", {"Content-Type": "image/svg+xml"})[0], 415)
        self.assertEqual(self.request("POST", "/api/draft/import", b"", {
            "Content-Type": "image/png", "Content-Length": str(MAX_IMAGE_BYTES + 1),
        })[0], 400)
        self.assertEqual(len(list(self.drafts.images.iterdir())), 4)

    def test_local_request_and_attachment_boundaries(self):
        image = self.import_image(png())
        self.assertEqual(self.request("GET", image["url"], headers={"Host": "remote.example"})[0], 403)
        self.assertEqual(self.request("GET", image["url"], headers={"Sec-Fetch-Site": "same-site"})[0], 403)
        self.assertEqual(self.request("GET", "/api/draft/timeline", headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.request("POST", "/api/draft/timeline/delete", {"id": image["id"]},
                                      {"Origin": "https://remote.example"})[0], 403)
        self.assertEqual(self.request("POST", "/api/draft/import", png(), {
            "Content-Type": "image/png", "Origin": "https://remote.example",
        })[0], 403)
        for path in ("https://example.com/a.png", "file://example.com/a.png", "relative.png",
                     str(self.focus_db), str(self.root / "nonexistent.png"), "\\\\server\\share\\image.png"):
            self.assertEqual(self.request("POST", "/api/draft/import", {"path": path})[0], 400)
        for image_id in ("../draft.sqlite3", "%2e%2e%2f", "0" * 32, image["id"] + ".png"):
            self.assertEqual(self.request("GET", "/api/draft/images/" + image_id)[0], 404)
        if os.name != "nt":
            target = self.root / "unmanaged.png"
            target.write_bytes(png())
            managed = Path(image["path"])
            managed.unlink()
            managed.symlink_to(target)
            self.assertEqual(self.request("GET", image["url"])[0], 404)
            with self.assertLogs(level="WARNING"):
                status, _, _ = self.request("POST", "/api/draft/timeline/delete", {"id": image["id"]})
            self.assertEqual(status, 409)
            self.assertTrue(managed.is_symlink())
            self.assertEqual(target.read_bytes(), png())
            self.assertEqual(self.timeline()["items"], [image])

    def test_hotkey_endpoint_reports_native_state_and_rejects_cross_site_changes(self):
        path = "/api/draft/hotkey"
        self.assertFalse(json.loads(self.request("GET", path)[1])["hotkey_configurable"])
        self.assertEqual(self.request("POST", path, {"hotkey": "Ctrl+Alt+F8"})[0], 503)

        native = self.server.native_drafts = Mock()
        state = {"available": True, "hotkey_configurable": True, "hotkey_registered": True,
                 "hotkey": "Ctrl+Alt+Shift+S"}
        native.status.side_effect = state.copy

        def configure(value):
            hotkey, _, _ = parse_hotkey(value)
            if hotkey == "Ctrl+Alt+F10":
                raise RuntimeError("组合键已被占用")
            state["hotkey"] = hotkey

        native.configure_hotkey.side_effect = configure
        self.assertEqual(self.request("POST", path, {"hotkey": "Ctrl+Alt+F8"},
                                      {"Sec-Fetch-Site": "cross-site"})[0], 403)
        native.configure_hotkey.assert_not_called()
        self.assertEqual(self.request("POST", path, {"hotkey": "Ctrl+F12"})[0], 400)
        self.assertEqual(json.loads(self.request("POST", path, {"hotkey": "alt+Ctrl+f8"})[1]), state)
        self.assertEqual(self.request("POST", path, {"hotkey": "Ctrl+Alt+F10"})[0], 503)
        self.assertEqual(json.loads(self.request("GET", path)[1])["hotkey"], "Ctrl+Alt+F8")

    def test_screenshot_hotkey_normalization_and_validation(self):
        self.assertEqual(parse_hotkey(" shift + ALT + Ctrl + f24 "), ("Ctrl+Alt+Shift+F24", 7, 0x87))
        self.assertEqual(parse_hotkey("Alt+9"), ("Alt+9", 1, 0x39))
        for value in ("", None, "Shift+S", "Alt+Alt+A", "Win+R", "Ctrl++", "Ctrl+F12", "Alt+F25", "Alt+ß"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_hotkey(value)

    def test_upload_reuses_managed_file_only_with_matching_name_and_bytes(self):
        screenshot = self.drafts.add_screenshot(png())
        managed_name = screenshot["id"] + ".png"
        self.assertEqual(self.import_image(png(), name=managed_name), screenshot)
        different_name = self.import_image(png(), name="other.png")
        self.assertNotEqual(different_name["id"], screenshot["id"])
        different_content = png(pixel=b"\0\xff\0")
        different_image = self.import_image(different_content, name=managed_name)
        self.assertNotEqual(different_image["id"], screenshot["id"])
        self.assertEqual(self.request("GET", different_image["url"])[:2], (200, different_content))
        self.assertEqual(len(list(self.drafts.images.iterdir())), 3)

    def test_timeline_copy_and_export_use_managed_images_and_notes_in_selection_order(self):
        upload = self.import_image(GIF, mime="image/gif", name="外部图片.gif")
        note = '说明 <script>alert("x")</script> &\n第二行'
        screenshot = self.drafts.add_screenshot(png(), note=note)
        self.assertEqual(self.import_path(screenshot["path"]), screenshot)
        selection = {"ids": [upload["id"], screenshot["id"]]}
        copy_path = "/api/draft/timeline/copy"
        export_path = "/api/draft/timeline/export"
        self.assertEqual(self.request("POST", copy_path, selection)[0], 503)
        native = Mock()
        native.status.return_value = {"available": True, "hotkey": "Ctrl+Alt+Shift+S"}
        self.server.native_drafts = native
        status, body, _ = self.request("POST", copy_path, selection)
        self.assertEqual((status, json.loads(body)), (200, {"copied": True}))
        native.copy.assert_called_once_with([{"image": upload}, {"image": screenshot}, {"text": note}])
        native.copy.side_effect = RuntimeError("剪贴板正忙")
        status, body, _ = self.request("POST", copy_path, selection)
        self.assertEqual((status, json.loads(body)), (503, {"error": "剪贴板正忙"}))
        status, body, headers = self.request("POST", export_path, selection)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "text/html; charset=utf-8")
        self.assertEqual(headers["Content-Disposition"], 'attachment; filename="focus-time-screenshots.html"')
        gif = b"data:image/gif;base64," + base64.b64encode(GIF)
        image = b"data:image/png;base64," + base64.b64encode(png())
        escaped_note = "说明 &lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt; &amp;\n第二行".encode()
        self.assertLess(body.index(gif), body.index(image))
        self.assertLess(body.index(image), body.index(escaped_note))
        self.assertNotIn(b"<script>", body)
        self.assertNotIn(b"/api/draft/images/", body)
        with patch("focus.drafts.MAX_EXPORT_IMAGE_BYTES", len(GIF) + len(png()) - 1):
            self.assertEqual(self.request("POST", export_path, selection)[0], 400)
        for path in (copy_path, export_path):
            self.assertEqual(self.request("POST", path, {"ids": []})[0], 400)
            self.assertEqual(self.request("POST", path, {"ids": ["f" * 32]})[0], 404)

    def test_failed_delete_preserves_node_and_retry_only_removes_managed_file(self):
        external = self.root / "original.png"
        external.write_bytes(png())
        image = self.import_path(external.as_uri())
        managed = Path(image["windows_path"] or image["path"])
        reference = self.drafts.add_screenshot(png())
        path = "/api/draft/timeline/delete"
        request = {"id": image["id"]}
        with patch.object(Path, "unlink", side_effect=PermissionError("in use")), self.assertLogs(level="WARNING"):
            self.assertEqual(self.request("POST", path, request)[0], 409)
        self.assertEqual(self.request("GET", image["url"])[:2], (200, png()))
        self.assertIn(image, self.timeline()["items"])
        for _ in range(2):
            status, body, _ = self.request("POST", path, request)
            self.assertEqual((status, json.loads(body)), (200, {"deleted": True}))
        self.assertFalse(managed.exists())
        self.assertEqual(external.read_bytes(), png())
        self.assertEqual(self.request("GET", image["url"])[0], 404)
        self.assertEqual(self.timeline()["items"], [reference])

    def test_deletion_recovers_after_disk_remove_and_db_failure(self):
        image = self.drafts.add_screenshot(png())
        managed = Path(image["windows_path"] or image["path"])
        with closing(sqlite3.connect(self.drafts.database)) as db, db:
            db.execute("""CREATE TRIGGER fail_delete BEFORE DELETE ON images
                          BEGIN SELECT RAISE(ABORT, 'delete failure'); END""")
        with self.assertLogs(level="ERROR"):
            status, _, _ = self.request("POST", "/api/draft/timeline/delete", {"id": image["id"]})
        self.assertEqual(status, 500)
        self.assertFalse(managed.exists())
        self.assertEqual(self.timeline()["items"], [])
        with closing(sqlite3.connect(self.drafts.database)) as db, db:
            self.assertEqual(db.execute("SELECT deleting FROM timeline").fetchone(), (1,))
            db.execute("DROP TRIGGER fail_delete")
        self.stop_server()
        self.start_server()
        self.assertEqual(self.timeline()["items"], [])
        with closing(sqlite3.connect(self.drafts.database)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM timeline").fetchone(), (0,))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM images").fetchone(), (0,))

    def test_retires_freeform_draft_endpoints(self):
        for path in ("/api/draft", "/api/draft/screenshots"):
            self.assertEqual(self.request("GET", path)[0], 404)
        for path in ("/api/draft", "/api/draft/copy"):
            self.assertEqual(self.request("POST", path, {})[0], 404)

    @unittest.skipUnless(os.name == "nt", "需要 Windows 原生进程与 WSL")
    def test_windows_drive_uri_wsl_native_import_and_verified_copy_path(self):
        source = self.root / "Windows 路径 #1.png"
        source.write_bytes(png())
        drive = self.import_path(str(source))
        self.assertEqual(self.import_path(source.as_uri())["name"], source.name)
        mapped_source = _wsl_call("wslpath", "-u", str(source))
        wsl_tmp = _wsl_call("wslpath", "-w", "/tmp")
        if not mapped_source or not wsl_tmp:
            self.skipTest("当前 Windows 没有可用的默认 WSL 发行版")
        self.assertEqual(self.import_path(mapped_source)["name"], source.name)
        self.assertEqual(self.import_path(drive["path"]), drive)
        self.assertEqual(self.import_path(drive["windows_path"]), drive)
        self.assertIsNotNone(_wsl_call("test", "-r", drive["path"]))
        with tempfile.TemporaryDirectory(prefix="focus-draft-test-", dir=wsl_tmp) as temp:
            source = Path(temp) / "Linux 文件.png"
            source.write_bytes(png())
            self.assertEqual(self.import_path(f"/tmp/{source.parent.name}/{source.name}")["name"], source.name)


if __name__ == "__main__":
    unittest.main()
