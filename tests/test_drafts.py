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
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from focus.drafts import MAX_IMAGE_BYTES, MAX_NOTE_CHARS, Drafts, _install_image, _wsl_call
from focus.server import Server
from focus.tracker import Tracker
from focus.windows_draft import WindowsDrafts, parse_hotkey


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


class ScreenshotClipboardTests(unittest.TestCase):
    def test_capture_copies_saved_image_and_nonblank_note(self):
        png_data = png()
        encoded = base64.b64encode(png_data).decode()
        path = "/mnt/c/preview/screenshot.png"
        windows_path = r"C:\preview\screenshot.png"
        for note in ("备注 <&>\r\n第二行 🚀", "", " \t\r\n"):
            with self.subTest(note=note):
                save = Mock(return_value={"note": note, "path": path, "windows_path": windows_path})
                bridge = WindowsDrafts(save)
                blocks = [{"Image": {"WindowsPath": windows_path, "Path": path}}]
                if note.strip():
                    blocks.append({"Text": note})
                with patch.object(bridge, "_send") as send:
                    bridge._finish_screenshot({"png": encoded, "note": note})
                save.assert_called_once_with(png_data, note=note)
                send.assert_called_once_with({"Kind": "finish_capture", "Blocks": blocks})


    def test_annotated_capture_copies_rendered_image_and_passes_editor_data(self):
        rendered = png()
        base_png = png(pixel=b"\0\xff\0")
        marks = [{"tool": "line", "color": "#123456", "weight": 2,
                  "points": [{"x": -5, "y": 0}, {"x": 1, "y": 1}]}]
        windows_path = r"C:\preview\rendered.png"
        path = "/mnt/c/preview/rendered.png"
        save = Mock(return_value={"note": "", "path": path, "windows_path": windows_path})
        bridge = WindowsDrafts(save)
        with patch.object(bridge, "_send") as send:
            bridge._finish_screenshot({
                "png": base64.b64encode(rendered).decode(), "base_png": base64.b64encode(base_png).decode(),
                "marks": marks, "note": "",
            })
        save.assert_called_once_with(rendered, note="", base_png=base_png, marks=marks)
        send.assert_called_once_with({
            "Kind": "finish_capture", "Blocks": [{"Image": {"WindowsPath": windows_path, "Path": path}}],
        })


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

    def test_new_draft_upload_commits_image_long_note_and_tags_together(self):
        upload_path = "/api/draft/uploads?filename=fixture.png"
        status, body, _ = self.request("POST", upload_path, png(), {"Content-Type": "image/png"})
        self.assertEqual(status, 200, body)
        upload_id = json.loads(body)["upload_id"]
        self.assertEqual(self.timeline()["items"], [])
        self.assertEqual(list(self.drafts.images.iterdir()), [])
        self.assertEqual(self.request("GET", f"/api/draft/images/{upload_id}")[0], 404)

        note = "备注🙂" * 6666 + "完毕"
        path = "/api/draft/timeline/create"
        args = {"upload_id": upload_id, "note": note, "new_tag_name": "草稿标签"}
        self.assertEqual(self.request("POST", path, {**args, "note": note + "超"})[0], 400)
        self.assertEqual(self.request("POST", path, {**args, "tag_ids": ["0" * 32]})[0], 400)
        self.assertEqual(self.timeline()["items"], [])
        self.assertEqual(self.drafts.list_tags(), [])
        self.assertEqual(list(self.drafts.images.iterdir()), [])

        status, body, _ = self.request("POST", path, args)
        self.assertEqual(status, 200, body)
        saved = json.loads(body)
        self.assertEqual(saved["note"], note)
        self.assertEqual([tag["name"] for tag in saved["tags"]], ["草稿标签"])
        self.assertEqual(saved["name"], "fixture.png")
        self.assertEqual(self.request("GET", saved["url"])[:2], (200, png()))
        self.assertEqual(json.loads(self.request("POST", path, args)[1])["id"], saved["id"])
        self.assertEqual(self.request("POST", path, {**args, "note": "different"})[0], 400)
        self.assertEqual(len(self.timeline()["items"]), 1)

    def test_tag_colors_are_unique_by_default_and_follow_all_linked_records(self):
        def post(path, data, expected=200):
            status, body, _ = self.request("POST", "/api/draft/" + path, data)
            self.assertEqual(status, expected, body)
            return json.loads(body)

        first = post("tags", {"name": "文档"})
        node = self.drafts.create_note("一条备注")
        outcome = post("timeline/tags", {"id": node["id"], "tag_ids": [first["id"]], "new_tag_name": "待处理"})
        second, = (tag for tag in outcome["tags"] if tag["id"] != first["id"])
        self.assertRegex(first["color"], r"^#[0-9a-f]{6}$")
        self.assertNotEqual(first["color"], second["color"])
        post("tags", {"id": first["id"], "color": "#12345"}, 400)
        post("tags", {"id": first["id"], "color": None}, 400)

        recolored = post("tags", {"id": first["id"], "color": "#ABCDEF"})
        self.assertEqual(recolored, {**first, "color": "#abcdef"})
        self.assertEqual(post("tags", {"id": first["id"], "name": "项目文档"}),
                         {**recolored, "name": "项目文档"})
        self.assertEqual(post("tags", {"id": second["id"], "color": "#abcdef"})["color"], "#abcdef")
        status, body, _ = self.request("GET", f'/api/draft/timeline?tag_id={first["id"]}')
        self.assertEqual(status, 200)
        self.assertEqual({tag["name"]: tag["color"] for tag in json.loads(body)["items"][0]["tags"]},
                         {"项目文档": "#abcdef", "待处理": "#abcdef"})

    def test_capture_tag_creation_reuses_case_space_and_width_variants(self):
        original = self.drafts.save_tag("Focus Time")
        for name in ("fOCUS  tIME", "ＦｏｃｕｓＴｉｍｅ", "Focus\u3000Time"):
            self.assertEqual(self.drafts.create_capture_tag(name), original)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = list(pool.map(self.drafts.create_capture_tag, ("新 标签", "新标签")))
        self.assertEqual(first, second)
        self.assertNotEqual(first["color"], original["color"])
        captured = self.drafts.add_screenshot(png(), tag_id=first["id"])
        self.assertEqual(captured["tags"], [first])
        self.assertEqual(len(self.drafts.list_tags()), 2)

    def test_migrates_legacy_tag_colors_and_serializes_automatic_assignment(self):
        legacy_path = self.root / "legacy.sqlite3"
        legacy_root = legacy_path.with_name(legacy_path.name + ".draft")
        legacy_root.mkdir()
        with closing(sqlite3.connect(legacy_root / "draft.sqlite3")) as db, db:
            db.execute("CREATE TABLE tags (id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE)")
            db.executemany("INSERT INTO tags VALUES (?, ?, ?)", [
                ("a" * 32, "工作", "工作"), ("b" * 32, "学习", "学习"),
            ])

        migrated = Drafts(legacy_path)
        existing = {tag["id"]: tag for tag in migrated.list_tags()}
        self.assertEqual(set(existing), {"a" * 32, "b" * 32})
        self.assertEqual({tag["id"]: tag for tag in Drafts(legacy_path).list_tags()}, existing)
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(migrated.save_tag, (f"测试标签 {index}" for index in range(20))))
        colors = [tag["color"] for tag in migrated.list_tags()]
        self.assertEqual(len(colors), 22)
        self.assertEqual(len(set(colors)), 22)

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

    def new_note(self, note):
        status, body, _ = self.request("POST", "/api/draft/timeline/create", {"note": note})
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def replace_image(self, image, data, version="0"):
        path = f'/api/draft/timeline/image?id={image["id"]}'
        if version is not None:
            path += "&v=" + quote(version)
        return self.request("POST", path, data, {"Content-Type": "image/png"})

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
        self.assertEqual(set(second), {"id", "sequence", "name", "url", "path", "windows_path", "created_at", "note",
                                       "note_revision", "unread", "tags"})
        self.assertEqual(self.import_path(second["path"]), second)
        second["note"] = "图后 <备注>"
        second.update(note_revision=1, unread=True)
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

    def test_migrates_screenshot_storage_as_one_directory(self):
        tag = self.drafts.save_tag("工作")
        mark = {"tool": "text", "text": "第一行\n第二行", "lines": ["第一行", "第二行"],
                "color": "#ff0000", "points": [{"x": 0, "y": 0}, {"x": 1, "y": 1}]}
        base = png(pixel=b"\0\xff\0")
        captured = self.drafts.add_screenshot(png(), note="截图备注", tag_id=tag["id"], base_png=base, marks=[mark])
        version = parse_qs(urlsplit(captured["url"]).query)["v"][0]
        settings = self.drafts.database.parent / "screenshot-hotkey.txt"
        settings.write_text("Ctrl+Alt+F10", encoding="utf-8")
        storage = settings.parent
        legacy = self.root / "focus.sqlite3.draft"
        self.stop_server()
        storage.rename(legacy)
        self.start_server()

        self.assertFalse(legacy.exists())
        saved = self.timeline()["items"][0]
        self.assertEqual({key: value for key, value in saved.items() if key not in ("path", "windows_path")},
                         {key: value for key, value in captured.items() if key not in ("path", "windows_path")})
        self.assertEqual(self.drafts.images, self.root / "focus-sqlite3-draft" / "images")
        self.assertEqual((self.drafts.database.parent / settings.name).read_text(encoding="utf-8"), "Ctrl+Alt+F10")
        self.assertEqual(self.request("GET", saved["url"])[:2], (200, png()))
        editor = self.drafts.editor_state(saved["id"], version)
        self.assertEqual(editor["marks"], [mark])
        base_url = urlsplit(saved["url"]).path + "?" + urlencode({"editor": version})
        self.assertEqual(self.request("GET", base_url)[:2], (200, base))
        self.assertEqual(self.import_path(saved["path"]), saved)
        self.assertEqual(Drafts(self.focus_db).timeline()["items"], [saved])

    def test_refuses_to_merge_two_screenshot_directories(self):
        legacy = self.root / "focus.sqlite3.draft"
        legacy.mkdir()
        with self.assertRaisesRegex(FileExistsError, "同时存在"):
            Drafts(self.focus_db)
        self.assertTrue(legacy.is_dir())
        self.assertTrue(self.drafts.database.is_file())

    def test_keeps_database_names_that_differ_by_punctuation_separate(self):
        names = ("focus.sqlite3", "focus-sqlite3", "focus_hsqlite3")
        locations = [Drafts(self.root / name).images for name in names]
        self.assertEqual(len(set(locations)), len(names))
        for location in locations:
            self.assertNotIn(".", location.parent.name)

    def test_timeline_keyset_handles_equal_times_and_a_new_capture(self):
        timestamp = 1700000000.125
        with patch("focus.drafts.time.time", return_value=timestamp):
            original = [self.drafts.add_screenshot(png()), self.new_note("文字记录"),
                        self.drafts.add_screenshot(png()), self.new_note("同一时间的第二条文字")]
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

    def test_timeline_filters_dates_notes_and_keyset_before_paging(self):
        def make(utc, note, image=False):
            timestamp = datetime.fromisoformat(utc).replace(tzinfo=timezone.utc).timestamp()
            with patch("focus.drafts.time.time", return_value=timestamp):
                return self.drafts.add_screenshot(png(), note=note) if image else self.new_note(note)

        make("2024-03-01T15:59:59", "match outside before")
        oldest = make("2024-03-01T16:00:00", "长备注" + "x" * 300 + " 目标%_ MATCH")
        middle = make("2024-03-02T04:00:00", "目标%_ match", image=True)
        make("2024-03-02T05:00:00", "目标XY match")
        newest = make("2024-03-02T15:59:59", "目标%_ Match")
        make("2024-03-02T16:00:00", "目标%_ match outside after")
        params = {"start": "2024-03-02", "end": "2024-03-02", "q": "  目标%_ mAtCh  ", "limit": 1}
        found = []
        while True:
            page = self.timeline("?" + urlencode(params))
            found.extend(page["items"])
            if page["next_before"] is None:
                break
            params["before"] = page["next_before"]
        self.assertEqual(found, [newest, middle, oldest])
        self.assertEqual(len(self.timeline("?" + urlencode({"q": "   "}))["items"]), 6)
        self.assertEqual(len(self.timeline("?start=0001-01-01&end=9999-12-31")["items"]), 6)
        for params in ({"start": "2024-03-02"}, {"end": "2024-03-02"},
                       {"start": "", "end": "2024-03-02"},
                       {"start": "20240302", "end": "2024-03-02"},
                       {"start": "2024-02-30", "end": "2024-03-02"},
                       {"start": "2024-03-03", "end": "2024-03-02"},
                       {"q": "a" * (MAX_NOTE_CHARS + 1)}):
            with self.subTest(params=params):
                self.assertEqual(self.request("GET", "/api/draft/timeline?" + urlencode(params))[0], 400)

    def test_timeline_filters_note_presence_before_paging_and_after_an_edit(self):
        now = datetime(2024, 3, 2, 12, tzinfo=timezone.utc).timestamp()
        earlier = self.drafts.import_bytes(png(), "old.png", "image/png", note="", created_at=now - 86400)
        missing = self.drafts.import_bytes(png(), "empty.png", "image/png", note="", created_at=now)
        text = self.drafts.create_note("项目纪要", created_at=now + 1)
        blank = self.drafts.import_bytes(png(), "blank.png", "image/png", note="\t\u3000\n", created_at=now + 2)
        self.assertEqual(self.timeline()["items"], [blank, text, missing, earlier])

        params = {"start": "2024-03-02", "end": "2024-03-02", "has_note": "false", "limit": 1}
        page = self.timeline("?" + urlencode(params))
        self.assertEqual(page["items"], [blank])
        next_page = self.timeline("?" + urlencode({**params, "before": page["next_before"]}))
        self.assertEqual(next_page["items"], [missing])
        self.assertIsNone(next_page["next_before"])

        status, body, _ = self.request("POST", "/api/draft/timeline/note", {"id": blank["id"], "note": "补上项目备注"})
        self.assertEqual(status, 200, body)
        params.update(has_note="true", q="项目", limit=10)
        self.assertEqual(self.timeline("?" + urlencode(params))["items"], [json.loads(body), text])
        params["has_note"] = "false"
        self.assertEqual(self.timeline("?" + urlencode(params))["items"], [])
        for value in ("", "1", "null", "true&has_note=false"):
            with self.subTest(value=value):
                self.assertEqual(self.request("GET", "/api/draft/timeline?has_note=" + value)[0], 400)

    def test_sequence_migration_and_no_reuse_after_deletion(self):
        first = self.new_note("第一条")
        second = self.drafts.add_screenshot(png(), note="第二条")
        third = self.new_note("第三条")
        self.stop_server()
        with closing(sqlite3.connect(self.drafts.database)) as db, db:
            db.execute("DROP TABLE timeline")
            db.execute("""CREATE TABLE timeline (
                id TEXT PRIMARY KEY NOT NULL, image_id TEXT UNIQUE REFERENCES images(id) ON DELETE SET NULL,
                created_at REAL NOT NULL, note TEXT NOT NULL,
                deleting INTEGER NOT NULL DEFAULT 0 CHECK (deleting IN (0, 1)))""")
            db.executemany("INSERT INTO timeline VALUES (?, ?, ?, ?, 0)", [
                (third["id"], None, 200, third["note"]),
                (second["id"], second["id"], 100, second["note"]),
                (first["id"], None, 100, first["note"]),
            ])
        self.start_server()
        nodes = self.timeline()["items"]
        ordered = sorted([first["id"], second["id"]]) + [third["id"]]
        self.assertEqual({n["id"]: n["sequence"] for n in nodes},
                         {node_id: index for index, node_id in enumerate(ordered, 1)})
        image = next(node for node in nodes if node["id"] == second["id"])
        self.assertEqual(self.drafts.update_note(second["id"], "更新备注")["sequence"], image["sequence"])
        self.assertEqual(self.request("GET", image["url"])[:2], (200, png()))
        self.drafts.delete(third["id"])
        self.stop_server()
        self.start_server()
        self.assertEqual(self.new_note("删除重启后")["sequence"], 4)
        with closing(sqlite3.connect(self.drafts.database)) as db:
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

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
        for revision, note in enumerate(("描" * MAX_NOTE_CHARS, ""), start=2):
            code, body, _ = self.request("POST", path, {"id": image["id"], "note": note})
            self.assertEqual((code, json.loads(body)), (200, {**image, "note": note,
                                                             "note_revision": revision, "unread": bool(note)}))
        self.assertEqual(self.timeline()["items"][0]["note"], "")

    def test_create_edit_and_delete_pictureless_note(self):
        node = self.new_note("原文字")
        self.assertEqual(node["name"], "文字记录")
        self.assertEqual({key: node[key] for key in ("url", "path", "windows_path", "note")},
                         {"url": None, "path": None, "windows_path": None, "note": "原文字"})
        self.assertEqual(self.timeline()["items"], [node])
        self.assertEqual(self.request("GET", f'/api/draft/images/{node["id"]}')[0], 404)
        self.assertEqual(self.replace_image(node, png())[0], 404)
        for note in ("", "  \n\t", None, "溢" * (MAX_NOTE_CHARS + 1)):
            self.assertEqual(self.request("POST", "/api/draft/timeline/create", {"note": note})[0], 400)
        code, body, _ = self.request("POST", "/api/draft/timeline/note", {"id": node["id"], "note": "纯文本"})
        self.assertEqual((code, json.loads(body)), (200, {**node, "note": "纯文本", "note_revision": 2}))
        self.stop_server()
        self.start_server()
        self.assertEqual(self.timeline()["items"], [{**node, "note": "纯文本", "note_revision": 2}])
        for _ in range(2):
            code, body, _ = self.request("POST", "/api/draft/timeline/delete", {"id": node["id"]})
            self.assertEqual((code, json.loads(body)), (200, {"deleted": True}))
        self.assertEqual(self.timeline()["items"], [])
        self.assertEqual(list(self.drafts.images.iterdir()), [])

    def test_attach_binary_and_path_to_existing_notes(self):
        node = self.new_note("保存的文字")
        attach = f'/api/draft/import?name={quote("附图.png")}&id={node["id"]}'
        png_type = {"Content-Type": "image/png"}
        code, body, _ = self.request("POST", attach, png(), png_type)
        self.assertEqual(code, 200, body)
        attached = json.loads(body)
        for key in ("id", "sequence", "created_at", "note"):
            self.assertEqual(attached[key], node[key])
        self.assertEqual(attached["name"], "附图.png")
        self.assertEqual(self.request("GET", attached["url"])[:2], (200, png()))
        self.assertEqual(self.timeline()["items"], [attached])
        self.assertEqual(self.request("POST", attach, png(), png_type)[0], 409)
        self.assertEqual(self.request("POST", "/api/draft/import?id=" + "e" * 32, png(), png_type)[0], 404)
        self.assertEqual(self.request("POST", "/api/draft/import?id=", png(), png_type)[0], 400)
        self.assertEqual(self.request("POST", "/api/draft/import", png(), png_type)[0], 200)
        changed = png(pixel=b"\0\xff\0")
        code, body, _ = self.replace_image(node, changed)
        self.assertEqual(code, 200, body)
        self.assertEqual(json.loads(body)["sequence"], node["sequence"])
        self.assertEqual(self.request("GET", attached["url"])[:2], (200, changed))

        from_path = self.new_note("路径图片")
        original = self.root / "原图.gif"
        original.write_bytes(GIF)
        code, body, _ = self.request("POST", f'/api/draft/import?id={from_path["id"]}', {"path": original.as_uri()})
        self.assertEqual(code, 200, body)
        path_attachment = json.loads(body)
        self.assertEqual((path_attachment["name"], path_attachment["note"]), (original.name, from_path["note"]))
        self.assertEqual(self.request("GET", path_attachment["url"])[:2], (200, GIF))
        self.assertEqual(self.request("POST", "/api/draft/timeline/delete", {"id": from_path["id"]})[0], 200)
        self.assertEqual(original.read_bytes(), GIF)

    def test_save_attachment_and_note_together(self):
        upload = "/api/draft/import?name=example.png"
        image = self.import_image(png(), name="example.png")
        note = "图文备注 + %\n第二行"
        headers = {"Content-Type": "image/png", "X-Focus-Note": quote(note)}
        code, body, _ = self.request("POST", upload, png(), headers)
        self.assertEqual(code, 200, body)
        saved = json.loads(body)
        self.assertNotEqual(saved["id"], image["id"])
        self.assertEqual(saved["note"], note)
        self.assertEqual(self.request("GET", saved["url"])[:2], (200, png()))

        code, body, _ = self.request("POST", "/api/draft/import", {"path": saved["windows_path"] or saved["path"], "note": ""})
        self.assertEqual(code, 200, body)
        picture_only = json.loads(body)
        self.assertNotEqual(picture_only["id"], saved["id"])
        self.assertEqual(picture_only["note"], "")

        existing = self.new_note("原备注")
        attach = upload + "&id=" + existing["id"]
        self.assertEqual(self.request("POST", attach, b"invalid image", headers)[0], 400)
        self.assertIn(existing, self.timeline()["items"])
        code, body, _ = self.request("POST", attach, png(), headers)
        self.assertEqual(code, 200, body)
        attached = json.loads(body)
        self.assertEqual((attached["id"], attached["created_at"], attached["note"]),
                         (existing["id"], existing["created_at"], note))

    def test_pictureless_notes_copy_and_export_in_order_without_empty_clipboard_write(self):
        first = self.new_note("先 <内容>")
        empty = self.new_note("稍后清空")
        empty = self.drafts.update_note(empty["id"], "  ")
        second = self.new_note("后文字")
        image = self.drafts.add_screenshot(png(), note="图片备注")
        copy_path = "/api/draft/timeline/copy"
        export_path = "/api/draft/timeline/export"
        self.assertEqual(self.request("POST", copy_path, {"ids": [empty["id"]]})[0], 400)
        native = self.server.native_drafts = Mock()
        native.status.return_value = {"available": True}
        code, body, _ = self.request("POST", copy_path, {"ids": [empty["id"]]})
        self.assertEqual(code, 400, body)
        native.copy.assert_not_called()
        ids = {"ids": [first["id"], empty["id"], second["id"]]}
        self.assertEqual(self.request("POST", copy_path, ids)[0], 200)
        native.copy.assert_called_once_with([{"text": first["note"]}, {"text": "\n" + second["note"]}])
        code, body, _ = self.request("POST", export_path, ids)
        self.assertEqual(code, 200, body)
        self.assertEqual(body.count(b"<article>"), 2)
        self.assertNotIn(b"<img", body)
        self.assertIn("先 &lt;内容&gt;".encode(), body)
        self.assertLess(body.index("先 ".encode()), body.index("后文字".encode()))
        ids["ids"].insert(1, image["id"])
        self.assertEqual(self.request("POST", copy_path, ids)[0], 200)
        native.copy.assert_called_with([{"text": first["note"]}, {"image": image}, {"text": image["note"]},
                                       {"text": "\n" + second["note"]}])
        code, body, _ = self.request("POST", export_path, ids)
        self.assertEqual(code, 200, body)
        self.assertEqual(body.count(b"<article>"), 3)
        self.assertLess(body.index("先 ".encode()), body.index(b"data:image/png"))
        self.assertLess(body.index(b"data:image/png"), body.index("后文字".encode()))
        self.assertEqual(self.request("POST", export_path, {"ids": [empty["id"]]})[0], 400)

    def test_attachment_disk_failure_and_interrupted_restart_keep_the_text_node(self):
        node = self.new_note("仍然存在")
        attach = f'/api/draft/import?name=attach.png&id={node["id"]}'
        png_type = {"Content-Type": "image/png"}
        file = self.drafts.images / (node["id"] + ".png")

        def fail_disk(file, data):
            file.with_suffix(".part").write_bytes(data[:10])
            raise OSError("attachment write failed")

        with patch("focus.drafts._install_image", side_effect=fail_disk), self.assertLogs(level="ERROR"):
            self.assertEqual(self.request("POST", attach, png(), png_type)[0], 500)
        self.assertEqual(self.timeline()["items"], [node])
        self.assertEqual(list(self.drafts.images.iterdir()), [])
        with closing(sqlite3.connect(self.drafts.database)) as db, db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM images").fetchone(), (0,))
            db.execute("INSERT INTO images VALUES (?, ?, 'image/png', 0)", (node["id"], "attach.png"))
            db.execute("INSERT INTO image_versions (node_id, version, active) VALUES (?, '0', 0)", (node["id"],))
        file.write_bytes(png())
        file.with_suffix(".part").write_bytes(b"interrupted")
        self.stop_server()
        self.start_server()
        self.assertEqual(self.timeline()["items"], [node])
        self.assertEqual(list(self.drafts.images.iterdir()), [])
        self.assertEqual(self.request("POST", attach, png(), png_type)[0], 200)
        self.assertEqual(self.timeline()["items"][0]["note"], node["note"])

    def test_parallel_attachments_preserve_an_intervening_note_edit(self):
        node = self.new_note("先前内容")
        attach = f'/api/draft/import?name=attach.png&id={node["id"]}'
        png_type = {"Content-Type": "image/png"}
        staged = threading.Event()
        release = threading.Event()

        def paused_install(file, data):
            _install_image(file, data)
            staged.set()
            if not release.wait(5):
                raise RuntimeError("test attachment timed out")

        with ThreadPoolExecutor(max_workers=2) as pool, patch("focus.drafts._install_image", side_effect=paused_install):
            first = pool.submit(self.request, "POST", attach, png(), png_type)
            try:
                self.assertTrue(staged.wait(5))
                self.assertEqual(self.timeline()["items"], [node])
                other = pool.submit(self.request, "POST", attach, png(pixel=b"\0\xff\0"), png_type)
                status, body, _ = self.request("POST", "/api/draft/timeline/note",
                                               {"id": node["id"], "note": "同步修改"})
                self.assertEqual((status, json.loads(body)), (200, {**node, "note": "同步修改", "note_revision": 2}))
            finally:
                release.set()
            status, body, _ = first.result(timeout=5)
            self.assertEqual(status, 200, body)
            attached = json.loads(body)
            self.assertEqual(other.result(timeout=5)[0], 409)
        self.assertEqual(attached["note"], "同步修改")
        self.assertEqual(self.request("GET", attached["url"])[:2], (200, png()))
        self.assertEqual(self.timeline()["items"], [attached])

    def test_native_annotation_capture_publishes_one_record_and_reuses_its_base(self):
        original = png(pixel=b"\0\0\xff")
        rendered = png(pixel=b"\xff\0\0")
        mark = {"tool": "rectangle", "color": "#eb4e45", "weight": 2,
                "points": [{"x": -5, "y": 0}, {"x": 1, "y": 1}]}
        with self.assertRaisesRegex(ValueError, "底图"):
            self.drafts.add_screenshot(rendered, base_png=png(width=2), marks=[mark])

        def fail_base(file, content):
            if content == original:
                raise OSError("cannot write base image")
            _install_image(file, content)

        with patch("focus.drafts._install_image", side_effect=fail_base):
            with self.assertRaisesRegex(OSError, "cannot write base image"):
                self.drafts.add_screenshot(rendered, base_png=original, marks=[mark])
        self.assertEqual(self.timeline()["items"], [])
        self.assertEqual(list(self.drafts.images.iterdir()), [])

        image = self.drafts.add_screenshot(rendered, base_png=original, marks=[mark], note="随图备注")
        self.assertEqual(self.timeline()["items"], [image])
        self.assertTrue(image["unread"])
        version = image["url"].split("?v=")[1]
        source = f'/api/draft/images/{image["id"]}?editor='
        editor = f'/api/draft/timeline/editor?id={image["id"]}&v='
        self.assertEqual(self.request("GET", image["url"])[:2], (200, rendered))
        self.assertEqual(self.request("GET", source + version)[:2], (200, original))
        self.assertEqual(json.loads(self.request("GET", editor + version)[1])["marks"], [mark])

        updated_mark = {**mark, "color": "#299a6a"}
        fresh = png(pixel=b"\0\xff\0")
        code, body, _ = self.request("POST", f'/api/draft/timeline/image?id={image["id"]}&v={version}',
                                     {"png": base64.b64encode(fresh).decode(), "marks": [updated_mark]})
        self.assertEqual(code, 200, body)
        edited = json.loads(body)
        revised_version = edited["url"].split("?v=")[1]
        self.stop_server()
        self.start_server()
        self.assertEqual(self.timeline()["items"], [edited])
        self.assertEqual(self.request("GET", source + revised_version)[:2], (200, original))
        self.assertEqual(self.request("GET", edited["url"])[:2], (200, fresh))
        self.assertEqual(json.loads(self.request("GET", editor + revised_version)[1])["marks"], [updated_mark])
        self.assertEqual(len(list(self.drafts.images.iterdir())), 2)

    def test_web_editor_keeps_base_and_all_marks_across_saves_and_restart(self):
        image = self.drafts.add_screenshot(png())
        image_id = image["id"]
        editor = f"/api/draft/timeline/editor?id={image_id}&v="
        save = f"/api/draft/timeline/image?id={image_id}&v="
        base = Path(image["windows_path"] or image["path"])
        self.assertEqual(json.loads(self.request("GET", editor + "0")[1]), {"marks": None, "mime": "image/png"})
        points = [{"x": 0, "y": 0}, {"x": 1, "y": 1}]
        marks = [{"tool": tool, "points": points, "weight": 1, "color": "#123456"}
                 for tool in ("brush", "rectangle", "ellipse", "line", "arrow")]
        marks.append({"tool": "text", "points": points, "color": "#123456", "text": "两行\n备注",
                      "lines": ["两行", "备注"]})
        red, green = png(pixel=b"\xff\0\0"), png(pixel=b"\0\xff\0")

        def save_marks(version, png_bytes):
            status, body, _ = self.request("POST", save + version, {
                "png": base64.b64encode(png_bytes).decode(), "marks": marks,
            })
            self.assertEqual(status, 200, body)
            saved = json.loads(body)
            return saved, saved["url"].split("?v=")[1]

        first, first_version = save_marks("0", red)
        self.assertEqual(self.request("GET", first["url"])[:2], (200, red))
        self.assertEqual(self.request("GET", image["url"] + "?editor=" + first_version)[:2], (200, png()))
        self.stop_server()
        self.start_server()
        self.assertEqual(json.loads(self.request("GET", editor + first_version)[1])["marks"], marks)
        self.assertEqual(self.request("GET", editor + "0")[0], 409)
        marks[-1]["text"] = "再次编辑"
        marks[-1]["lines"] = ["再次编辑"]
        second, second_version = save_marks(first_version, green)
        self.assertEqual(self.request("GET", second["url"])[:2], (200, green))
        self.assertEqual(self.request("GET", image["url"] + "?editor=" + second_version)[:2], (200, png()))
        self.assertEqual(set(self.drafts.images.iterdir()), {base, Path(second["windows_path"] or second["path"])})
        self.assertEqual(json.loads(self.request("GET", editor + second_version)[1])["marks"], marks)
        self.assertEqual(self.request("POST", "/api/draft/timeline/delete", {"id": image_id})[0], 200)
        self.assertEqual(list(self.drafts.images.iterdir()), [])

    def test_replace_preserves_node_and_external_original_for_every_format(self):
        replacement = png(pixel=b"\0\xff\0")
        formats = ((".png", png()), (".jpeg", JPEG), (".gif", GIF), (".bmp", BMP))
        for extension, original in formats:
            with self.subTest(extension=extension):
                source = self.root / ("原图" + extension)
                source.write_bytes(original)
                image = self.import_path(source.as_uri())
                image = self.drafts.update_note(image["id"], "保存编辑时应保留备注")
                old_file = Path(image["windows_path"] or image["path"])
                status, body, _ = self.replace_image(image, replacement)
                self.assertEqual(status, 200, body)
                edited = json.loads(body)
                self.assertEqual(set(edited), set(image))
                for key in ("id", "name", "created_at", "note"):
                    self.assertEqual(edited[key], image[key])
                self.assertNotEqual(edited["url"], image["url"])
                self.assertEqual(urlsplit(edited["url"]).path, image["url"])
                new_file = Path(edited["windows_path"] or edited["path"])
                self.assertEqual(new_file.suffix, ".png")
                self.assertEqual(new_file.read_bytes(), replacement)
                self.assertFalse(old_file.exists())
                self.assertEqual(source.read_bytes(), original)
                self.assertEqual(self.import_path(edited["path"]), edited)
                self.assertEqual(self.import_image(replacement, name=new_file.name), edited)
                for url in (image["url"], edited["url"]):
                    code, content, headers = self.request("GET", url)
                    self.assertEqual((code, content, headers["Content-Type"]), (200, replacement, "image/png"))
                    self.assertEqual(headers["Cache-Control"], "no-store")
                export = self.request("POST", "/api/draft/timeline/export", {"ids": [image["id"]]})
                self.assertEqual(export[0], 200, export[1])
                self.assertIn(b"data:image/png;base64," + base64.b64encode(replacement), export[1])
                self.assertEqual(self.timeline()["items"][0], edited)
        self.stop_server()
        self.start_server()
        self.assertEqual(len(self.timeline()["items"]), len(formats))
        for image in self.timeline()["items"]:
            self.assertEqual(self.request("GET", image["url"])[:2], (200, replacement))

    def test_only_valid_bounded_png_writes_and_stale_versions_are_rejected(self):
        image = self.drafts.add_screenshot(png())
        replacement = png(pixel=b"\0\xff\0")
        path = f'/api/draft/timeline/image?id={image["id"]}'
        self.assertEqual(self.request("POST", path, GIF, {"Content-Type": "image/gif"})[0], 415)
        for data in (GIF, b"bad", png(width=65535), b""):
            self.assertEqual(self.replace_image(image, data)[0], 400)
        self.assertEqual(self.request("POST", path, b"", {
            "Content-Type": "image/png", "Content-Length": str(MAX_IMAGE_BYTES + 1),
        })[0], 413)
        self.assertEqual(self.replace_image(image, replacement, version="invalid")[0], 400)
        self.assertEqual(self.replace_image({"id": "f" * 32}, replacement)[0], 404)
        self.assertEqual(self.request("POST", path, replacement, {
            "Content-Type": "image/png", "Origin": "https://remote.example",
        })[0], 403)
        self.assertEqual(self.request("GET", image["url"])[:2], (200, png()))
        status, body, _ = self.replace_image(image, replacement)
        self.assertEqual(status, 200, body)
        edited = json.loads(body)
        self.assertEqual(self.replace_image(image, png())[0], 409)
        self.assertEqual(self.timeline()["items"], [edited])
        revision = parse_qs(urlsplit(edited["url"]).query)["v"][0]
        status, body, _ = self.replace_image(image, png(), version=revision)
        self.assertEqual(status, 200, body)
        revised = json.loads(body)
        self.assertNotEqual(revised["url"], edited["url"])
        self.assertFalse(Path(edited["windows_path"] or edited["path"]).exists())
        self.assertEqual(self.request("GET", edited["url"])[:2], (200, png()))

    def test_replace_keeps_prior_asset_if_disk_write_or_activation_fails(self):
        image = self.drafts.add_screenshot(png(), note="现有备注")
        replacement = png(pixel=b"\0\xff\0")
        primary = Path(image["windows_path"] or image["path"])

        def fail_disk(file, data):
            file.with_suffix(".part").write_bytes(data[:8])
            raise OSError("disk write interrupted")

        with patch("focus.drafts._install_image", side_effect=fail_disk), self.assertLogs(level="ERROR"):
            self.assertEqual(self.replace_image(image, replacement)[0], 500)
        with closing(sqlite3.connect(self.drafts.database)) as db, db:
            db.execute("""CREATE TRIGGER fail_activation BEFORE UPDATE OF active ON image_versions
                          WHEN NEW.active = 1 BEGIN SELECT RAISE(ABORT, 'activation failure'); END""")
        with self.assertLogs(level="ERROR"):
            self.assertEqual(self.replace_image(image, replacement)[0], 500)
        self.assertEqual(self.timeline()["items"], [image])
        self.assertEqual(self.request("GET", image["url"])[:2], (200, png()))
        self.assertEqual(list(self.drafts.images.iterdir()), [primary])
        with closing(sqlite3.connect(self.drafts.database)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM image_versions").fetchone(), (0,))

    def test_restart_reclaims_only_registered_incomplete_versions(self):
        image = self.drafts.add_screenshot(png())
        staged = "a" * 32
        file = self.drafts.images / f'{image["id"]}-{staged}.png'
        partial = file.with_suffix(".part")
        foreign = self.drafts.images / f'{image["id"]}-{"b" * 32}.png'
        with closing(sqlite3.connect(self.drafts.database)) as db, db:
            db.execute("INSERT INTO image_versions (node_id, version, active) VALUES (?, ?, 0)", (image["id"], staged))
        file.write_bytes(png(pixel=b"\0\xff\0"))
        partial.write_bytes(b"pending PNG")
        foreign.write_bytes(b"untracked file")
        self.stop_server()
        self.start_server()
        self.assertFalse(file.exists())
        self.assertFalse(partial.exists())
        self.assertEqual(foreign.read_bytes(), b"untracked file")
        self.assertEqual(self.timeline()["items"], [image])
        self.assertEqual(self.request("GET", image["url"])[:2], (200, png()))

    def test_saved_replacement_survives_cleanup_failure_and_deletes_on_retry(self):
        image = self.drafts.add_screenshot(png(), note="截图备注")
        previous = Path(image["windows_path"] or image["path"])
        replacement = png(pixel=b"\0\xff\0")
        unlink = Path.unlink

        def lock_previous(file, *args, **kwargs):
            if file == previous:
                raise PermissionError("file held open by another process")
            return unlink(file, *args, **kwargs)

        delete_path = "/api/draft/timeline/delete"
        with patch.object(Path, "unlink", lock_previous), self.assertLogs(level="WARNING"):
            status, body, _ = self.replace_image(image, replacement)
            self.assertEqual(status, 200, body)
            edited = json.loads(body)
            self.assertTrue(previous.exists())
            self.assertEqual(self.request("POST", delete_path, {"id": image["id"]})[0], 409)
            self.assertEqual(self.timeline()["items"], [edited])
            self.assertEqual(self.request("GET", edited["url"])[:2], (200, replacement))
        self.assertEqual(self.request("POST", delete_path, {"id": image["id"]})[0], 200)
        self.assertEqual(self.timeline()["items"], [])
        self.assertEqual(list(self.drafts.images.iterdir()), [])

    def test_copy_reads_stable_media_while_edit_and_note_writes_arrive(self):
        image = self.drafts.add_screenshot(png(), note="此前备注")
        replacement = png(pixel=b"\0\xff\0")
        native = self.server.native_drafts = Mock()
        native.status.return_value = {"available": True}
        copy_entered = threading.Event()
        copy_released = threading.Event()
        edit_entered = threading.Event()
        snapshotted = []
        save = self.drafts.replace_image

        def delayed_copy(blocks):
            path = Path(blocks[0]["image"]["windows_path"] or blocks[0]["image"]["path"])
            copy_entered.set()
            if not copy_released.wait(5):
                raise RuntimeError("test copy timed out")
            snapshotted.append((path.read_bytes(), blocks[1]["text"]))

        def observe_edit(*args, **kwargs):
            edit_entered.set()
            return save(*args, **kwargs)

        native.copy.side_effect = delayed_copy
        with ThreadPoolExecutor(max_workers=2) as pool, patch.object(self.drafts, "replace_image", side_effect=observe_edit):
            copied = pool.submit(self.request, "POST", "/api/draft/timeline/copy", {"ids": [image["id"]]})
            try:
                self.assertTrue(copy_entered.wait(5))
                edited = pool.submit(self.replace_image, image, replacement)
                self.assertTrue(edit_entered.wait(5))
                self.assertFalse(edited.done())
                note = self.request("POST", "/api/draft/timeline/note", {"id": image["id"], "note": "同步新备注"})
                self.assertEqual(note[0], 200, note[1])
            finally:
                copy_released.set()
            self.assertEqual(copied.result(timeout=5)[0], 200)
            status, body, _ = edited.result(timeout=5)
        self.assertEqual(status, 200, body)
        current = json.loads(body)
        self.assertEqual(current["note"], "同步新备注")
        self.assertTrue(current["unread"])
        self.assertEqual(self.timeline()["items"], [current])
        self.assertEqual(snapshotted, [(png(), "此前备注")])
        self.assertEqual(self.request("GET", image["url"])[:2], (200, replacement))

    def test_deletion_during_install_cleans_the_active_replacement(self):
        image = self.drafts.add_screenshot(png())
        staging = threading.Event()
        release = threading.Event()
        deleting = threading.Event()
        delete = self.drafts.delete

        def held_install(file, data):
            _install_image(file, data)
            staging.set()
            if not release.wait(5):
                raise RuntimeError("test install timed out")

        def observe_delete(*args):
            deleting.set()
            return delete(*args)

        with ThreadPoolExecutor(max_workers=2) as pool, patch("focus.drafts._install_image", side_effect=held_install), \
                patch.object(self.drafts, "delete", side_effect=observe_delete):
            edited = pool.submit(self.replace_image, image, png(pixel=b"\0\xff\0"))
            try:
                self.assertTrue(staging.wait(5))
                deleted = pool.submit(self.request, "POST", "/api/draft/timeline/delete", {"id": image["id"]})
                self.assertTrue(deleting.wait(5))
                self.assertFalse(deleted.done())
            finally:
                release.set()
            self.assertEqual(edited.result(timeout=5)[0], 200)
            self.assertEqual(deleted.result(timeout=5)[0], 200)
        self.assertEqual(self.timeline()["items"], [])
        self.assertEqual(list(self.drafts.images.iterdir()), [])
        with closing(sqlite3.connect(self.drafts.database)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM image_versions").fetchone(), (0,))

    def test_migrates_image_parent_timeline_with_edits_and_pending_deletion(self):
        self.stop_server()
        edited = "a" * 32
        version = "b" * 32
        pending = "c" * 32
        annotated = png(pixel=b"\0\xff\0")
        file = self.drafts.images / f"{edited}-{version}.png"
        file.write_bytes(annotated)
        original = self.drafts.images / (pending + ".png")
        original.write_bytes(png())
        with closing(sqlite3.connect(self.drafts.database)) as db, db:
            db.executescript("""
                DROP TABLE timeline;
                CREATE TABLE timeline (
                    image_id TEXT PRIMARY KEY REFERENCES images(id) ON DELETE CASCADE,
                    created_at REAL NOT NULL,
                    note TEXT NOT NULL,
                    deleting INTEGER NOT NULL DEFAULT 0 CHECK (deleting IN (0, 1))
                );
                CREATE INDEX timeline_created_at ON timeline (created_at DESC, image_id DESC) WHERE deleting = 0;
            """)
            db.executemany("INSERT INTO images VALUES (?, ?, ?, ?)",
                           [(edited, "original.jpeg", "image/jpeg", 0), (pending, "old.png", "image/png", 1)])
            db.executemany("INSERT INTO timeline VALUES (?, ?, ?, ?)",
                           [(edited, 1700000000, "已编辑的记录", 0), (pending, 1700000001, "待删除", 1)])
            db.execute("INSERT INTO image_versions (node_id, version, active) VALUES (?, ?, 1)", (edited, version))
            db.execute("INSERT INTO blocks VALUES (0, NULL, ?)", (edited,))
        self.start_server()
        node, = self.timeline()["items"]
        self.assertEqual((node["id"], node["created_at"], node["note"]), (edited, 1700000000, "已编辑的记录"))
        self.assertEqual(node["sequence"], 1)
        self.assertTrue(node["url"].endswith("?v=" + version))
        self.assertEqual(self.request("GET", node["url"])[:2], (200, annotated))
        self.assertFalse(original.exists())
        self.new_note("迁移后可新建")
        with closing(sqlite3.connect(self.drafts.database)) as db:
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(db.execute("SELECT image_id FROM blocks").fetchall(), [(edited,)])
            self.assertEqual(db.execute("""
                SELECT timeline.image_id, timeline.note FROM timeline JOIN images ON images.id = timeline.image_id
            """).fetchall(), [(edited, "已编辑的记录")])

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
        })[0], 413)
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
        self.assertEqual(self.timeline("?unread=true")["items"], [screenshot])
        native = Mock()
        native.status.return_value = {"available": True, "hotkey": "Ctrl+Alt+Shift+S"}
        self.server.native_drafts = native
        status, body, _ = self.request("POST", copy_path, selection)
        self.assertEqual((status, json.loads(body)), (200, {
            "copied": True, "note_revisions": {upload["id"]: 0, screenshot["id"]: 1},
        }))
        self.assertEqual(self.timeline("?unread=true")["items"], [])
        self.assertEqual(self.timeline("?unread=false&has_note=true")["items"], [{**screenshot, "unread": False}])
        same_note = self.drafts.update_note(screenshot["id"], note)
        self.assertFalse(same_note["unread"])
        native.copy.assert_called_once_with([{"image": upload}, {"image": screenshot}, {"text": note}])
        native.copy.side_effect = RuntimeError("剪贴板正忙")
        updated = self.drafts.update_note(screenshot["id"], note + "\n新备注")
        self.assertTrue(updated["unread"])
        status, body, _ = self.request("POST", copy_path, selection)
        self.assertEqual((status, json.loads(body)), (503, {"error": "剪贴板正忙"}))
        status, body, headers = self.request("POST", export_path, selection)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "text/html; charset=utf-8")
        self.assertEqual(headers["Content-Disposition"], 'attachment; filename="focus-time-screenshots.html"')
        self.assertEqual(self.timeline("?unread=true")["items"], [updated])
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
