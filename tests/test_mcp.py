import base64
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode, urlsplit

from focus.drafts import Drafts
from focus.server import Server
from focus.tracker import Tracker
from test_drafts import GIF, JPEG, png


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
        tool, *other_tools = discovery["result"]["tools"]
        self.assertEqual(enabled["tools"], [{**entry, "enabled": True} for entry in (tool, *other_tools)])
        self.assertEqual(json.loads(self.request("GET", "/api/draft/mcp")[1])["tools"], enabled["tools"])
        self.assertEqual(tool["title"], "读取截图时间轴")
        self.assertIn("备注关键词", tool["description"])
        self.assertIn("inputSchema", tool)
        self.assertIn("annotations", tool)
        name = tool["name"]
        for invalid in ({"tool": "unknown", "enabled": False}, {"tool": name, "enabled": 1},
                        {"tool": name, "enabled": False, "extra": 1}, {"tool": [], "enabled": True}):
            self.assertEqual(self.request("POST", "/api/draft/mcp", invalid)[0], 400)
        status, body, _ = self.request("POST", "/api/draft/mcp", {"tool": name, "enabled": False})
        self.assertEqual(status, 200)
        limited = [{**item, "enabled": item["name"] != name} for item in enabled["tools"]]
        self.assertEqual(json.loads(body)["tools"], limited)
        self.assertEqual(self.rpc(token, "tools/list")[1]["result"]["tools"], other_tools)
        self.assertEqual(self.rpc(token, "tools/call", {"name": name, "arguments": {}})[1]["error"]["code"], -32602)
        self.stop_server()
        self.start_server()
        self.assertEqual(json.loads(self.request("GET", "/api/draft/mcp")[1])["tools"], limited)
        self.assertEqual(self.rpc(token, "tools/list")[1]["result"]["tools"], other_tools)
        status, body, _ = self.request("POST", "/api/draft/mcp", {"enabled": False})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["tools"], [])
        self.assertEqual(json.loads(self.request("GET", "/api/draft/mcp")[1])["tools"], [])
        status, body, _ = self.request("POST", "/api/draft/mcp", {"enabled": True})
        self.assertEqual(status, 200)
        restored = json.loads(body)
        self.assertNotEqual(restored["token"], token)
        self.assertEqual(restored["tools"], limited)
        self.assertEqual(self.rpc(restored["token"], "tools/list")[1]["result"]["tools"], other_tools)
        status, body, _ = self.request("POST", "/api/draft/mcp", {"tool": name, "enabled": True})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["tools"], enabled["tools"])
        self.assertEqual(self.rpc(restored["token"], "tools/list")[1]["result"]["tools"], [tool, *other_tools])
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
        tool = body["result"]["tools"][0]
        self.assertEqual(tool["name"], "list_screenshot_timeline")
        self.assertEqual(tool["title"], "读取截图时间轴")
        self.assertIn("keyword", tool["inputSchema"]["properties"])
        self.assertEqual(tool["inputSchema"]["properties"]["has_note"]["type"], "boolean")
        self.assertTrue(tool["annotations"]["readOnlyHint"])
        self.assertEqual(self.rpc(token, "unknown")[1]["error"]["code"], -32601)
        self.assertEqual(self.rpc(token, "tools/call", {"name": "wrong"})[1]["error"]["code"], -32602)

    def test_mutation_tools_authorization_persistence_and_managed_media(self):
        token = self.enable()
        create = "create_screenshot_timeline_node"
        update = "update_screenshot_timeline_note"
        delete = "delete_screenshot_timeline_node"

        def tool(name, args, auth=None):
            return self.rpc(token if auth is None else auth, "tools/call", {"name": name, "arguments": args})

        def toggle(name, value):
            code, data, _ = self.request("POST", "/api/draft/mcp", {"tool": name, "enabled": value})
            self.assertEqual(code, 200)
            return json.loads(data)

        args = {"note": "有图", "created_at": "2024-03-01T12:00:00+08:00",
                "image": {"mimeType": "image/png", "data": base64.b64encode(png()).decode()}}
        toggle(create, False)
        self.assertEqual(tool(create, args)[1]["error"]["code"], -32602)
        self.assertEqual(tool(create, args, auth="wrong")[0], 401)
        self.assertEqual(self.drafts.timeline()["items"], [])
        for name in (create, update, delete):
            toggle(name, True)
        discovery = self.rpc(token, "tools/list")[1]["result"]["tools"]
        aggregate = "update_screenshot_timeline_node"
        self.assertEqual([entry["name"] for entry in discovery],
                         ["list_screenshot_timeline", aggregate, "manage_screenshot_tags"])
        self.assertTrue(discovery[1]["annotations"]["destructiveHint"])
        toggle(aggregate, False)
        for alias in (create, update, delete):
            self.assertEqual(tool(alias, {})[1]["error"]["code"], -32602)
        toggle(aggregate, True)
        created = tool(create, args)[1]["result"]["structuredContent"]
        sequence = created["sequence"]
        self.assertEqual(created["created_at"], "2024-03-01T12:00:00+08:00")
        self.assertNotIn("path", json.dumps(created))
        files = list(self.drafts.images.iterdir())
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].read_bytes(), png())
        toggle(update, False)
        self.assertEqual(tool(update, {"sequence": sequence, "note": "禁用"})[1]["error"]["code"], -32602)
        self.assertEqual(self.call(token, {"sequence": sequence})["structuredContent"]["items"][0]["note"], "有图")
        toggle(update, True)
        updated = tool(update, {"sequence": sequence, "note": ""})[1]["result"]["structuredContent"]
        self.assertEqual(updated["note"], "")
        self.assertEqual(files[0].read_bytes(), png())
        later = tool(create, {"note": "更早时间", "created_at": "2020-01-01T00:00:00Z"})[1]["result"]["structuredContent"]
        self.assertGreater(later["sequence"], sequence)
        self.assertEqual([row["sequence"] for row in self.call(token, {})["structuredContent"]["items"]], [sequence, later["sequence"]])
        toggle(delete, False)
        self.assertEqual(tool(delete, {"sequence": sequence})[1]["error"]["code"], -32602)
        self.assertTrue(files[0].exists())
        toggle(delete, True)
        self.assertTrue(tool(delete, {"sequence": later["sequence"]})[1]["result"]["structuredContent"]["deleted"])
        toggle(update, False)
        self.request("POST", "/api/draft/mcp", {"enabled": False})
        self.stop_server()
        self.start_server()
        new_settings = json.loads(self.request("POST", "/api/draft/mcp", {"enabled": True})[1])
        self.assertNotEqual(token, new_settings["token"])
        token = new_settings["token"]
        self.assertEqual([item["enabled"] for item in new_settings["tools"]], [True, True, True])
        self.assertEqual(len(self.rpc(token, "tools/list")[1]["result"]["tools"]), 3)
        self.assertEqual(tool(update, {"sequence": sequence, "note": "旧工具仍已关闭"})[1]["error"]["code"], -32602)
        toggle(update, True)
        next_node = tool(create, {"note": "重启后"})[1]["result"]["structuredContent"]
        self.assertGreater(next_node["sequence"], later["sequence"])
        with sqlite3.connect(self.drafts.database) as db:
            db.execute("UPDATE timeline SET deleting = 1 WHERE sequence = ?", (sequence,))
        self.assertTrue(tool(update, {"sequence": sequence, "note": "不可见"})[1]["result"]["isError"])
        self.assertEqual(tool(delete, {"sequence": sequence})[1]["result"]["structuredContent"], {"sequence": sequence, "deleted": True})
        self.assertFalse(files[0].exists())
        self.assertEqual(self.call(token, {"sequence": sequence})["structuredContent"]["items"], [])
        self.assertTrue(tool(delete, {"sequence": sequence})[1]["result"]["isError"])

    def test_mutation_validation_and_storage_error_are_tool_errors(self):
        token = self.enable()
        create = "create_screenshot_timeline_node"
        for name in (create, "update_screenshot_timeline_note", "delete_screenshot_timeline_node"):
            self.request("POST", "/api/draft/mcp", {"tool": name, "enabled": True})
        def result(name, args):
            return self.rpc(token, "tools/call", {"name": name, "arguments": args})[1]["result"]
        for args in ({}, {"note": "  "}, {"note": None}, {"note": "x", "created_at": "2024-01-01T00:00:00"},
                     {"note": "x", "created_at": "2024-01-01T00:00:00+01:99"},
                     {"note": "x", "created_at": 1}, {"image": {"mimeType": "image/png", "data": "%%%"}},
                     {"image": {"mimeType": "image/png", "data": base64.b64encode(b"invalid").decode()}},
                     {"image": {"mimeType": "image/jpeg", "data": base64.b64encode(png()).decode()}},
                     {"note": "x", "path": "/tmp/a.png"}):
            with self.subTest(args=args):
                self.assertTrue(result(create, args)["isError"])
        with patch("focus.mcp.MAX_INLINE_BYTES", 2):
            self.assertTrue(result(create, {"image": {"mimeType": "image/png", "data": base64.b64encode(png()).decode()}})["isError"])
        self.assertTrue(result("update_screenshot_timeline_note", {"sequence": True, "note": "x"})["isError"])
        self.assertTrue(result("delete_screenshot_timeline_node", {"sequence": 999})["isError"])
        with patch.object(self.drafts, "create_note", side_effect=OSError("disk")), self.assertLogs(level="ERROR"):
            self.assertTrue(result(create, {"note": "x"})["isError"])
        self.assertEqual(self.drafts.timeline()["items"], [])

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

    def test_timeline_keyword_combines_with_date_and_sequence_before_pagination(self):
        token = self.enable()
        morning = datetime(2024, 3, 1, tzinfo=timezone.utc).timestamp()
        first = self.drafts.create_note("会议纪要 100% Q4", created_at=morning)
        self.drafts.create_note("独立事项 100x", created_at=morning + 60)
        latest = self.drafts.create_note("Q4 会议纪要", created_at=morning + 120)
        previous_day = self.drafts.create_note("Q4 会议纪要", created_at=morning - 86400)

        def page(args):
            return self.call(token, args)["structuredContent"]

        def numbers(result):
            return [row["sequence"] for row in result["items"]]

        self.assertEqual(numbers(page({"keyword": "  q4  "})),
                         [latest["sequence"], first["sequence"], previous_day["sequence"]])
        self.assertEqual(numbers(page({"keyword": "100%"})), [first["sequence"]])
        args = {"start": "2024-03-01", "end": "2024-03-01", "keyword": "会议纪要", "limit": 1}
        first_page = page(args)
        self.assertEqual(numbers(first_page), [latest["sequence"]])
        next_page = page({**args, "before": first_page["next_before"]})
        self.assertEqual(numbers(next_page), [first["sequence"]])
        self.assertIsNone(next_page["next_before"])
        self.assertEqual(numbers(page({**args, "sequence": first["sequence"]})), [first["sequence"]])
        self.assertEqual(numbers(page({**args, "sequence": previous_day["sequence"]})), [])
        self.assertEqual(numbers(page({**args, "sequence": first["sequence"], "keyword": "待办"})), [])
        self.assertEqual(page({"keyword": " "}), page({}))
        for bad in (None, 42, ["Q4"], "q" * 2001, "bad\0value"):
            with self.subTest(keyword=bad):
                self.assertTrue(self.call(token, {"keyword": bad})["isError"])

    def test_annotation_text_search_across_web_and_mcp_after_image_changes(self):
        token = self.enable()
        base = png()
        drawn = png(pixel=b"\0\xff\0")
        points = [{"x": 0, "y": 0}, {"x": 30, "y": 16}]
        mark = {"tool": "text", "text": "复盘 Q4 100%\n下一段", "lines": ["复盘 Q4 100%", "下一段"],
                "color": "#111111", "points": points}
        outline = {"tool": "rectangle", "color": "#abcdef", "weight": 2, "points": points}
        image = self.drafts.add_screenshot(drawn, base_png=base, marks=[mark, outline])
        self.drafts.create_note("另一个备注 Q4 100x")

        def web(keyword, **params):
            status, body, _ = self.request("GET", "/api/draft/timeline?" + urlencode({"q": keyword, **params}))
            self.assertEqual(status, 200, body)
            return json.loads(body)["items"]

        matches = web("  q4 100%  ", has_note="false")
        self.assertEqual([(row["sequence"], row["annotation_match"]) for row in matches], [(image["sequence"], True)])
        self.assertNotIn("marks", matches[0])
        self.assertEqual(web("abcdef"), [])
        self.assertEqual(web("100%\n下一"), matches)

        filters = {"keyword": "复盘", "sequence": image["sequence"], "has_note": False}
        compact = self.call(token, {**filters, "notes_only": True})["structuredContent"]
        self.assertIsNone(compact["next_before"])
        self.assertEqual(len(compact["items"]), 1)
        row = compact["items"][0]
        self.assertEqual(set(row), {"sequence", "created_at", "note"})
        self.assertEqual((row["sequence"], row["note"]), (image["sequence"], ""))
        self.assertAlmostEqual(datetime.fromisoformat(row["created_at"]).timestamp(), image["created_at"], places=5)
        self.assertEqual(self.call(token, {**filters, "count_only": True})["structuredContent"], {"count": 1})
        self.assertEqual(self.call(token, {**filters, "has_note": True, "count_only": True})["structuredContent"], {"count": 0})

        version = urlsplit(image["url"]).query
        updated = {**mark, "text": "已更新", "lines": ["已更新"]}
        status, body, _ = self.request("POST", f'/api/draft/timeline/image?id={image["id"]}&{version}',
                                       {"png": base64.b64encode(drawn).decode(), "marks": [updated]})
        self.assertEqual(status, 200, body)
        self.assertEqual(web("复盘"), [])
        self.assertEqual([row["sequence"] for row in web("已更新")], [image["sequence"]])

        self.drafts.replace_image(image["id"], base)
        self.assertEqual(web("已更新"), [])
        self.assertEqual(self.call(token, {**filters, "keyword": "已更新", "count_only": True})["structuredContent"],
                         {"count": 0})

    def test_tags_compose_with_keyword_and_limit_across_web_mcp_and_capture(self):
        token = self.enable()
        def post(path, data, expected=200):
            status, body, _ = self.request("POST", "/api/draft/" + path, data)
            self.assertEqual(status, expected, body)
            return json.loads(body)

        research = post("tags", {"name": " Research 计划 "})
        work = post("tags", {"name": "工作"})
        post("tags", {"name": "research 计划"}, 400)
        first = self.drafts.create_note("关注比赛", created_at=1709280000)
        second = self.drafts.create_note("关注赛前", created_at=1709280060)
        self.drafts.create_note("关注其他", created_at=1709280120)
        post("timeline/tags", {"id": first["id"], "tag_ids": [research["id"], work["id"]]})
        post("timeline/tags", {"id": second["id"], "tag_ids": [research["id"]]})
        post("timeline/tags", {"id": second["id"], "tag_ids": ["0" * 32]}, 400)
        capture = self.drafts.add_screenshot(png(), note="截图", tag_id=research["id"])
        self.assertEqual(capture["tags"], [research])
        before = self.call(token, {"keyword": "关注", "tag": " RESEARCH ", "limit": 1})["structuredContent"]
        self.assertEqual([row["sequence"] for row in before["items"]], [second["sequence"]])
        self.assertEqual(before["items"][0]["tags"], ["Research 计划"])
        following = self.call(token, {"keyword": "关注", "tag": "research", "limit": 1,
                                      "before": before["next_before"]})["structuredContent"]
        self.assertEqual([row["sequence"] for row in following["items"]], [first["sequence"]])
        status, body, _ = self.request("GET", "/api/draft/timeline?tag=resea&q=%E5%85%B3%E6%B3%A8&limit=1")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["next_before"], before["next_before"])
        status, body, _ = self.request("GET", "/api/draft/timeline?tag_id=" + work["id"] + "&limit=1")
        self.assertEqual(status, 200)
        exact = json.loads(body)
        self.assertEqual([row["sequence"] for row in exact["items"]], [first["sequence"]])
        self.assertIsNone(exact["next_before"])
        status, _, _ = self.request("GET", "/api/draft/timeline?tag_id=invalid")
        self.assertEqual(status, 400)
        renamed = post("tags", {"id": research["id"], "name": "分析"})
        self.assertEqual(self.call(token, {"tag": "Research"})["structuredContent"]["items"], [])
        self.assertEqual(self.drafts.timeline(tag="分析", limit=1)["items"][0]["tags"], [renamed])
        post("tags/delete", {"id": renamed["id"]})
        self.assertEqual(self.drafts.timeline(tag="分析")["items"], [])
        self.assertEqual(self.drafts.timeline(sequence=first["sequence"])["items"][0]["tags"], [work])
        self.assertEqual(len(self.drafts.timeline(tag="")["items"]), 4)

    def test_note_presence_uses_the_same_filter_as_the_web_timeline(self):
        token = self.enable()
        now = datetime(2024, 3, 2, 12, tzinfo=timezone.utc).timestamp()
        with_note = self.drafts.create_note("会议纪要", created_at=now)
        blank = self.drafts.import_bytes(png(), "blank.png", "image/png", note="\t\u3000\n", created_at=now + 1)
        for has_note, expected in ((True, with_note), (False, blank)):
            with self.subTest(has_note=has_note):
                args = {"start": "2024-03-02", "end": "2024-03-02", "limit": 1}
                result = self.call(token, {**args, "has_note": has_note})["structuredContent"]
                self.assertEqual([item["sequence"] for item in result["items"]], [expected["sequence"]])
                self.assertIsNone(result["next_before"])
                query = f"/api/draft/timeline?has_note={str(has_note).lower()}&start=2024-03-02&end=2024-03-02"
                code, body, _ = self.request("GET", query)
                self.assertEqual(code, 200)
                self.assertEqual([item["sequence"] for item in json.loads(body)["items"]], [expected["sequence"]])
        conflicting = self.call(token, {"has_note": False, "keyword": "会议", "sequence": blank["sequence"]})
        self.assertEqual(conflicting["structuredContent"]["items"], [])
        for bad in (None, "true", 1):
            with self.subTest(has_note=bad):
                self.assertTrue(self.call(token, {"has_note": bad})["isError"])

    def test_discovery_count_and_note_projection_use_existing_filters(self):
        token = self.enable()
        params = {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}
        instructions = self.rpc(token, "initialize", params)[1]["result"]["instructions"]
        self.assertIn("总结时间轴备注", instructions)
        self.assertIn("notes_only", instructions)
        self.assertIn("idempotency_key", instructions)
        self.request("POST", "/api/draft/mcp", {"tool": "create_screenshot_timeline_node", "enabled": False})
        self.assertNotIn("idempotency_key", self.rpc(token, "initialize", params)[1]["result"]["instructions"])
        self.request("POST", "/api/draft/mcp", {"tool": "create_screenshot_timeline_node", "enabled": True})
        tools = self.rpc(token, "tools/list")[1]["result"]["tools"]
        self.assertTrue(all(tool["outputSchema"]["type"] == "object" for tool in tools))
        self.assertEqual(tools[1]["inputSchema"]["properties"]["note"]["maxLength"], 20_000)

        tag = self.drafts.save_tag("项目")
        later = self.drafts.create_note("复盘 A", created_at=1709290000)
        earlier = self.drafts.create_note("复盘 B", created_at=1709280000)
        self.drafts.create_note("复盘 未归类", created_at=1709280000)
        for item in (later, earlier):
            self.drafts.set_node_tags(item["id"], [tag["id"]])
        filters = {"keyword": "复盘", "tag": "项目", "has_note": True, "start": "2024-03-01", "end": "2024-03-02"}
        with patch.object(self.drafts, "_metadata", side_effect=AssertionError("must not assemble image or tag metadata")):
            counted = self.call(token, {**filters, "count_only": True, "limit": 1})
            self.assertEqual(counted["structuredContent"], {"count": 2})
            self.assertEqual(json.loads(counted["content"][0]["text"]), {"count": 2})
            self.assertEqual(self.call(token, {**filters, "count_only": True, "sequence": earlier["sequence"]})
                             ["structuredContent"], {"count": 1})
            first = self.call(token, {**filters, "notes_only": True, "limit": 1})["structuredContent"]
            self.assertEqual(set(first["items"][0]), {"sequence", "created_at", "note"})
            self.assertEqual(first["items"][0]["sequence"], later["sequence"])
            second = self.call(token, {**filters, "notes_only": True, "limit": 1,
                                       "before": first["next_before"]})["structuredContent"]
            self.assertEqual(second["items"][0]["sequence"], earlier["sequence"])
            self.assertIsNone(second["next_before"])
        for invalid in ({"count_only": "true"}, {"count_only": True, "before": first["next_before"]},
                        {"count_only": True, "notes_only": True}, {"notes_only": True, "include_images": True}):
            self.assertTrue(self.call(token, invalid)["isError"])

    def test_keyed_creation_deduplicates_concurrent_retries_and_survives_restart(self):
        token = self.enable()
        create = "create_screenshot_timeline_node"
        self.request("POST", "/api/draft/mcp", {"tool": create, "enabled": True})

        def call(args):
            return self.rpc(token, "tools/call", {"name": create, "arguments": args})[1]["result"]

        text = {"note": "复盘总结", "idempotency_key": "summary-retry"}
        with ThreadPoolExecutor(max_workers=6) as pool:
            copies = list(pool.map(call, [text] * 6))
        saved = copies[0]["structuredContent"]
        self.assertTrue(all(reply["structuredContent"] == saved for reply in copies))
        self.assertEqual(self.drafts.timeline()["items"][0]["note_revision"], saved["note_revision"])
        self.assertEqual(len(self.drafts.timeline()["items"]), 1)
        self.assertTrue(call({**text, "note": "不同内容"})["isError"])
        image = {"idempotency_key": "image-retry", "image": {"mimeType": "image/png",
                                                           "data": base64.b64encode(png()).decode()}}
        with patch.object(self.drafts, "_record_timeline_create", side_effect=sqlite3.OperationalError("disk")), self.assertLogs(level="ERROR"):
            self.assertTrue(call(image)["isError"])
        self.assertEqual(list(self.drafts.images.iterdir()), [])
        media = call(image)["structuredContent"]
        self.stop_server()
        self.start_server()
        self.assertEqual(call(text)["structuredContent"], saved)
        retried = call(image)["structuredContent"]
        self.assertEqual(urlsplit(retried["image"]["url"]).path, urlsplit(media["image"]["url"]).path)
        self.assertEqual(retried["sequence"], media["sequence"])
        self.assertEqual(retried["created_at"], media["created_at"])
        self.assertEqual(len(list(self.drafts.images.iterdir())), 1)
        self.drafts.delete(self.drafts.node_id_for_sequence(saved["sequence"]))
        self.assertTrue(call(text)["isError"])
        self.assertEqual(len(self.drafts.timeline()["items"]), 1)

    def test_expected_revision_prevents_overwriting_a_new_web_edit(self):
        token = self.enable()
        update = "update_screenshot_timeline_note"
        self.request("POST", "/api/draft/mcp", {"tool": update, "enabled": True})
        node = self.drafts.create_note("初稿")
        current = self.call(token, {"sequence": node["sequence"]})["structuredContent"]["items"][0]
        args = {"sequence": node["sequence"], "note": "MCP 更新", "expected_note_revision": current["note_revision"]}
        self.request("POST", "/api/draft/timeline/note", {"id": node["id"], "note": "网页刚刚修改"})
        stale = self.rpc(token, "tools/call", {"name": update, "arguments": args})[1]["result"]
        self.assertTrue(stale["isError"])
        fresh = self.call(token, {"sequence": node["sequence"]})["structuredContent"]["items"][0]
        self.assertEqual(fresh["note"], "网页刚刚修改")
        args["expected_note_revision"] = fresh["note_revision"]
        written = self.rpc(token, "tools/call", {"name": update, "arguments": args})[1]["result"]["structuredContent"]
        self.assertEqual(written["note"], "MCP 更新")
        self.assertEqual(written["note_revision"], fresh["note_revision"] + 1)

    def test_aggregate_updates_image_note_tags_and_read_state_atomically(self):
        token = self.enable()

        def wire(name, args):
            return self.rpc(token, "tools/call", {"name": name, "arguments": args})[1]["result"]

        def node(**args):
            return wire("update_screenshot_timeline_node", args)

        def tags(**args):
            return wire("manage_screenshot_tags", args)["structuredContent"]

        def image(mime, data):
            return {"mimeType": mime, "data": base64.b64encode(data).decode()}

        tag = tags(name="复盘")
        self.assertRegex(tag["color"], r"^#[0-9a-f]{6}$")
        tag = tags(id=tag["id"], color="#9368C1")
        self.assertEqual(tag["color"], "#9368c1")
        self.assertEqual(tags(keyword="复")["items"], [tag])
        first = node(note="新建的备注", image=image("image/png", png()), idempotency_key="aggregate-first",
                     tag_ids=[tag["id"]], unread=False)["structuredContent"]
        self.assertEqual(node(note="新建的备注", image=image("image/png", png()), idempotency_key="aggregate-first",
                              tag_ids=[tag["id"]], unread=False)["structuredContent"], first)
        seq = first["sequence"]
        self.assertFalse(first["unread"])
        self.assertEqual(first["tags"], ["复盘"])

        old_files = set(self.drafts.images.iterdir())
        rolled_back = node(sequence=seq, note="失败的备注", tag_ids=["1" * 32], image=image("image/jpeg", JPEG),
                           unread=True, expected_note_revision=first["note_revision"])
        self.assertTrue(rolled_back["isError"])
        self.assertEqual(set(self.drafts.images.iterdir()), old_files)
        original = self.call(token, {"sequence": seq})["structuredContent"]["items"][0]
        self.assertEqual((original["note"], original["tags"], original["unread"]),
                         (first["note"], first["tags"], False))

        changed = node(sequence=seq, note="更新的备注", tag_ids=[], unread=True, image=image("image/jpeg", JPEG),
                       expected_note_revision=first["note_revision"])["structuredContent"]
        self.assertEqual(changed["note_revision"], first["note_revision"] + 1)
        self.assertEqual(changed["note"], "更新的备注")
        self.assertTrue(changed["unread"])
        self.assertEqual(changed["tag_ids"], [])
        image_path = urlsplit(changed["image"]["url"]).path
        status, data, headers = self.request("GET", image_path)
        self.assertEqual((status, data, headers["Content-Type"]), (200, JPEG, "image/jpeg"))
        self.assertTrue(all(not file.exists() for file in old_files))
        self.assertEqual(self.call(token, {"unread": True, "count_only": True})["structuredContent"], {"count": 1})
        self.assertTrue(node(sequence=seq, note="", image=None, tag_ids=[],
                             expected_note_revision=first["note_revision"])["isError"])

        cleared_note = node(sequence=seq, note="")["structuredContent"]
        self.assertIsNotNone(cleared_note["image"])
        self.assertFalse(cleared_note["unread"])
        self.assertTrue(node(sequence=seq, unread=True)["structuredContent"]["unread"])
        self.assertFalse(node(sequence=seq, unread=False)["structuredContent"]["unread"])
        no_image = node(sequence=seq, note="保留记录", image=None, tag_ids=[tag["id"]])["structuredContent"]
        self.assertIsNone(no_image["image"])
        self.assertEqual(list(self.drafts.images.iterdir()), [])
        restored = node(sequence=seq, image=image("image/gif", GIF))["structuredContent"]
        self.assertEqual(restored["sequence"], seq)
        self.assertEqual(self.request("GET", urlsplit(restored["image"]["url"]).path)[1], GIF)
        self.assertEqual(tags(id=tag["id"], name="项目")["name"], "项目")
        self.assertTrue(tags(id=tag["id"], name="")["deleted"])
        self.assertEqual(self.call(token, {"sequence": seq})["structuredContent"]["items"][0]["tags"], [])
        self.assertTrue(node(sequence=seq)["isError"])
        self.assertTrue(node(sequence=seq, note="", image=None, tag_ids=[])["structuredContent"]["deleted"])
        self.assertEqual(list(self.drafts.images.iterdir()), [])

    def test_aggregate_default_and_legacy_denials_have_consistent_discovery(self):
        token = self.enable()
        aggregate = "update_screenshot_timeline_node"
        legacy = "delete_screenshot_timeline_node"
        self.drafts.set_mcp_tool_enabled(legacy, False)
        enabled = json.loads(self.request("GET", "/api/draft/mcp")[1])["tools"]
        self.assertEqual({tool["name"]: tool["enabled"] for tool in enabled},
                         {"list_screenshot_timeline": True, aggregate: False, "manage_screenshot_tags": True})
        self.assertEqual(self.rpc(token, "tools/call", {"name": aggregate, "arguments": {"note": "禁止"}})[1]
                         ["error"]["code"], -32602)
        self.drafts.set_mcp_tool_enabled(aggregate, True)
        self.assertIn("result", self.rpc(token, "tools/call", {"name": aggregate, "arguments": {"note": "开启"}})[1])
        self.assertEqual(self.rpc(token, "tools/call", {"name": legacy, "arguments": {"sequence": 1}})[1]
                         ["error"]["code"], -32602)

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
