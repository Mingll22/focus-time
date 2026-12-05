use std::{collections::BTreeSet, path::Path};

use anyhow::{Result, ensure};
use chrono::{Days, NaiveDate};
use rusqlite::{Connection, params};
use serde::Serialize;
use serde_json::{Value, json};

use crate::{
    DAY_SECONDS, date, date_range, midnight, row_object,
    tracker::{ALGORITHM, CLOCK_TOLERANCE, Kind, MAX_IDLE, SAMPLE_GAP, read_db},
};

#[derive(Clone, Copy, Debug, Serialize)]
pub struct Interval {
    pub start: f64,
    pub end: f64,
    pub kind: Kind,
}

#[derive(Default)]
struct Daily {
    active: f64,
    observed: f64,
    sessions: usize,
    longest: f64,
}

fn bounds(start: &str, end: &str) -> Result<(NaiveDate, usize, f64, f64)> {
    let (first, count) = date_range(start, end)?;
    let from = midnight(first);
    Ok((first, count, from, from + count as f64 * DAY_SECONDS))
}

fn run_can_continue(
    db: &Connection,
    end: f64,
    resumed: f64,
    replay_override: &Value,
) -> Result<bool> {
    if resumed - end <= 0.0 || resumed - end >= MAX_IDLE {
        return Ok(false);
    }
    let mut statement = db.prepare(
        "SELECT id,at,mono,idle,locked,error,paused,idle_minutes,run_id,algorithm
         FROM observations WHERE at>=?1 AND at<=?2 ORDER BY at,id",
    )?;
    let mut samples = statement.query(params![end, resumed + SAMPLE_GAP])?;
    let Some(previous) = samples.next()? else {
        return Ok(false);
    };
    let mut prior_at: f64 = previous.get(1)?;
    let mut prior_mono: f64 = previous.get(2)?;
    let original: String = previous.get(8)?;
    let recorded = previous.get::<_, f64>(7)? * 60.0;
    let mut limit = recorded;
    if previous.get::<_, i64>(0)? <= replay_override["through_id"].as_i64().unwrap_or(0)
        && let Some(minutes) = replay_override["idle_minutes"].as_f64()
    {
        limit = minutes * 60.0;
    }
    if prior_at != end
        || previous.get::<_, String>(9)? != ALGORITHM
        || previous.get::<_, bool>(4)?
        || previous.get::<_, Option<String>>(5)?.is_some()
        || previous.get::<_, bool>(6)?
        || previous.get::<_, f64>(3)? + resumed - end >= limit
    {
        return Ok(false);
    }

    let mut resumed_run: Option<String> = None;
    while let Some(row) = samples.next()? {
        let at: f64 = row.get(1)?;
        let mono: f64 = row.get(2)?;
        let idle: f64 = row.get(3)?;
        let run: String = row.get(8)?;
        let elapsed = at - prior_at;
        let mono_elapsed = mono - prior_mono;
        if row.get::<_, String>(9)? != ALGORITHM
            || row.get::<_, bool>(4)?
            || row.get::<_, Option<String>>(5)?.is_some()
            || row.get::<_, bool>(6)?
            || row.get::<_, f64>(7)? * 60.0 != recorded
            || elapsed < 0.0
            || mono_elapsed < 0.0
            || (elapsed - mono_elapsed).abs() > CLOCK_TOLERANCE
        {
            return Ok(false);
        }
        if let Some(ref previous_run) = resumed_run {
            if *previous_run != run || elapsed > SAMPLE_GAP {
                return Ok(false);
            }
        } else if run == original {
            return Ok(false);
        } else {
            resumed_run = Some(run);
        }
        if idle != recorded {
            return Ok((0.0..limit).contains(&idle) && at >= resumed);
        }
        if at > resumed {
            return Ok(false);
        }
        prior_at = at;
        prior_mono = mono;
    }
    Ok(false)
}

fn intervals(path: &Path, from: f64, to: f64) -> Result<Vec<Interval>> {
    let mut db = read_db(path)?;
    let tx = db.transaction()?;
    let config: String = tx.query_row(
        "SELECT COALESCE((SELECT value FROM settings WHERE key='_replay_idle_override'), 'null')",
        [],
        |row| row.get(0),
    )?;
    let config = serde_json::from_str(&config)?;
    let mut statement = tx.prepare(
        "SELECT start,end,kind FROM intervals WHERE end>?1 AND start<?2 AND end>start ORDER BY start,id",
    )?;
    let mut cursor = statement.query(params![from - MAX_IDLE, to + MAX_IDLE])?;
    let mut rows: Vec<Interval> = Vec::new();
    while let Some(row) = cursor.next()? {
        let current = Interval {
            start: row.get(0)?,
            end: row.get(1)?,
            kind: Kind::parse(&row.get::<_, String>(2)?)?,
        };
        if current.kind == Kind::Active
            && let Some(previous) = rows.last()
        {
            let startup_away = rows.len() > 1
                && previous.kind == Kind::Away
                && previous.end == current.start
                && rows[rows.len() - 2].end < previous.start;
            let index = rows.len() - if startup_away { 2 } else { 1 };
            let before = rows[index];
            if before.kind == Kind::Active
                && run_can_continue(&tx, before.end, current.start, &config)?
            {
                if startup_away {
                    rows.pop();
                }
                rows[index].end = current.end;
                continue;
            }
        }
        rows.push(current);
    }
    rows.retain(|row| row.end > from && row.start < to);
    Ok(rows)
}

fn push(items: &mut Vec<Interval>, item: Interval) {
    if let Some(last) = items.last_mut()
        && last.kind == item.kind
        && (last.end - item.start).abs() < 0.01
    {
        last.end = item.end;
    } else {
        items.push(item);
    }
}

pub fn report(
    path: &Path,
    start: &str,
    end: &str,
    today: NaiveDate,
    inputs: bool,
) -> Result<Value> {
    let (first, count, from, to) = bounds(start, end)?;
    ensure!(date(end)? <= today, "结束日期不能晚于今天");
    let mut compact = Vec::new();
    for interval in intervals(path, from, to)? {
        push(&mut compact, interval);
    }
    let mut days: Vec<Daily> = (0..count).map(|_| Daily::default()).collect();
    let mut hours = [0.0_f64; 24];
    let mut active_hour_days: [BTreeSet<usize>; 24] = std::array::from_fn(|_| BTreeSet::new());
    let mut longest = 0.0_f64;
    for entry in compact {
        let mut pos = entry.start.max(from);
        let stop = entry.end.min(to);
        if entry.kind == Kind::Active {
            longest = longest.max(stop - pos);
        }
        while pos < stop {
            let day = ((pos - from) / DAY_SECONDS).floor() as usize;
            let day_start = from + day as f64 * DAY_SECONDS;
            let until = stop.min(day_start + DAY_SECONDS);
            let duration = until - pos;
            let daily = &mut days[day];
            if !matches!(entry.kind, Kind::Offline | Kind::Unknown) {
                daily.observed += duration;
            }
            if entry.kind == Kind::Active {
                daily.active += duration;
                daily.sessions += 1;
                daily.longest = daily.longest.max(duration);
                let mut hour_pos = pos;
                while hour_pos < until {
                    let hour = ((hour_pos - day_start) / 3600.0).floor() as usize;
                    let hour_end = until.min(day_start + (hour + 1) as f64 * 3600.0);
                    hours[hour] += hour_end - hour_pos;
                    active_hour_days[hour].insert(day);
                    hour_pos = hour_end;
                }
            }
            pos = until;
        }
    }
    let active_days = days.iter().filter(|day| day.active > 0.0).count();
    let total: f64 = days.iter().map(|day| day.active).sum();
    let average = if active_days > 0 {
        (total / active_days as f64).round_ties_even()
    } else {
        0.0
    };
    let days: Vec<_> = days
        .iter()
        .enumerate()
        .map(|(index, day)| {
            json!({
                "date": (first + Days::new(index as u64)).to_string(),
                "active_seconds": day.active.round_ties_even() as i64,
                "observed_seconds": day.observed.round_ties_even() as i64,
                "sessions": day.sessions,
                "longest_seconds": day.longest.round_ties_even() as i64,
            })
        })
        .collect();
    let hourly_averages: Vec<_> = hours
        .iter()
        .zip(active_hour_days)
        .map(|(seconds, dates)| {
            if dates.is_empty() {
                0
            } else {
                (seconds / dates.len() as f64).round_ties_even() as i64
            }
        })
        .collect();
    let mut result = json!({
        "start": start, "end": end, "total_seconds": total.round_ties_even() as i64,
        "average_seconds": average as i64, "active_day_average_seconds": average as i64,
        "active_days": active_days, "longest_seconds": longest.round_ties_even() as i64,
        "days": days, "hours": hours.map(|value| value.round_ties_even() as i64),
        "hour_average_seconds": hourly_averages,
    });
    if inputs {
        result["input_counts"] = event_summary(path, from, to)?;
    }
    Ok(result)
}

fn event_summary(path: &Path, from: f64, to: f64) -> Result<Value> {
    let db = read_db(path)?;
    let mut statement = db.prepare(
        "SELECT kind, SUM(count) FROM input_events WHERE start>=?1 AND start<?2 GROUP BY kind",
    )?;
    let mut cursor = statement.query(params![from, to])?;
    let mut result = serde_json::Map::new();
    while let Some(row) = cursor.next()? {
        result.insert(row.get(0)?, Value::from(row.get::<_, i64>(1)?));
    }
    Ok(Value::Object(result))
}

pub fn day(path: &Path, date_text: &str, at: f64, last: Option<f64>) -> Result<Value> {
    let start = midnight(date(date_text)?);
    let mut end = (start + DAY_SECONDS).min(at);
    ensure!(end >= start, "不能查看未来时间");
    if let Some(last) = last
        && (0.0..=SAMPLE_GAP).contains(&(at - last))
        && last >= start
    {
        end = end.min(last);
    }
    let mut items = Vec::new();
    let mut cursor = start;
    for row in intervals(path, start, end)? {
        let a = start.max(row.start);
        let b = end.min(row.end);
        if a > cursor {
            items.push(Interval {
                start: cursor,
                end: a,
                kind: Kind::Offline,
            });
        }
        push(
            &mut items,
            Interval {
                start: a,
                end: b,
                kind: row.kind,
            },
        );
        cursor = b;
    }
    if cursor < end {
        items.push(Interval {
            start: cursor,
            end,
            kind: Kind::Offline,
        });
    }
    Ok(
        json!({"date": date_text, "intervals": items, "input_counts": event_summary(path, start, start + DAY_SECONDS)?}),
    )
}

pub fn input_summary(path: &Path, start: &str, end: &str) -> Result<Value> {
    let (_, _, from, to) = bounds(start, end)?;
    let db = read_db(path)?;
    let (keyboard, clicks, wheel): (i64, i64, i64) = db.query_row(
        "SELECT COALESCE(SUM(count) FILTER (WHERE kind='key_down'),0),
         COALESCE(SUM(count) FILTER (WHERE kind GLOB 'mouse_*_down'),0),
         COALESCE(SUM(count) FILTER (WHERE kind IN ('mouse_wheel','mouse_wheel_horizontal')),0)
         FROM input_events WHERE start>=?1 AND start<?2",
        params![from, to],
        |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)),
    )?;
    Ok(json!({"keyboard":keyboard,"clicks":clicks,"wheel":wheel}))
}

pub fn recent_events(path: &Path, start: &str, end: &str, category: &str) -> Result<Value> {
    let pattern = match category {
        "all" => "*",
        "keyboard" => "key_*",
        "mouse" => "mouse_*",
        _ => anyhow::bail!("category 须为 all、keyboard 或 mouse"),
    };
    let (_, _, from, to) = bounds(start, end)?;
    let db = read_db(path)?;
    let mut statement = db.prepare(
        "SELECT start,kind,count,injected,vk_code,scan_code,key_name,mouse_button,wheel_delta,flags
         FROM input_events WHERE start>=?1 AND start<?2 AND kind GLOB ?3
         ORDER BY start DESC,id DESC LIMIT 100",
    )?;
    let mut rows = statement.query(params![from, to, pattern])?;
    let mut items = Vec::new();
    while let Some(row) = rows.next()? {
        items.push(row_object(row)?);
    }
    Ok(json!({"items":items}))
}

pub fn event_page(
    path: &Path,
    start: &str,
    end: &str,
    table: &str,
    after: i64,
    order: &str,
) -> Result<Value> {
    let field = match table {
        "input_events" => "start",
        "observations" => "at",
        _ => anyhow::bail!("type 必须为 input_events 或 observations"),
    };
    ensure!(
        matches!(order, "asc" | "desc") && after >= 0,
        "order 须为 asc 或 desc，after 须为有效的非负行 ID"
    );
    let comparison = if order == "desc" && after != 0 {
        "<"
    } else {
        ">"
    };
    let (_, _, from, to) = bounds(start, end)?;
    let db = read_db(path)?;
    let mut statement = db.prepare(&format!(
        "SELECT * FROM {table} WHERE {field}>=?1 AND {field}<?2 AND id{comparison}?3 ORDER BY id {order} LIMIT 101",
    ))?;
    let mut rows = statement.query(params![from, to, after])?;
    let mut items = Vec::new();
    let mut next_after: Option<i64> = None;
    while let Some(row) = rows.next()? {
        if items.len() == 100 {
            next_after = items
                .last()
                .and_then(|item: &serde_json::Map<String, Value>| item["id"].as_i64());
            break;
        }
        items.push(row_object(row)?);
    }
    Ok(json!({"items":items,"next_after":next_after}))
}

pub fn csv(report: &Value) -> Result<String> {
    let columns = [
        "date",
        "active_seconds",
        "observed_seconds",
        "sessions",
        "longest_seconds",
    ];
    let mut output = format!("\u{feff}{}\r\n", columns.join(","));
    for day in report["days"]
        .as_array()
        .ok_or_else(|| anyhow::anyhow!("报表缺少每日汇总"))?
    {
        output.push_str(
            &columns
                .map(|column| {
                    day[column]
                        .as_str()
                        .map(str::to_owned)
                        .unwrap_or_else(|| day[column].to_string())
                })
                .join(","),
        );
        output.push_str("\r\n");
    }
    Ok(output)
}
