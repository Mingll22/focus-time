import base64
import http.client
import json
import os
import struct
import tempfile
import threading
import unittest
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import quote

from focus.drafts import MAX_IMAGE_BYTES, Drafts, _wsl_call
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

    def test_images_survive_source_move_and_service_restart(self):
        directory = self.root / "InputTemp"
        directory.mkdir()
        original = directory / "微信 图片 #1.jpeg"
        original.write_bytes(JPEG)
        first = self.import_image(png())
        second = self.import_path(original.as_uri())
        self.assertEqual(second["name"], original.name)
        self.assertEqual(set(second), {"id", "name", "url", "path", "windows_path"})
        self.assertEqual(self.import_path(second["path"]), second)
        blocks = [{"text": "图前\n"}, {"image": first["id"]}, {"text": "两图之间"},
                  {"image": second["id"]}, {"text": "图后"}]
        status, body, _ = self.request("POST", "/api/draft", {"revision": 0, "blocks": blocks})
        self.assertEqual((status, json.loads(body)), (200, {"revision": 1}))
        original.rename(directory / "moved.jpeg")
        self.stop_server()
        self.start_server()
        status, body, _ = self.request("GET", "/api/draft")
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertEqual(state["revision"], 1)
        self.assertEqual(state["blocks"], [blocks[0], {"image": first}, blocks[2], {"image": second}, blocks[4]])
        self.assertFalse(state["native"]["available"])
        self.assertEqual(self.request("GET", first["url"])[:2], (200, png()))
        self.assertEqual(self.request("GET", second["url"])[:2], (200, JPEG))
        other = Drafts(self.root / "focus.db")
        self.assertEqual(other.read(), {"revision": 0, "blocks": []})
        self.assertNotEqual(other.images, self.drafts.images)

    def test_concurrent_save_and_invalid_reference_leave_consistent_revision(self):
        def save(text):
            status, body, _ = self.request("POST", "/api/draft", {"revision": 0, "blocks": [{"text": text}]})
            return status, json.loads(body)["revision"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(save, ("first editor", "second editor")))
        self.assertCountEqual(outcomes, [(200, 1), (409, 1)])
        state = self.drafts.read()
        self.assertEqual(state["revision"], 1)
        self.assertIn(state["blocks"][0]["text"], ("first editor", "second editor"))
        missing_image = {"revision": 1, "blocks": [{"image": "f" * 32}]}
        self.assertEqual(self.request("POST", "/api/draft", missing_image)[0], 400)
        self.assertEqual(self.drafts.read(), state)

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
        self.assertEqual(self.request("GET", "/api/draft", headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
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

    def test_recent_screenshots_and_copy_use_managed_images_in_order(self):
        upload = self.import_image(GIF, mime="image/gif", name="外部图片.gif")
        screenshots = [self.drafts.add_screenshot(png()) for _ in range(25)]
        status, body, _ = self.request("GET", "/api/draft/screenshots")
        self.assertEqual((status, json.loads(body)), (200, {"items": list(reversed(screenshots[1:]))}))
        screenshot = screenshots[-1]
        self.assertEqual(self.import_path(screenshot["path"]), screenshot)
        self.assertEqual(self.drafts.read()["blocks"], [])
        blocks = [{"text": "图前"}, {"image": screenshot["id"]}, {"text": "图中"}, {"image": upload["id"]}]
        self.assertEqual(self.request("POST", "/api/draft/copy", {"blocks": blocks})[0], 503)
        native = Mock()
        native.status.return_value = {"available": True, "hotkey": "Ctrl+Alt+Shift+S"}
        self.server.native_drafts = native
        status, body, _ = self.request("POST", "/api/draft/copy", {"blocks": blocks})
        self.assertEqual((status, json.loads(body)), (200, {"copied": True}))
        native.copy.assert_called_once_with([blocks[0], {"image": screenshot}, blocks[2], {"image": upload}])
        native.copy.side_effect = RuntimeError("剪贴板正忙")
        status, body, _ = self.request("POST", "/api/draft/copy", {"blocks": [{"text": "文本"}]})
        self.assertEqual((status, json.loads(body)), (503, {"error": "剪贴板正忙"}))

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
