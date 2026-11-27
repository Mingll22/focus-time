import tempfile
import unittest
import threading
from datetime import date, timedelta
from pathlib import Path

from focus.tracker import Tracker, midnight


class ActivityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.tracker = Tracker(Path(self.temp.name) / "activity.sqlite3")
        self.day = date(2026, 9, 15)
        self.begin = midnight(self.day)

    def tearDown(self):
        self.tracker.close()
        self.temp.cleanup()

    def test_counts_boundaries_and_partial_minute(self):
        events = [(-1, "key_down", 99), (0, "key_down", 2),
                  (59.9, "mouse_left_down", 3), (60, "mouse_wheel", 4),
                  (70, "mouse_wheel_horizontal", 2), (90, "key_up", 88),
                  (90, "mouse_left_up", 88), (90, "mouse_move", 88),
                  (181, "key_down", 99)]
        self.tracker.add_events([(self.begin+t, self.begin+t, kind, n, 0) for t, kind, n in events])
        result = self.tracker.activity(str(self.day), str(self.day), self.begin + 181)
        self.assertEqual(result["bucket_seconds"], 60)
        self.assertEqual([p["count"] for p in result["points"]], [5, 6, 0, 0])
        self.assertEqual(result["total_count"], 11)
        self.assertEqual(result["points"][0]["start"], self.begin)
        self.assertEqual(result["points"][-1]["end"], self.begin + 181)

    def test_dynamic_grouping_and_bounded_results(self):
        for days, seconds in ((1, 60), (3, 300), (7, 900), (30, 3600),
                              (31, 3600), (32, 21600), (90, 21600), (91, 86400), (366, 86400)):
            with self.subTest(days=days):
                first = self.day - timedelta(days=days-1)
                result = self.tracker.activity(str(first), str(self.day), self.begin+86400)
                self.assertEqual(result["bucket_seconds"], seconds)
                self.assertEqual(len(result["points"]), days*86400//seconds)
                self.assertLessEqual(len(result["points"]), 1440)
                self.assertEqual(result["total_count"], 0)

    def test_beijing_midnight_and_exclusive_end(self):
        self.tracker.add_events([(self.begin+t, self.begin+t, "key_down", 1, 0)
                                 for t in (-1, 0, 86399, 86400)])
        result = self.tracker.activity(str(self.day), str(self.day), self.begin+90000)
        self.assertEqual(result["total_count"], 2)
        self.assertEqual(result["points"][0]["count"], 1)
        self.assertEqual(result["points"][-1]["count"], 1)

    def test_invalid_and_future_ranges(self):
        for start, end in (("bad", str(self.day)), ("2026-09-16", "2026-09-15"),
                           ("2026-09-15", "2026-09-16"), ("2020-01-01", "2026-09-15")):
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                self.tracker.activity(start, end, self.begin+3600)

    def test_exact_midnight_has_no_future_bucket(self):
        result = self.tracker.activity(str(self.day), str(self.day), self.begin)
        self.assertEqual(result["points"], [])

    def test_event_readers_do_not_wait_for_collector_lock(self):
        self.tracker.add_events([(self.begin, self.begin, "key_down", 2, 0)])
        completed = threading.Event()
        results = []
        def read():
            try:
                results.append(self.tracker.event_summary(str(self.day), str(self.day)))
                results.append(self.tracker.activity(str(self.day), str(self.day), self.begin+60))
            finally:
                completed.set()
        with self.tracker.lock:
            worker = threading.Thread(target=read)
            worker.start()
            independent = completed.wait(1)
        worker.join(3)
        self.assertTrue(independent, "Event aggregation should use an independent WAL reader")
        self.assertEqual(results[0], {"key_down": 2})
        self.assertEqual(results[1]["total_count"], 2)
