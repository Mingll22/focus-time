import base64
import http.client
import json
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from focus.drafts import Drafts
from focus.server import Server
from focus.tracker import Tracker
from test_drafts import png


class McpHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "focus.sqlite3"
        self.tracker = Tracker(self.database)
        self.addCleanup(self.tracker.close)
        self.start_server()
        self.addCleanup(self.stop_server)

    def start_server(self):
        self.drafts = Drafts(self.database)
        self.server = Server(("127.0.0.1", 0), self.tracker, drafts=self.drafts)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        self.thread.start()

    def stop_server(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()

    def request(self, method, path, data=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=15)
        headers = {"Content-Type": "application/json", **(headers or {})}
        try:
            body = json.dumps(data, ensure_ascii=False).encode() if data is not None else None
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            return response.status, response.read(), dict(response.getheaders())
        finally:
            connection.close()

    def enable(self):
        status, data, _ = self.request("POST", "/api/draft/mcp", {"enabled": True})
        self.assertEqual(status, 200)
        return json.loads(data)["token"]

    def rpc(self, token, method, params=None, request_id=1, headers=None):
        request = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            request["params"] = params
        status, data, response_headers = self.request("POST", "/mcp", request,
            {"Authorization": "Bearer " + token, "Accept": "application/json, text/event-stream", **(headers or {})})
        return status, json.loads(data) if data else None, response_headers

    def call(self, token, arguments):
        status, body, _ = self.rpc(token, "tools/call", {"name": "list_screenshot_timeline", "arguments": arguments})
        self.assertEqual(status, 200, body)
        return body["result"]

    def test_enable_auth_origin_persistence_and_revocation(self):
        status, body, _ = self.request("GET", "/api/draft/mcp")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"enabled": False, "url": f"http://127.0.0.1:{self.server.server_port}/mcp", "token": None, "tools": []})
        self.assertEqual(self.request("POST", "/mcp", {})[0], 404)
        for invalid in ({}, {"enabled": 1}, {"enabled": True, "extra": 1}):
            self.assertEqual(self.request("POST", "/api/draft/mcp", invalid)[0], 400)
        token = self.enable()
        self.assertEqual(self.enable(), token)
        with self.assertLogs(level="INFO") as logs:
            self.request("GET", "/mcp?" + token, headers={"Authorization": "Bearer " + token})
        self.assertNotIn(token, "\n".join(logs.output))
        self.assertEqual(self.request("GET", "/mcp")[0], 401)
        status, _, headers = self.request("GET", "/mcp", headers={"Authorization": "Bearer wrong"})
        self.assertEqual(status, 401)
        self.assertEqual(headers["WWW-Authenticate"], "Bearer")
        self.assertEqual(self.request("GET", "/mcp", headers={"Authorization": "Bearer " + token})[0], 405)
        self.assertEqual(self.request("DELETE", "/mcp", headers={"Authorization": "Bearer " + token})[0], 405)
        for headers in ({"Origin": "https://evil.example"}, {"Origin": ""},
                        {"Sec-Fetch-Site": "cross-site"}, {"Host": "localhost:1"}):
            self.assertEqual(self.request("GET", "/mcp", headers={"Authorization": "Bearer " + token, **headers})[0], 403)
            self.assertEqual(self.request("GET", "/api/draft/mcp", headers=headers)[0], 403)
        self.stop_server()
        self.start_server()
        self.assertEqual(json.loads(self.request("GET", "/api/draft/mcp")[1])["token"], token)
        self.assertEqual(self.request("POST", "/api/draft/mcp", {"enabled": False})[0], 200)
        self.assertEqual(self.rpc(token, "ping")[0], 404)
        replacement = self.enable()
        self.assertNotEqual(replacement, token)
        self.assertEqual(self.rpc(token, "ping")[0], 401)
        self.assertEqual(self.rpc(replacement, "ping")[0], 200)

    def test_settings_catalog_tracks_discovery_across_toggle(self):
        status, body, _ = self.request("POST", "/api/draft/mcp", {"enabled": True})
        self.assertEqual(status, 200)
        enabled = json.loads(body)
        token = enabled["token"]
        status, discovery, _ = self.rpc(token, "tools/list")
        self.assertEqual(status, 200)
        tool, = discovery["result"]["tools"]
        self.assertEqual(enabled["tools"], [{**tool, "enabled": True}])
        self.assertEqual(json.loads(self.request("GET", "/api/draft/mcp")[1])["tools"], enabled["tools"])
        self.assertEqual(tool["title"], "读取截图时间轴")
        self.assertEqual(tool["description"], "按编号或时间范围读取截图和备注，可附带图片，按时间倒序排列。")
        self.assertIn("inputSchema", tool)
        self.assertIn("annotations", tool)
        name = tool["name"]
        for invalid in ({"tool": "unknown", "enabled": False}, {"tool": name, "enabled": 1},
                        {"tool": name, "enabled": False, "extra": 1}, {"tool": [], "enabled": True}):
            self.assertEqual(self.request("POST", "/api/draft/mcp", invalid)[0], 400)
        status, body, _ = self.request("POST", "/api/draft/mcp", {"tool": name, "enabled": False})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["tools"], [{**tool, "enabled": False}])
        self.assertEqual(self.rpc(token, "tools/list")[1]["result"]["tools"], [])
        self.assertEqual(self.rpc(token, "tools/call", {"name": name, "arguments": {}})[1]["error"]["code"], -32602)
        self.stop_server()
        self.start_server()
        self.assertEqual(json.loads(self.request("GET", "/api/draft/mcp")[1])["tools"], [{**tool, "enabled": False}])
        self.assertEqual(self.rpc(token, "tools/list")[1]["result"]["tools"], [])
        status, body, _ = self.request("POST", "/api/draft/mcp", {"enabled": False})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["tools"], [])
        self.assertEqual(json.loads(self.request("GET", "/api/draft/mcp")[1])["tools"], [])
        status, body, _ = self.request("POST", "/api/draft/mcp", {"enabled": True})
        self.assertEqual(status, 200)
        restored = json.loads(body)
        self.assertNotEqual(restored["token"], token)
        self.assertEqual(restored["tools"], [{**tool, "enabled": False}])
        self.assertEqual(self.rpc(restored["token"], "tools/list")[1]["result"]["tools"], [])
        status, body, _ = self.request("POST", "/api/draft/mcp", {"tool": name, "enabled": True})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["tools"], [{**tool, "enabled": True}])
        self.assertEqual(self.rpc(restored["token"], "tools/list")[1]["result"]["tools"], [tool])
        self.assertNotIn("error", self.rpc(restored["token"], "tools/call", {"name": name, "arguments": {}})[1])

    def test_negotiation_discovery_and_protocol_errors(self):
        token = self.enable()
        for offered in ("2025-11-25", "2025-06-18", "2025-03-26", "unknown"):
            code, body, headers = self.rpc(token, "initialize", {"protocolVersion": offered, "capabilities": {},
                                                                  "clientInfo": {"name": "test", "version": "1"}})
            self.assertEqual(code, 200)
            self.assertTrue(headers["Content-Type"].startswith("application/json"))
            self.assertEqual(body["result"]["protocolVersion"], offered if offered != "unknown" else "2025-11-25")
            self.assertIn("tools", body["result"]["capabilities"])
        code, data, _ = self.request("POST", "/mcp", {"jsonrpc": "2.0", "method": "notifications/initialized"},
                                     {"Authorization": "Bearer " + token, "MCP-Protocol-Version": "2025-11-25"})
        self.assertEqual((code, data), (202, b""))
        self.assertEqual(self.rpc(token, "ping", headers={"MCP-Protocol-Version": "bad"})[0], 400)
        code, body, _ = self.rpc(token, "tools/list")
        tool, = body["result"]["tools"]
        self.assertEqual(tool["name"], "list_screenshot_timeline")
        self.assertTrue(tool["annotations"]["readOnlyHint"])
        self.assertEqual(self.rpc(token, "unknown")[1]["error"]["code"], -32601)
        self.assertEqual(self.rpc(token, "tools/call", {"name": "wrong"})[1]["error"]["code"], -32602)

    def test_time_filters_keyset_sequence_and_real_image(self):
        token = self.enable()
        def create(utc, note, image=False):
            timestamp = datetime.fromisoformat(utc).replace(tzinfo=timezone.utc).timestamp()
            with patch("focus.drafts.time.time", return_value=timestamp):
                return self.drafts.add_screenshot(png(), note=note) if image else self.drafts.create_note(note)
        before = create("2024-03-01T15:59:59", "前一天")
        first = create("2024-03-01T16:00:00", "首条", True)
        second = create("2024-03-02T00:00:00", "中间")
        last = create("2024-03-02T15:59:59", "末条")
        create("2024-03-02T16:00:00", "后一天")
        params = {"start": "2024-03-02", "end": "2024-03-02", "limit": 1}
        seen = []
        while True:
            result = self.call(token, params)
            self.assertEqual(json.loads(result["content"][0]["text"]), result["structuredContent"])
            page = result["structuredContent"]
            seen.extend(page["items"])
            if page["next_before"] is None:
                break
            params["before"] = page["next_before"]
        self.assertEqual([item["sequence"] for item in seen], [last["sequence"], second["sequence"], first["sequence"]])
        self.assertEqual(seen[-1]["created_at"], "2024-03-02T00:00:00+08:00")
        self.assertEqual(seen[-1]["image"]["url"], f'http://127.0.0.1:{self.server.server_port}' + first["url"])
        self.assertNotIn("path", json.dumps(seen))
        result = self.call(token, {"sequence": first["sequence"], "include_images": True})
        image, = result["structuredContent"]["items"]
        content = result["content"][image["image"]["content_index"]]
        self.assertEqual((content["type"], content["mimeType"], base64.b64decode(content["data"])), ("image", "image/png", png()))
        bounds = {"start": "2024-03-01T16:00:00Z", "end": "2024-03-02T08:00:00+08:00"}
        self.assertEqual([item["sequence"] for item in self.call(token, bounds)["structuredContent"]["items"]],
                         [second["sequence"], first["sequence"]])
        precise = {"start": "2024-03-01t16:00:00.000000000000001z", "end": "2024-03-02T00:00:00Z"}
        self.assertEqual([item["sequence"] for item in self.call(token, precise)["structuredContent"]["items"]],
                         [second["sequence"]])
        self.assertEqual(self.call(token, {"sequence": before["sequence"]})["structuredContent"]["items"][0]["note"], "前一天")
        for args in ({"start": "2024-03-02"}, {"start": "2024-03-02", "end": "2024-03-02T00:00:00Z"},
                     {"start": "2024-03-02T00:00:00", "end": "2024-03-03T00:00:00Z"},
                     {"start": "2024-03-02T00:00:00+00:60", "end": "2024-03-03T00:00:00Z"},
                     {"start": "2024-03-03", "end": "2024-03-02"},
                     {"start": "2024-03-03T00:00:00Z", "end": "2024-03-02T00:00:00Z"},
                     {"sequence": True}, {"limit": 51}, {"include_images": True, "limit": 6},
                     {"before": "bad"}, {"include_images": 1}, {"unexpected": 1}):
            with self.subTest(args=args):
                self.assertTrue(self.call(token, args)["isError"])

    def test_image_size_cap_and_missing_image_fallback(self):
        token = self.enable()
        image = self.drafts.add_screenshot(png())
        with patch.object(self.drafts, "read_image", return_value=(b"x" * (8 * 1024 * 1024 + 1), "image/png")):
            result = self.call(token, {"sequence": image["sequence"], "include_images": True})
        self.assertEqual(result["structuredContent"]["items"][0]["image"]["error"], "inline_size_limit")
        self.assertEqual(len(result["content"]), 1)
        another = self.drafts.add_screenshot(png())
        with patch("focus.mcp.MAX_INLINE_BYTES", 10), patch.object(self.drafts, "read_image", return_value=(b"123456", "image/png")):
            result = self.call(token, {"include_images": True})
        first, second = result["structuredContent"]["items"]
        self.assertEqual(first["sequence"], another["sequence"])
        self.assertEqual(first["image"]["content_index"], 1)
        self.assertEqual(second["image"]["error"], "inline_size_limit")
        self.assertEqual(base64.b64decode(result["content"][1]["data"]), b"123456")
        Path(image["windows_path"] or image["path"]).unlink()
        result = self.call(token, {"sequence": image["sequence"], "include_images": True})
        self.assertEqual(result["structuredContent"]["items"][0]["image"]["error"], "unavailable")
        self.assertEqual(len(result["content"]), 1)


if __name__ == "__main__":
    unittest.main()
