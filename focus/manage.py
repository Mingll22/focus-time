"""Streaming raw export, SQLite backup, and non-destructive historical replay."""
import argparse
import gzip
import json
import sqlite3
from pathlib import Path

from .tracker import INPUT_IDLE_ALGORITHM, Tracker


def _prepare_output(source, destination):
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if not source.is_file():
        raise ValueError("源数据库不存在")
    if destination.exists():
        raise ValueError("输出文件已存在，请使用新文件名")
    destination.parent.mkdir(parents=True, exist_ok=True)
    return source, destination


def backup(source, destination):
    source, destination = _prepare_output(source, destination)
    reader = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)
    writer = sqlite3.connect(destination)
    try:
        reader.backup(writer)
    finally:
        reader.close()
        writer.close()


def export(source, destination):
    source, destination = _prepare_output(source, destination)
    connection = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    counts = {}
    try:
        connection.execute("BEGIN")  # One consistent snapshot across all exported tables.
        with gzip.open(destination, "xt", encoding="utf-8") as output:
            columns = [row[1] for row in connection.execute("PRAGMA table_info(input_events)")]
            output.write(json.dumps({"type": "manifest", "format": "focus-events-v2", "timezone": "Asia/Shanghai",
                                     "legacy_mouse_move_window_ms": 250, "input_event_columns": columns,
                                     "contains_key_identifiers": "vk_code" in columns,
                                     "contains_decoded_text": False}) + "\n")
            for table in ("settings", "observations", "input_events", "intervals"):
                count = 0
                for row in connection.execute(f"SELECT * FROM {table} ORDER BY " + ("key" if table == "settings" else "id")):
                    output.write(json.dumps({"type": table, "data": dict(row)}, ensure_ascii=False) + "\n")
                    count += 1
                counts[table] = count
            output.write(json.dumps({"type": "complete", "counts": counts}) + "\n")
    finally:
        connection.close()
    return counts


def replay(source, destination, idle_minutes=None):
    if idle_minutes is not None and not 1 <= idle_minutes <= 60:
        raise ValueError("idle_minutes 须为 1–60")
    backup(source, destination)
    with sqlite3.connect(destination) as db:
        db.execute("DELETE FROM intervals")
        db.execute("DELETE FROM settings WHERE key='_replay_idle_override'")
    tracker = Tracker(destination)
    connection = sqlite3.connect(destination)
    connection.row_factory = sqlite3.Row
    run_id, prior_threshold, count, last_id = None, None, 0, 0
    seen_input = False
    try:
        for row in connection.execute("SELECT * FROM observations ORDER BY id"):
            threshold = idle_minutes if idle_minutes is not None else row["idle_minutes"]
            if row["run_id"] != run_id:
                tracker.begin_run()
                run_id = row["run_id"]
                seen_input = False
            elif threshold != prior_threshold:
                tracker.configure({"idle_minutes": threshold})
            tracker.settings.update(paused=bool(row["paused"]), idle_minutes=threshold)
            idle = row["idle"]
            if row["algorithm"] == INPUT_IDLE_ALGORITHM and not seen_input and row["error"] is None:
                if idle == row["idle_minutes"] * 60:
                    idle = threshold * 60
                else:
                    seen_input = True
            tracker.sample(row["at"], row["mono"], idle, bool(row["locked"]), row["error"])
            prior_threshold, count, last_id = threshold, count + 1, row["id"]
        if idle_minutes is not None:
            with tracker.db:
                tracker._save({"idle_minutes": idle_minutes, "_replay_idle_override": {
                    "idle_minutes": idle_minutes, "through_id": last_id,
                }})
    finally:
        connection.close()
        tracker.close()
    return count


def main():
    parser = argparse.ArgumentParser(description="专注时间数据管理；不会覆盖已有文件")
    parser.add_argument("action", choices=["backup", "export", "replay"])
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parent.parent / "data" / "focus.sqlite3")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--idle-minutes", type=int)
    args = parser.parse_args()
    if args.action == "backup":
        backup(args.source, args.output)
        print("备份完成:", args.output)
    elif args.action == "export":
        print("完整导出:", export(args.source, args.output), args.output)
    else:
        print("重算完成，状态记录数:", replay(args.source, args.output, args.idle_minutes), args.output)


if __name__ == "__main__":
    main()
