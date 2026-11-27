import http.client
import json
import tempfile
import threading
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from focus.server import Server
from focus.events import InputEvent
from focus.codex import CodexObserver
from focus.tracker import Tracker, midnight


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.tracker = Tracker(Path(self.temp.name) / "test.sqlite3")
        self.server = Server(("127.0.0.1", 0), self.tracker)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.tracker.close()
        self.temp.cleanup()

    def request(self, method, path, data=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        body = json.dumps(data) if data is not None else None
        headers = {"Content-Type": "application/json", **(headers or {})}
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        result = response.status, response.read(), dict(response.getheaders())
        connection.close()
        return result

    def test_status_and_settings(self):
        status, data, _ = self.request("GET", "/api/status")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)["app"], "focus-time")
        self.assertEqual(self.request("POST", "/api/settings", {"idle_minutes": 7})[0], 200)
        self.assertEqual(self.tracker.settings["idle_minutes"], 7)
        self.assertEqual(self.request("POST", "/api/settings", {"idle_minutes": -1})[0], 400)

    def test_codex_read_only_api_and_bounded_detail(self):
        folder=Path(self.temp.name)/'sessions';folder.mkdir()
        events=[{'type':'session_meta','payload':{'id':'http-thread','cwd':'/http','source':'cli'}},
                {'type':'response_item','payload':{'type':'message','role':'user','content':[{'text':'<script>unsafe</script>'}]}},
                {'type':'response_item','payload':{'type':'function_call_output','output':'x'*40000}}]
        (folder/'test.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in events),encoding='utf-8')
        observer=CodexObserver(Path(self.temp.name)/'codex.sqlite3',{'sources':[{'id':'test','label':'test','path':str(folder)}]})
        self.server.observer=observer;observer.collect()
        self.assertEqual(self.request('GET','/api/codex/status')[0],200)
        thread=json.loads(self.request('GET','/api/codex/threads')[1])['items'][0]['id']
        messages=json.loads(self.request('GET',f'/api/codex/events?thread={thread}')[1])['items']
        self.assertEqual(len(messages),1)
        self.assertEqual(messages[0]['preview'],'<script>unsafe</script>')
        raw=json.loads(self.request('GET',f'/api/codex/events?thread={thread}&mode=raw')[1])['items']
        self.assertEqual(len(raw),3)
        detail=json.loads(self.request('GET',f'/api/codex/event?id={raw[-1]["id"]}&kind=text')[1])
        self.assertEqual(len(detail['content']),16000)
        self.assertEqual(detail['next_offset'],16000)
        self.assertEqual(self.request('POST','/api/codex/resume',{})[0],404)
        self.assertEqual(self.request('GET',f'/api/codex/events?thread={thread}&types=bad')[0],400)
        self.assertEqual(self.request('GET','/api/codex/status',headers={'Origin':'https://example.org'})[0],403)

    def test_web_assets_and_daily_input_counts(self):
        status, body, headers = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b'/app.js', body)
        self.assertIn("text/html", headers["Content-Type"])
        self.assertEqual(self.request("GET", "/app.js")[0], 200)
        self.assertEqual(self.request("GET", "/styles.css")[0], 200)
        self.assertEqual(self.request("GET", "/../data/focus.sqlite3")[0], 404)
        at = midnight(date(2026, 9, 15)) + 3600
        self.tracker.add_events([(at, at, "key_down", 1, 0)])
        _, body, _ = self.request("GET", "/api/day?date=2026-09-15")
        self.assertEqual(json.loads(body)["input_counts"], {"key_down": 1})

    def test_cross_origin_and_rebinding_rejected(self):
        self.assertEqual(self.request("POST", "/api/pause", {}, {"Origin": "https://example.org"})[0], 403)
        self.assertEqual(self.request("GET", "/api/status", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.request("POST", "/api/pause", {}, {"Content-Type": "text/plain"})[0], 415)
        self.assertFalse(self.tracker.settings["paused"])

    def test_event_pagination_preserves_every_record(self):
        at = midnight(date(2026, 9, 15))
        self.tracker.add_events([(at + n, at + n, "key_down", 1, 0) for n in range(503)])
        _, raw, _ = self.request("GET", "/api/events?start=2026-09-15&end=2026-09-15")
        first = json.loads(raw)
        self.assertEqual(len(first["items"]), 500)
        _, raw, _ = self.request("GET", f'/api/events?start=2026-09-15&end=2026-09-15&after={first["next_after"]}')
        second = json.loads(raw)
        self.assertEqual(len(second["items"]), 3)
        self.assertIsNone(second["next_after"])
        self.assertEqual(len({r["id"] for r in first["items"] + second["items"]}), 503)

    def test_activity_aggregates_all_rows_without_exposing_key_details(self):
        at = midnight(date(2026, 9, 15))
        self.tracker.add_events([InputEvent(at+n, at+n, "key_down", 2, 0, 65, 30, "A") for n in range(503)])
        status, body, _ = self.request("GET", "/api/activity?start=2026-09-15&end=2026-09-15")
        self.assertEqual(status, 200)
        result = json.loads(body)
        self.assertEqual(result["total_count"], 1006)
        self.assertEqual(result["points"][0]["count"], 120)
        self.assertEqual(set(result["points"][0]), {"start", "end", "count"})
        self.assertEqual(self.request("GET", "/api/activity?start=2026-09-16&end=2026-09-15")[0], 400)

    def test_export_and_range_errors(self):
        status, data, headers = self.request("GET", "/api/export?start=2026-09-15&end=2026-09-16")
        self.assertEqual(status, 200)
        self.assertIn("text/csv", headers["Content-Type"])
        self.assertIn(b"2026-09-15", data)
        self.assertEqual(self.request("GET", "/api/report?start=2026-09-16&end=2026-09-15")[0], 400)
        self.assertEqual(self.request("GET", "/api/report?start=2020-01-01&end=2026-09-15")[0], 400)

    def test_duration_report_does_not_scan_input_events(self):
        url = "/api/report?start=2026-09-15&end=2026-09-15"
        with patch.object(self.tracker, "event_summary", return_value={"key_down": 3}) as counts:
            status, raw, _ = self.request("GET", url)
            self.assertEqual(status, 200)
            self.assertNotIn("input_counts", json.loads(raw))
            counts.assert_not_called()
            status, raw, _ = self.request("GET", url + "&inputs=1")
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(raw)["input_counts"], {"key_down": 3})
            counts.assert_called_once_with("2026-09-15", "2026-09-15")
        self.assertEqual(self.request("GET", url + "&inputs=invalid")[0], 400)

    def test_newest_events_keep_details_and_paginate_without_duplicates(self):
        at = midnight(date(2026, 9, 15))
        self.tracker.add_events([InputEvent(at+n, at+n, "key_down", 1, 0, 65, 30, "A", flags=0) for n in range(503)])
        url = "/api/events?start=2026-09-15&end=2026-09-15&order=desc"
        _, body, _ = self.request("GET", url)
        first = json.loads(body)
        self.assertEqual(first["items"][0]["vk_code"], 65)
        self.assertEqual(first["items"][0]["key_name"], "A")
        _, body, _ = self.request("GET", url + f'&after={first["next_after"]}')
        second = json.loads(body)
        self.assertEqual([r["id"] for r in first["items"] + second["items"]], list(range(503, 0, -1)))
        self.assertIsNone(second["next_after"])
        self.assertEqual(self.request("GET", url.replace("desc", "invalid"))[0], 400)


if __name__ == "__main__":
    unittest.main()
