import gzip
import json
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

from focus.manage import export, replay
from focus.events import InputEvent
from focus.tracker import INPUT_IDLE_ALGORITHM, Tracker, midnight


class TrackingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "focus.sqlite3"
        self.tracker = Tracker(self.path)
        self.base = midnight(date(2026, 9, 15)) + 9 * 3600

    def tearDown(self):
        self.tracker.close()
        self.tmp.cleanup()

    def tick(self, seconds, idle=0, **kwargs):
        self.tracker.sample(self.base + seconds, seconds, idle, run_id="test", **kwargs)

    def active(self):
        return sum(r["end"] - r["start"] for r in self.tracker.rows(self.base - 86400, self.base + 86400)
                   if r["kind"] == "active")

    def test_short_break_is_kept(self):
        for second in range(0, 121, 2):
            self.tick(second, second)
        self.tick(122, 0)
        self.assertEqual(self.active(), 122)

    def test_live_day_does_not_label_sampling_delay_as_offline(self):
        self.tick(0)
        self.tick(2)
        live = self.tracker.day("2026-09-15", self.base + 3)
        self.assertEqual(live["intervals"][-1]["kind"], "active")
        self.assertEqual(live["intervals"][-1]["end"], self.base + 2)
        stale = self.tracker.day("2026-09-15", self.base + 13)
        self.assertEqual(stale["intervals"][-1]["kind"], "offline")
        self.assertEqual(stale["intervals"][-1]["start"], self.base + 2)

    def test_long_break_removes_entire_idle_tail(self):
        for second in range(0, 321, 2):
            self.tick(second, max(0, second - 20))
        self.assertEqual(self.active(), 20)
        self.assertEqual(self.tracker.state, "away")
        self.tick(322, 0)
        self.tick(324, 0)
        self.assertEqual(self.active(), 22)

    def test_threshold_boundary(self):
        for second in range(0, 300, 2):
            self.tick(second, second)
        self.assertEqual(self.active(), 298)
        self.tick(300, 300)
        self.assertEqual(self.active(), 0)

    def test_lock_and_pause(self):
        self.tick(0)
        self.tick(2)
        self.tick(4, locked=True)
        self.tick(6, locked=True)
        self.tracker.set_paused(True)
        self.tick(8)
        self.tick(10)
        self.assertEqual(self.active(), 4)
        self.assertEqual(self.tracker.state, "paused")

    def test_short_pause_keeps_live_session_and_splits_timeline(self):
        self.tick(0)
        self.tick(2)
        self.tracker.set_paused(True)
        self.tick(4)
        self.tick(10)
        paused = self.tracker.status(self.base + 10)
        self.assertEqual((paused["state"], paused["state_since"]), ("paused", self.base + 4))
        self.assertEqual((paused["session_started_at"], paused["session_seconds"]), (self.base, 4))

        self.tracker.set_paused(False)
        self.tick(12)
        self.tick(18)
        resumed = self.tracker.status(self.base + 18)
        self.assertEqual((resumed["state"], resumed["state_since"]), ("active", self.base + 12))
        self.assertEqual((resumed["session_started_at"], resumed["session_seconds"]), (self.base, 10))
        self.assertEqual(self.tracker.day("2026-09-15", self.base + 18)["intervals"][-3:], [
            {"kind": "active", "start": self.base, "end": self.base + 4},
            {"kind": "paused", "start": self.base + 4, "end": self.base + 12},
            {"kind": "active", "start": self.base + 12, "end": self.base + 18},
        ])
        report = self.tracker.report("2026-09-15", "2026-09-15")["days"][0]
        self.assertEqual((report["active_seconds"], report["sessions"], report["longest_seconds"]), (10, 2, 6))

    def test_pause_at_idle_limit_starts_new_session_even_with_input(self):
        self.tracker.configure({"idle_minutes": 1})
        self.tick(0)
        self.tick(2)
        self.tracker.set_paused(True)
        for second in range(4, 65, 2):
            self.tick(second)
        paused = self.tracker.status(self.base + 64)
        self.assertEqual((paused["session_started_at"], paused["session_seconds"]), (self.base, 4))
        self.tracker.set_paused(False)
        self.tick(64)
        self.tick(66)
        resumed = self.tracker.status(self.base + 66)
        self.assertEqual((resumed["session_started_at"], resumed["session_seconds"]), (self.base + 64, 2))

    def test_interrupted_observations_break_pause_continuity(self):
        for index, interrupted in enumerate(({"locked": True}, {"error": "probe unavailable"},
                                             {"idle": 300}, {})):
            with self.subTest(interrupted=interrupted):
                start = 100 * index
                self.tick(start)
                self.tick(start + 2)
                self.tracker.set_paused(True)
                self.tick(start + 4)
                interrupted_at = start + (16 if not interrupted else 6)
                self.tick(interrupted_at, **interrupted)
                self.tracker.set_paused(False)
                self.tick(interrupted_at + 2)
                resumed = self.tracker.status(self.base + interrupted_at + 2)
                self.assertEqual(resumed["state"], "active")
                self.assertEqual(resumed["session_started_at"], self.base + interrupted_at + 2)
                self.assertEqual(resumed["session_seconds"], 0)

    def test_restart_keeps_pause_setting_and_drops_live_session(self):
        self.tick(0)
        self.tick(2)
        self.tracker.set_paused(True)
        self.tick(4)
        self.tracker.close()
        self.tracker = Tracker(self.path)
        self.tick(6)
        paused = self.tracker.status(self.base + 6)
        self.assertEqual(paused["state"], "paused")
        self.assertIsNone(paused["session_started_at"])
        self.tracker.set_paused(False)
        self.tick(8)
        self.assertEqual(self.tracker.status(self.base + 8)["session_started_at"], self.base + 8)

    def test_suspend_not_counted(self):
        self.tick(0)
        self.tick(2)
        self.tick(3600)
        self.tick(3602)
        self.assertEqual(self.active(), 4)

    def test_restart_not_counted(self):
        self.tick(0)
        self.tick(2)
        self.tracker.close()
        self.tracker = Tracker(self.path)
        self.tick(4000)
        self.tick(4002)
        self.assertEqual(self.active(), 4)

    def test_short_restart_rejoins_historical_timeline_and_report_across_midnight(self):
        day = midnight(date(2026, 9, 16))
        self.base = day - 20
        self.tick(0, algorithm=INPUT_IDLE_ALGORITHM)
        self.tick(10, idle=10, algorithm=INPUT_IDLE_ALGORITHM)
        self.tracker.close()
        self.tracker = Tracker(self.path)

        self.tracker.sample(day - 4, 16, 300, run_id="restarted", algorithm=INPUT_IDLE_ALGORITHM)
        self.tracker.sample(day - 2, 18, 300, run_id="restarted", algorithm=INPUT_IDLE_ALGORITHM)
        self.assertEqual(self.tracker.day("2026-09-15", day - 1)["intervals"][-1]["kind"], "away")
        self.tracker.sample(day + 2, 22, 300, run_id="restarted", algorithm=INPUT_IDLE_ALGORITHM)
        self.tracker.sample(day + 4, 24, 1, run_id="restarted", algorithm=INPUT_IDLE_ALGORITHM)
        self.tracker.sample(day + 6, 26, 3, run_id="restarted", algorithm=INPUT_IDLE_ALGORITHM)

        for value, start, end in (("2026-09-15", day - 20, day), ("2026-09-16", day, day + 6)):
            with self.subTest(date=value):
                items = self.tracker.day(value, day + 6)["intervals"]
                self.assertEqual(items[-1], {"kind": "active", "start": start, "end": end})
                summary = self.tracker.report(value, value)["days"][0]
                self.assertEqual((summary["active_seconds"], summary["sessions"]), (end - start, 1))
        self.assertEqual(self.tracker.report("2026-09-15", "2026-09-16")["longest_seconds"], 26)
        self.assertEqual(self.tracker.db.execute("SELECT COUNT(*) FROM intervals").fetchone()[0], 3)

    def test_replay_short_restart_uses_override_without_rewriting_observations(self):
        self.tick(0, algorithm=INPUT_IDLE_ALGORITHM)
        for second in range(2, 45, 2):
            self.tick(second, idle=second, algorithm=INPUT_IDLE_ALGORITHM)
        self.tracker.begin_run()
        self.tracker.sample(self.base + 50, 50, 300, run_id="restarted", algorithm=INPUT_IDLE_ALGORITHM)
        self.tracker.sample(self.base + 52, 52, 300, run_id="restarted", algorithm=INPUT_IDLE_ALGORITHM)
        self.tracker.sample(self.base + 62, 62, run_id="restarted", algorithm=INPUT_IDLE_ALGORITHM)
        self.tracker.sample(self.base + 64, 64, 2, run_id="restarted", algorithm=INPUT_IDLE_ALGORITHM)
        for minutes, seconds in ((1, 46), (10, 64)):
            with self.subTest(minutes=minutes):
                output = self.path.with_name(f"replay-{minutes}.sqlite3")
                replay(self.path, output, minutes)
                rebuilt = Tracker(output)
                try:
                    self.assertEqual(rebuilt.report("2026-09-15", "2026-09-15")["total_seconds"], seconds)
                    self.assertEqual(rebuilt.db.execute(
                        "SELECT idle FROM observations WHERE at=?", (self.base + 50,)).fetchone()[0], 300)
                finally:
                    rebuilt.close()

    def test_restart_at_threshold_from_last_input_keeps_break(self):
        self.tick(0, algorithm=INPUT_IDLE_ALGORITHM)
        self.tick(2, algorithm=INPUT_IDLE_ALGORITHM)
        for second in range(4, 299, 2):
            self.tick(second, idle=second - 2, algorithm=INPUT_IDLE_ALGORITHM)
        self.tracker.begin_run()
        self.tracker.sample(self.base + 300, 300, 300, run_id="restarted", algorithm=INPUT_IDLE_ALGORITHM)
        self.tracker.sample(self.base + 302, 302, run_id="restarted", algorithm=INPUT_IDLE_ALGORITHM)
        self.tracker.sample(self.base + 304, 304, 2, run_id="restarted", algorithm=INPUT_IDLE_ALGORITHM)
        rows = self.tracker.rows(self.base, self.base + 305)
        self.assertEqual([r["kind"] for r in rows], ["active", "away", "active"])
        self.assertEqual(rows[0]["end"], self.base + 298)

    def test_only_qualified_restart_bridges_an_unobserved_gap(self):
        cases = (
            ("new run", "restarted", 20, 5, {}, INPUT_IDLE_ALGORITHM, True),
            ("same run", "test", 20, 5, {}, INPUT_IDLE_ALGORITHM, False),
            ("clock mismatch", "restarted", 5, 5, {}, INPUT_IDLE_ALGORITHM, False),
            ("locked", "restarted", 20, 300, {"locked": True}, INPUT_IDLE_ALGORITHM, False),
            ("paused", "restarted", 20, 300, {}, INPUT_IDLE_ALGORITHM, False),
            ("sampling error", "restarted", 20, 300, {"error": "probe unavailable"}, INPUT_IDLE_ALGORITHM, False),
            ("old algorithm", "restarted", 20, 300, {}, "grace-backdate-v1", False),
        )
        for name, run_id, mono, idle, flags, algorithm, expected in cases:
            with self.subTest(case=name):
                with self.tracker.db:
                    self.tracker.db.execute("DELETE FROM intervals")
                    self.tracker.db.execute("DELETE FROM observations")
                self.tracker.begin_run()
                self.tracker.floor = None
                self.tick(0, algorithm=INPUT_IDLE_ALGORITHM)
                self.tick(2, idle=2, algorithm=INPUT_IDLE_ALGORITHM)
                self.tracker.begin_run()
                self.tracker.set_paused(name == "paused")
                self.tracker.sample(self.base + 20, mono, idle, run_id=run_id, algorithm=algorithm, **flags)
                self.tracker.set_paused(False)
                for seconds in (22, 24):
                    self.tracker.sample(self.base + seconds, mono + seconds - 20, run_id=run_id, algorithm=algorithm)
                rows = self.tracker.rows(self.base, self.base + 25)
                self.assertEqual(len(rows) == 1, expected)
                self.assertEqual(rows[0]["end"], self.base + (24 if expected else 2))

    def test_midnight_split_and_average_excludes_zero_days(self):
        self.base = midnight(date(2026, 9, 16)) - 4
        for sec in range(0, 9, 2):
            self.tick(sec)
        report = self.tracker.report("2026-09-15", "2026-09-17")
        self.assertEqual([d["active_seconds"] for d in report["days"]], [4, 4, 0])
        self.assertEqual(report["active_day_average_seconds"], 4)
        self.assertEqual(report["average_seconds"], 4)
        self.assertEqual(report["longest_seconds"], 8)
        self.assertEqual(report["hour_average_seconds"][0], 4)
        self.assertEqual(report["hour_average_seconds"][23], 4)

    def test_hourly_average_uses_dates_with_focus_in_each_hour(self):
        begin = midnight(date(2026, 9, 15))
        intervals = [
            (0, 9, 0, 10, "active"),
            (0, 9, 20, 10, "active"),
            (0, 10, 15, 30, "active"),
            (1, 9, 0, 40, "active"),
            (1, 10, 0, 30, "away"),
            (2, 10, 0, 60, "active"),
        ]
        with self.tracker.db:
            for day, hour, minute, duration, kind in intervals:
                start = begin + day * 86400 + hour * 3600 + minute * 60
                self.tracker.db.execute("INSERT INTO intervals(start,end,kind) VALUES (?,?,?)",
                                        (start, start + duration * 60, kind))
        report = self.tracker.report("2026-09-15", "2026-09-18")
        self.assertEqual(report["active_days"], 3)
        self.assertEqual(report["hours"][9:11], [3600, 5400])
        self.assertEqual(report["hour_average_seconds"], [0]*9 + [1800, 2700] + [0]*13)
        single = self.tracker.report("2026-09-15", "2026-09-15")
        self.assertEqual(single["hour_average_seconds"], single["hours"])

    def test_average_is_zero_when_no_days_have_focus_time(self):
        report = self.tracker.report("2026-09-15", "2026-09-17")
        self.assertEqual(report["active_days"], 0)
        self.assertEqual(report["average_seconds"], 0)
        self.assertEqual(report["active_day_average_seconds"], 0)
        self.assertEqual(report["hour_average_seconds"], [0]*24)

    def test_error_does_not_count_as_active(self):
        self.tick(0, error="probe unavailable")
        self.tick(2, error="probe unavailable")
        self.assertEqual(self.active(), 0)
        self.assertEqual(self.tracker.status(self.base + 2)["error"], "probe unavailable")

    def test_clock_backwards_never_overlaps(self):
        self.tick(0)
        self.tick(2)
        self.tick(-10)
        self.tick(4)
        rows = self.tracker.rows(self.base - 100, self.base + 100)
        self.assertTrue(all(r["end"] >= r["start"] for r in rows))
        self.assertTrue(all(a["end"] <= b["start"] for a, b in zip(rows, rows[1:])))

    def test_settings_are_persisted_and_validated(self):
        for changes in ({"idle_minutes": 0}, {"idle_minutes": True}, {"foo": 1}):
            with self.assertRaises(ValueError):
                self.tracker.configure(changes)
        self.tracker.configure({"idle_minutes": 10})
        self.tracker.close()
        self.tracker = Tracker(self.path)
        self.assertEqual(self.tracker.settings["idle_minutes"], 10)

    def test_raw_logs_replay_with_different_threshold(self):
        for second in range(0, 401, 2):
            self.tick(second, max(0, second - 20))
        self.assertEqual(self.active(), 20)
        path = Path(self.tmp.name) / "replayed.sqlite3"
        self.assertEqual(replay(self.path, path, 10), 201)
        rebuilt = Tracker(path)
        try:
            self.assertEqual(rebuilt.report("2026-09-15", "2026-09-15")["total_seconds"], 400)
        finally:
            rebuilt.close()
        self.assertEqual(self.active(), 20)

    def test_replay_preserves_original_rules_and_run_gaps(self):
        self.tick(0)
        self.tick(2)
        self.tracker.configure({"idle_minutes": 10})
        self.tick(4)
        self.tracker.begin_run()
        self.tracker.sample(self.base + 100, 0, run_id="next-run")
        self.tracker.sample(self.base + 102, 2, run_id="next-run")
        path = Path(self.tmp.name) / "original-rules.sqlite3"
        replay(self.path, path)
        rebuilt = Tracker(path)
        try:
            self.assertEqual(rebuilt.report("2026-09-15", "2026-09-15")["total_seconds"], self.active())
        finally:
            rebuilt.close()

    def test_export_and_replay_preserve_key_identifiers(self):
        self.tick(0)
        self.tracker.add_events([InputEvent(self.base, self.base, "key_down", 1, 0, 65, 30, "A", flags=0)])
        out = Path(self.tmp.name) / "exports" / "events.jsonl.gz"
        counts = export(self.path, out)
        with gzip.open(out, "rt", encoding="utf-8") as stream:
            rows = [json.loads(line) for line in stream]
        self.assertEqual(rows[-1]["type"], "complete")
        self.assertEqual(counts["input_events"], 1)
        self.assertTrue(rows[0]["contains_key_identifiers"])
        self.assertFalse(rows[0]["contains_decoded_text"])
        event = next(row["data"] for row in rows if row["type"] == "input_events")
        self.assertEqual(event["vk_code"], 65)
        self.assertEqual(event["key_name"], "A")
        rebuilt = Path(self.tmp.name) / "replayed.sqlite3"
        replay(self.path, rebuilt)
        with sqlite3.connect(rebuilt) as db:
            self.assertEqual(db.execute("SELECT vk_code,scan_code,key_name,flags FROM input_events").fetchone(),
                             (65, 30, "A", 0))
        with self.assertRaises(ValueError):
            export(self.path, out)

    def test_existing_event_database_gets_nullable_detail_columns(self):
        legacy = Path(self.tmp.name) / "legacy.sqlite3"
        with sqlite3.connect(legacy) as db:
            db.execute("CREATE TABLE input_events (id INTEGER PRIMARY KEY, start REAL, end REAL, kind TEXT, count INTEGER, injected INTEGER)")
            db.execute("INSERT INTO input_events VALUES (1,1,1,'key_down',1,0)")
        migrated = Tracker(legacy)
        try:
            old = migrated.db.execute("SELECT * FROM input_events").fetchone()
            self.assertEqual(old["id"], 1)
            self.assertIsNone(old["vk_code"])
            migrated.add_events([InputEvent(2, 2, "mouse_extra_down", 1, 0, mouse_button="x2", flags=0)])
        finally:
            migrated.close()
        reopened = Tracker(legacy)
        try:
            self.assertEqual(reopened.db.execute("SELECT COUNT(*) FROM input_events").fetchone()[0], 2)
            self.assertEqual(reopened.db.execute("SELECT mouse_button FROM input_events WHERE id=2").fetchone()[0], "x2")
        finally:
            reopened.close()


if __name__ == "__main__":
    unittest.main()
