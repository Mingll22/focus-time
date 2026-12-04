import json
import sqlite3
import threading
from contextlib import closing
from datetime import date, datetime, time as daytime, timedelta, timezone
from pathlib import Path
from .events import InputEvent

TZ = timezone(timedelta(hours=8), "Asia/Shanghai")
DEFAULTS = {"idle_minutes": 5, "daily_goal_minutes": 240, "paused": False}
INPUT_IDLE_ALGORITHM = "grace-backdate-keys-buttons-wheel-v2"
SAMPLE_GAP_SECONDS = 10
CLOCK_TOLERANCE_SECONDS = 5
MAX_IDLE_SECONDS = 60 * 60
KINDS = ("active", "away", "locked", "paused", "offline", "unknown")
EVENT_PAGE_SIZE = 100


def midnight(day):
    return datetime.combine(day, daytime(), TZ).timestamp()


def parse_range(start, end):
    start, end = date.fromisoformat(start), date.fromisoformat(end)
    if end < start or (end - start).days > 365:
        raise ValueError("日期范围须为 1–366 天")
    return start, end


class Tracker:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = Path(path).resolve()
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS intervals (
                id INTEGER PRIMARY KEY, start REAL NOT NULL, end REAL NOT NULL,
                kind TEXT NOT NULL CHECK(kind IN ('active','away','locked','paused','offline','unknown')),
                CHECK(end >= start));
            CREATE INDEX IF NOT EXISTS intervals_end ON intervals(end);
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS observations (
                id INTEGER PRIMARY KEY, at REAL NOT NULL, mono REAL NOT NULL, idle REAL NOT NULL,
                locked INTEGER NOT NULL, error TEXT, paused INTEGER NOT NULL,
                idle_minutes INTEGER NOT NULL, run_id TEXT NOT NULL, algorithm TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS observations_at ON observations(at);
            CREATE TABLE IF NOT EXISTS input_events (
                id INTEGER PRIMARY KEY, start REAL NOT NULL, end REAL NOT NULL,
                kind TEXT NOT NULL, count INTEGER NOT NULL, injected INTEGER NOT NULL);
            CREATE INDEX IF NOT EXISTS input_events_start ON input_events(start);
        """)
        # Add nullable detail columns without rewriting or guessing old events.
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(input_events)")}
        with self.db:
            for name, kind in (("vk_code", "INTEGER"), ("scan_code", "INTEGER"), ("key_name", "TEXT"),
                               ("mouse_button", "TEXT"), ("wheel_delta", "INTEGER"), ("flags", "INTEGER")):
                if name not in columns:
                    self.db.execute(f"ALTER TABLE input_events ADD COLUMN {name} {kind}")
        self.settings = dict(DEFAULTS)
        self.settings.update({row[0]: json.loads(row[1]) for row in self.db.execute("SELECT * FROM settings")})
        self.replay_idle_override = self.settings.pop("_replay_idle_override", None)
        self.begin_run()
        self.idle = 0
        self.error = None
        self.floor = self.db.execute("SELECT MAX(end) FROM intervals").fetchone()[0]

    def _begin(self, kind, start, end):
        row = self.db.execute("INSERT INTO intervals(start,end,kind) VALUES (?,?,?)", (start, end, kind))
        self.current_id, self.current_start, self.state = row.lastrowid, start, kind

    def _update_session(self, previous, observed, now, mono, idle_limit):
        # The live session can span separate active intervals with a short pause between them.
        if self.state == "paused":
            if previous == "active":
                self.session_seconds += now - self.last
                self.pause_started_mono = mono
            if observed != "active":
                self.pause_started_mono = None
            return
        if self.state == "active":
            if previous == "active":
                self.session_seconds += now - self.last
            elif (previous != "paused" or self.pause_started_mono is None
                  or mono - self.pause_started_mono >= idle_limit):
                self.session_started_at = self.current_start
                self.session_seconds = now - self.current_start
        else:
            self.session_started_at = None
            self.session_seconds = 0
        self.pause_started_mono = None

    def sample(self, now, mono, idle=0, locked=False, error=None, run_id=None, algorithm="grace-backdate-v1"):
        with self.lock, self.db:
            if run_id is not None:
                self.db.execute("INSERT INTO observations(at,mono,idle,locked,error,paused,idle_minutes,run_id,algorithm) VALUES (?,?,?,?,?,?,?,?,?)",
                                (now, mono, idle, locked, error, self.settings["paused"],
                                 self.settings["idle_minutes"], run_id, algorithm))
            self.error = error
            self.idle = max(0, idle)
            if self.floor is not None and now < self.floor:
                self.error = "系统时间早于已有记录，等待时钟恢复后继续采集"
                self.state = "unknown"
                self.pause_started_mono = None
                return
            idle_limit = self.settings["idle_minutes"] * 60
            observed = "unknown" if error else "locked" if locked else "away" if idle >= idle_limit else "active"
            desired = "paused" if self.settings["paused"] else observed
            previous = self.state
            if self.last is None:
                self._begin(desired, now, now)
            elif now < self.last:
                self.error = "系统时钟回拨，暂不计时"
                self.state = "unknown"
                self.pause_started_mono = None
                return
            elif now - self.last > SAMPLE_GAP_SECONDS or abs((now - self.last) - (mono - self.last_mono)) > CLOCK_TOLERANCE_SECONDS:
                # A suspended/crashed collector is not evidence of activity.
                self._begin("offline", self.last, now)
                self._begin(desired, now, now)
                previous = "offline"
                self.pause_started_mono = None
            elif desired != self.state:
                boundary = now
                if desired == "away" and self.state == "active":
                    boundary = max(self.current_start, now - idle)
                elif desired == "active" and self.state == "away":
                    boundary = max(self.last, now - idle)
                self.db.execute("UPDATE intervals SET end=? WHERE id=?", (boundary, self.current_id))
                self._begin(desired, boundary, now)
            else:
                self.db.execute("UPDATE intervals SET end=? WHERE id=?", (now, self.current_id))
            self._update_session(previous, observed, now, mono, idle_limit)
            self.last, self.last_mono, self.floor = now, mono, now

    def configure(self, changes):
        allowed = {"idle_minutes", "daily_goal_minutes"}
        if not isinstance(changes, dict) or not changes or set(changes) - allowed:
            raise ValueError("仅支持 idle_minutes 和 daily_goal_minutes")
        limits = {"idle_minutes": (1, 60), "daily_goal_minutes": (15, 1440)}
        for key, value in changes.items():
            if isinstance(value, bool) or not isinstance(value, int) or not limits[key][0] <= value <= limits[key][1]:
                raise ValueError(f"{key} 超出允许范围 {limits[key]}")
        with self.lock:
            with self.db:
                # New rules never reclassify historical intervals before this boundary.
                if "idle_minutes" in changes and self.last is not None:
                    self._begin(self.state, self.last, self.last)
                self._save(changes)
            self.settings.update(changes)
            return dict(self.settings)

    def _save(self, changes):
        for key, value in changes.items():
            self.db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, json.dumps(value)))

    def set_paused(self, value):
        with self.lock:
            with self.db:
                self._save({"paused": value})
            self.settings["paused"] = value

    def add_events(self, events):
        with self.lock, self.db:
            self.db.executemany("""INSERT INTO input_events
                (start,end,kind,count,injected,vk_code,scan_code,key_name,mouse_button,wheel_delta,flags)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""", (InputEvent(*event) for event in events))

    def event_summary(self, start, end):
        first, last = parse_range(start, end)
        with closing(self.read_db()) as db:
            return {r[0]: r[1] for r in db.execute(
                "SELECT kind,SUM(count) FROM input_events WHERE start>=? AND start<? GROUP BY kind",
                (midnight(first), midnight(last + timedelta(days=1))))}

    def input_summary(self, start, end):
        first, last = parse_range(start, end)
        with closing(self.read_db()) as db:
            db.row_factory = sqlite3.Row
            return dict(db.execute("""
                SELECT
                    COALESCE(SUM(count) FILTER (WHERE kind = 'key_down'), 0) AS keyboard,
                    COALESCE(SUM(count) FILTER (WHERE kind GLOB 'mouse_*_down'), 0) AS clicks,
                    COALESCE(SUM(count) FILTER (WHERE kind IN ('mouse_wheel', 'mouse_wheel_horizontal')), 0) AS wheel
                FROM input_events WHERE start>=? AND start<?
                """, (midnight(first), midnight(last + timedelta(days=1)))).fetchone())

    def recent_events(self, start, end, category):
        first, last = parse_range(start, end)
        if category not in ("all", "keyboard", "mouse"):
            raise ValueError("category 须为 all、keyboard 或 mouse")
        condition = "start>=? AND start<?"
        parameters = [midnight(first), midnight(last + timedelta(days=1))]
        if category != "all":
            condition += " AND kind GLOB ?"
            parameters.append("key_*" if category == "keyboard" else "mouse_*")
        with closing(self.read_db()) as db:
            db.row_factory = sqlite3.Row
            # The start index already orders equal timestamps by row ID.
            rows = db.execute(
                "SELECT start,kind,count,injected,vk_code,scan_code,key_name,mouse_button,wheel_delta,flags "
                f"FROM input_events WHERE {condition} ORDER BY start DESC,id DESC LIMIT ?",
                (*parameters, EVENT_PAGE_SIZE))
            return [dict(row) for row in rows]

    def event_page(self, start, end, table, after, order):
        field = {"input_events": "start", "observations": "at"}.get(table)
        if field is None:
            raise ValueError("type 必须为 input_events 或 observations")
        if order not in ("asc", "desc") or not 0 <= after < 2**63:
            raise ValueError("order 须为 asc 或 desc，after 须为有效的非负行 ID")
        first, last = parse_range(start, end)
        bounds = (midnight(first), midnight(last + timedelta(days=1)))
        comparison = "<" if order == "desc" else ">"
        initial_comparison = comparison if after else ">"
        query = f"FROM {table} WHERE {field}>=? AND {field}<?"
        with closing(self.read_db()) as db:
            db.row_factory = sqlite3.Row
            rows = [dict(row) for row in db.execute(
                f"SELECT * {query} AND id{initial_comparison}? ORDER BY id {order} LIMIT ?",
                (*bounds, after, EVENT_PAGE_SIZE))]
            next_after = None
            if len(rows) == EVENT_PAGE_SIZE:
                last_id = rows[-1]["id"]
                if db.execute(f"SELECT 1 {query} AND id{comparison}? LIMIT 1", (*bounds, last_id)).fetchone():
                    next_after = last_id
        return {"items": rows, "next_after": next_after}

    def read_db(self):
        return sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)

    def status(self, now):
        with self.lock:
            stale = self.last is None or now - self.last > SAMPLE_GAP_SECONDS
            has_session = not stale and self.state in ("active", "paused")
            return {"app": "focus-time", "version": "0.1.0", "state": "offline" if stale else self.state, "last_sample": self.last,
                    "idle_seconds": round(self.idle), "error": self.error,
                    "state_since": self.current_start,
                    "session_started_at": self.session_started_at if has_session else None,
                    "session_seconds": round(self.session_seconds) if has_session else 0,
                    "settings": dict(self.settings), "timezone": "Asia/Shanghai"}

    def _continues_after_restart(self, end, resumed_at):
        if not 0 < resumed_at - end < MAX_IDLE_SECONDS:
            return False
        samples = self.db.execute(
            """SELECT id,at,mono,idle,locked,error,paused,idle_minutes,run_id,algorithm
               FROM observations WHERE at>=? AND at<=? ORDER BY at,id""",
            (end, resumed_at + SAMPLE_GAP_SECONDS))
        previous = next(samples, None)
        if previous is None or previous["at"] != end:
            return False
        recorded_limit = previous["idle_minutes"] * 60
        idle_limit = recorded_limit
        if self.replay_idle_override and previous["id"] <= self.replay_idle_override["through_id"]:
            idle_limit = self.replay_idle_override["idle_minutes"] * 60
        if (previous["algorithm"] != INPUT_IDLE_ALGORITHM or previous["locked"] or previous["error"] is not None
                or previous["paused"] or previous["idle"] + resumed_at - end >= idle_limit):
            return False

        resumed_run = None
        for sample in samples:
            elapsed = sample["at"] - previous["at"]
            mono_elapsed = sample["mono"] - previous["mono"]
            if (sample["algorithm"] != INPUT_IDLE_ALGORITHM or sample["locked"] or sample["error"] is not None
                    or sample["paused"] or sample["idle_minutes"] * 60 != recorded_limit
                    or elapsed < 0 or mono_elapsed < 0
                    or abs(elapsed - mono_elapsed) > CLOCK_TOLERANCE_SECONDS):
                return False
            if resumed_run is None:
                if sample["run_id"] == previous["run_id"]:
                    return False
                resumed_run = sample["run_id"]
            elif sample["run_id"] != resumed_run or elapsed > SAMPLE_GAP_SECONDS:
                return False

            # The collector uses exactly the threshold as its startup idle value
            # until the first qualifying input in the new process.
            if sample["idle"] != recorded_limit:
                return 0 <= sample["idle"] < idle_limit and sample["at"] >= resumed_at
            if sample["at"] > resumed_at:
                return False
            previous = sample
        return False

    def rows(self, start, end):
        with self.lock:
            # A short restart can straddle midnight or the edge of a report.
            raw = self.db.execute(
                "SELECT start,end,kind FROM intervals WHERE end>? AND start<? AND end>start ORDER BY start,id",
                (start - MAX_IDLE_SECONDS, end + MAX_IDLE_SECONDS))
            rows = []
            for row in map(dict, raw):
                if row["kind"] == "active" and rows:
                    previous = rows[-1]
                    startup_away = (len(rows) > 1 and previous["kind"] == "away"
                                    and previous["end"] == row["start"]
                                    and rows[-2]["end"] < previous["start"])
                    before = rows[-2] if startup_away else previous
                    if before["kind"] == "active" and self._continues_after_restart(before["end"], row["start"]):
                        if startup_away:
                            rows.pop()
                        before["end"] = row["end"]
                        continue
                rows.append(row)
        return [row for row in rows if row["end"] > start and row["start"] < end]

    def begin_run(self):
        """Reset live sampling while preserving the last persisted time boundary."""
        self.current_id = self.current_start = self.last = self.last_mono = None
        self.state = "offline"
        self.session_started_at = self.pause_started_mono = None
        self.session_seconds = 0

    def report(self, start, end):
        first, last = parse_range(start, end)
        today = datetime.now(TZ).date()
        if last > today:
            raise ValueError("结束日期不能晚于今天")
        rows = []
        for row in self.rows(midnight(first), midnight(last + timedelta(days=1))):
            if rows and rows[-1]["kind"] == row["kind"] and abs(rows[-1]["end"] - row["start"]) < .01:
                rows[-1]["end"] = row["end"]
            else:
                rows.append(row)
        days = {}
        day = first
        while day <= last:
            days[day.isoformat()] = {"date": day.isoformat(), "active_seconds": 0, "observed_seconds": 0,
                                    "sessions": 0, "longest_seconds": 0}
            day += timedelta(days=1)
        hours = [0] * 24
        hour_dates = [set() for _ in hours]
        for row in rows:
            pos, end_at = max(row["start"], midnight(first)), min(row["end"], midnight(last + timedelta(days=1)))
            while pos < end_at:
                moment = datetime.fromtimestamp(pos, TZ)
                day = moment.date()
                stop = min(end_at, midnight(day + timedelta(days=1)))
                duration = stop - pos
                entry = days[day.isoformat()]
                if row["kind"] not in ("offline", "unknown"):
                    entry["observed_seconds"] += duration
                if row["kind"] == "active":
                    entry["active_seconds"] += duration
                    entry["sessions"] += 1
                    entry["longest_seconds"] = max(entry["longest_seconds"], duration)
                    hour_pos = pos
                    while hour_pos < stop:
                        current = datetime.fromtimestamp(hour_pos, TZ)
                        hour_end = min(stop, (current.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)).timestamp())
                        hours[current.hour] += hour_end - hour_pos
                        hour_dates[current.hour].add(day)
                        hour_pos = hour_end
                pos = stop
        active_days = sum(d["active_seconds"] > 0 for d in days.values())
        total = sum(d["active_seconds"] for d in days.values())
        average = round(total / active_days) if active_days else 0
        longest = max((min(r["end"], midnight(last + timedelta(days=1))) - max(r["start"], midnight(first))
                       for r in rows if r["kind"] == "active"), default=0)
        return {"start": start, "end": end, "total_seconds": round(total),
                "average_seconds": average, "active_day_average_seconds": average,
                "active_days": active_days, "longest_seconds": round(longest),
                "days": [{k: round(v) if isinstance(v, float) else v for k, v in d.items()} for d in days.values()],
                "hours": [round(x) for x in hours],
                "hour_average_seconds": [round(seconds / len(dates)) if dates else 0
                                         for seconds, dates in zip(hours, hour_dates)]}

    def day(self, value, now):
        day = date.fromisoformat(value)
        start, end = midnight(day), min(midnight(day + timedelta(days=1)), now)
        if end < start:
            raise ValueError("不能查看未来时间")
        # A healthy collector has not observed the fraction since its last tick.
        # Only a stale collector creates an explicit trailing offline interval.
        with self.lock:
            if self.last is not None and 0 <= now - self.last <= SAMPLE_GAP_SECONDS and self.last >= start:
                end = min(end, self.last)
        items = []
        cursor = start
        for row in self.rows(start, end):
            a, b = max(start, row["start"]), min(end, row["end"])
            if a > cursor:
                items.append({"start": cursor, "end": a, "kind": "offline"})
            # Adjacent same-state intervals can result from a settings change.
            if items and items[-1]["kind"] == row["kind"] and abs(items[-1]["end"] - a) < .01:
                items[-1]["end"] = b
            else:
                items.append({"start": a, "end": b, "kind": row["kind"]})
            cursor = b
        if cursor < end:
            items.append({"start": cursor, "end": end, "kind": "offline"})
        return {"date": value, "intervals": items}

    def close(self):
        self.db.close()
