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
        self.tracker.add_events([(at + n, at + n, "key_down", 1, 0) for n in range(300)])
        cursor = 0
        url = "/api/events?start=2026-09-15&end=2026-09-15"
        for offset in (0, 100, 200):
            status, raw, _ = self.request("GET", f"{url}&after={cursor}")
            self.assertEqual(status, 200)
            result = json.loads(raw)
            self.assertEqual([r["id"] for r in result["items"]], list(range(offset + 1, offset + 101)))
            cursor = result["next_after"]
            self.assertEqual(cursor, None if offset == 200 else offset + 100)

    def test_activity_events_limit_and_filter_before_projection(self):
        at = midnight(date(2026, 9, 15))
        self.tracker.add_events([
            InputEvent(at + 100 + n // 2, at + 100 + n // 2, "key_down", n + 1, 0, 65, 30, "A", flags=0)
            for n in range(105)
        ] + [
            InputEvent(at + 200 + n // 2, at + 200 + n // 2, "mouse_wheel", n + 1, 1, wheel_delta=-120)
            for n in range(110)
        ] + [
            InputEvent(at + 10, at + 10, "key_down", 1, 0),  # Later insertion with an earlier timestamp.
            InputEvent(at + 86400, at + 86400, "key_down", 1, 0),  # Outside the selected date.
        ])
        url = "/api/events?start=2026-09-15&end=2026-09-15&view=activity"
        for category, newest in (("all", 110), ("mouse", 110), ("keyboard", 105)):
            with self.subTest(category=category):
                status, body, _ = self.request("GET", f"{url}&category={category}")
                self.assertEqual(status, 200)
                result = json.loads(body)
                self.assertEqual([r["count"] for r in result["items"]], list(range(newest, newest - 100, -1)))
                self.assertEqual(set(result), {"items"})
                first = result["items"][0]
                self.assertNotIn("end", first)
                self.assertNotIn("id", first)
                if category == "keyboard":
                    self.assertEqual((first["key_name"], first["vk_code"], first["scan_code"], first["flags"]),
                                     ("A", 65, 30, 0))
                else:
                    self.assertEqual((first["wheel_delta"], first["injected"]), (-120, 1))
        self.assertEqual(self.request("GET", url + "&category=invalid")[0], 400)
        self.assertEqual(self.request("GET", url + "&after=105")[0], 400)

    def test_input_summary_reads_only_displayed_kinds_over_the_whole_range(self):
        at = midnight(date(2026, 9, 15))
        self.tracker.add_events([(at + n, at + n, "key_down", 2, 0) for n in range(120)] + [
            (at, at, "key_up", 7, 0), (at, at, "mouse_move", 11, 0),
            (at, at, "mouse_extra_down", 3, 0), (at, at, "mouse_wheel_horizontal", 5, 0),
            (at + 86400, at + 86400, "key_down", 13, 0),
        ])
        url = "/api/input-summary?start=2026-09-15&end=2026-09-15"
        with patch.object(self.tracker, "report") as report:
            status, body, _ = self.request("GET", url)
        report.assert_not_called()
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"keyboard": 240, "clicks": 3, "wheel": 5})
        status, body, _ = self.request("GET", url.replace("2026-09-15", "2026-09-17"))
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"keyboard": 0, "clicks": 0, "wheel": 0})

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
        self.tracker.add_events([InputEvent(at+n, at+n, "key_down", 1, 0, 65, 30, "A", flags=0) for n in range(103)])
        url = "/api/events?start=2026-09-15&end=2026-09-15&order=desc"
        _, body, _ = self.request("GET", url)
        first = json.loads(body)
        self.assertEqual(len(first["items"]), 100)
        self.assertEqual(first["items"][0]["vk_code"], 65)
        self.assertEqual(first["items"][0]["key_name"], "A")
        _, body, _ = self.request("GET", url + f'&after={first["next_after"]}')
        second = json.loads(body)
        self.assertEqual([r["id"] for r in first["items"] + second["items"]], list(range(103, 0, -1)))
        self.assertIsNone(second["next_after"])
        self.assertEqual(self.request("GET", url.replace("desc", "invalid"))[0], 400)


if __name__ == "__main__":
    unittest.main()
