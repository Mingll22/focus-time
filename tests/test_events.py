import unittest
import tempfile
import threading
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

from focus.events import InputEvent, InputEvents, keyboard_details, mouse_details
from focus.server import Collector
from focus.tracker import Tracker, midnight


def event_details(**details):
    return lambda: (0, details)


class EventSummaryTests(unittest.TestCase):
    def test_event_summary_does_not_wait_for_collector_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            tracker = Tracker(Path(directory) / "test.sqlite3")
            try:
                day = date(2026, 9, 15)
                at = midnight(day)
                tracker.add_events([(at, at, "key_down", 2, 0)])
                completed = threading.Event()
                results = []

                def read():
                    try:
                        results.append(tracker.event_summary(str(day), str(day)))
                    finally:
                        completed.set()

                with tracker.lock:
                    worker = threading.Thread(target=read)
                    worker.start()
                    independent = completed.wait(1)
                worker.join(3)
                self.assertTrue(independent, "Event aggregation should use an independent WAL reader")
                self.assertEqual(results, [{"key_down": 2}])
            finally:
                tracker.close()


class InputEventTests(unittest.TestCase):
    def test_keyboard_identity_preserves_raw_codes_and_flags(self):
        self.assertEqual(keyboard_details(0x41, 30, 0x90),
                         dict(vk_code=65, scan_code=30, key_name="A", flags=0x90))
        self.assertEqual(keyboard_details(0x0D, 28, 1)["key_name"], "Numpad Enter")
        self.assertEqual(keyboard_details(0x11, 29, 1)["key_name"], "右 Ctrl")
        self.assertEqual(keyboard_details(0xA0, 42, 0)["key_name"], "左 Shift")
        self.assertEqual(keyboard_details(0x87, 118, 0)["key_name"], "F24")
        self.assertEqual(keyboard_details(0xFE, 0, 0)["key_name"], "VK_0xFE")

    def test_mouse_side_buttons_and_signed_wheel(self):
        self.assertEqual(mouse_details(0x20B, 1 << 16, 0)["mouse_button"], "x1")
        self.assertEqual(mouse_details(0x20C, 2 << 16, 1)["mouse_button"], "x2")
        self.assertEqual(mouse_details(0x204, 0, 0)["mouse_button"], "right")
        self.assertEqual(mouse_details(0x20A, ((-120) & 0xFFFF) << 16, 0)["wheel_delta"], -120)
        self.assertEqual(mouse_details(0x20E, 30 << 16, 0)["wheel_delta"], 30)

    def test_queue_keeps_key_edges_and_discards_moves(self):
        source = InputEvents()
        with patch("focus.events.time.time", side_effect=[10, 10.01, 10.02, 10.1, 10.4]):
            source._emit("key_down", event_details(**keyboard_details(65, 30, 0)))
            source._emit("key_up", event_details(**keyboard_details(65, 30, 128)))
            for _ in range(3):
                source._emit("mouse_move", event_details())
        rows = [InputEvent(*r) for r in source.drain()]
        self.assertEqual([r.kind for r in rows], ["key_down", "key_up"])
        self.assertEqual([r.count for r in rows], [1, 1])
        self.assertEqual(rows[1].key_name, "A")
        self.assertEqual(rows[1].flags, 128)
        self.assertEqual(source.drain(), [])

    def test_moves_do_not_start_or_refresh_idle_clock(self):
        source = InputEvents()
        source._emit("mouse_move", event_details())
        self.assertIsNone(source.idle_seconds())
        with patch("focus.events.time.monotonic", return_value=10):
            source._emit("key_down", event_details())
        with patch("focus.events.time.monotonic", return_value=310):
            source._emit("mouse_move", event_details())
            self.assertEqual(source.idle_seconds(), 300)
            source._emit("mouse_wheel", event_details(wheel_delta=120))
            self.assertEqual(source.idle_seconds(), 0)
        with patch("focus.events.time.monotonic", return_value=312):
            source._emit("mouse_left_down", event_details(mouse_button="left"))
            self.assertEqual(source.idle_seconds(), 0)

    def test_collector_ignores_continuous_moves_and_recovers_on_button(self):
        with tempfile.TemporaryDirectory() as directory:
            tracker = Tracker(Path(directory) / "test.sqlite3")
            try:
                with patch("focus.server.WindowsActivity") as native:
                    native.return_value.read_locked.return_value = False
                    collector = Collector(tracker)
                with patch.object(collector.events.thread, "is_alive", return_value=True):
                    def tick(second, event=None):
                        with patch("focus.events.time.monotonic", return_value=second), \
                                patch("focus.events.time.time", return_value=1800000000 + second):
                            if event:
                                collector.events._emit(event, event_details())
                            collector.sample()
                    tick(0, "mouse_move")
                    self.assertEqual(tracker.state, "away")
                    tick(2, "key_down")
                    self.assertEqual(tracker.state, "active")
                    for second in range(4, 303, 2):
                        tick(second, "mouse_move")
                    self.assertEqual(tracker.state, "away")
                    self.assertEqual(tracker.idle, 300)
                    self.assertEqual(tracker.db.execute("SELECT COUNT(*) FROM input_events WHERE kind='mouse_move'").fetchone()[0], 0)
                    tick(304, "mouse_left_down")
                    tick(306)
                    self.assertEqual(tracker.state, "active")
                    self.assertEqual(tracker.status(1800000306)["session_seconds"], 2)
                    self.assertEqual(tracker.db.execute("SELECT algorithm FROM observations ORDER BY id DESC LIMIT 1").fetchone()[0],
                                     "grace-backdate-keys-buttons-wheel-v2")
            finally:
                tracker.close()

    def test_collector_pause_preserves_prior_input_and_skips_details_until_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            tracker = Tracker(Path(directory) / "test.sqlite3")
            try:
                with patch("focus.server.WindowsActivity") as native:
                    native.return_value.read_locked.return_value = False
                    collector = Collector(tracker)
                base = 1800000000
                paused_details = Mock(return_value=(0, keyboard_details(90, 44, 0)))
                with patch.object(collector.events.thread, "is_alive", return_value=True), \
                        patch("focus.server.time.time", return_value=base) as wall, \
                        patch("focus.server.time.monotonic", return_value=0) as mono:
                    collector.events._emit("key_down", event_details(vk_code=65))
                    collector.sample()
                    wall.return_value, mono.return_value = base + 2, 2
                    collector.events._emit("key_up", event_details(vk_code=65))
                    paused = collector.pause(True)
                    self.assertEqual((paused["session_started_at"], paused["session_seconds"]), (base, 2))
                    wall.return_value, mono.return_value = base + 4, 4
                    collector.events._emit("key_down", paused_details)
                    self.assertEqual(collector.events.idle_seconds(), 0)
                    self.assertEqual(collector.events.drain(), [])
                    paused_details.assert_not_called()
                    collector.sample()
                    wall.return_value, mono.return_value = base + 6, 6
                    resumed = collector.pause(False)
                    self.assertEqual((resumed["session_started_at"], resumed["session_seconds"]), (base, 2))
                    wall.return_value, mono.return_value = base + 8, 8
                    collector.events._emit("key_down", event_details(vk_code=66))
                    collector.sample()
                self.assertEqual(tracker.status(base + 8)["session_seconds"], 4)
                self.assertEqual([tuple(row) for row in tracker.db.execute(
                    "SELECT kind, vk_code FROM input_events ORDER BY id"
                )], [("key_down", 65), ("key_up", 65), ("key_down", 66)])
            finally:
                tracker.close()
