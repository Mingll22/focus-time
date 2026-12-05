pub mod data;
pub mod mcp;
pub mod report;
pub mod timeline;
pub mod tracker;

use anyhow::{Result, anyhow};
use chrono::{FixedOffset, NaiveDate, TimeZone};
use rusqlite::{Row, types::ValueRef};
use serde_json::{Map, Value};

pub const TIMEZONE: &str = "Asia/Shanghai";
pub const DAY_SECONDS: f64 = 86_400.0;

pub fn now() -> f64 {
    chrono::Utc::now().timestamp_micros() as f64 / 1_000_000.0
}

pub fn today() -> NaiveDate {
    chrono::Utc::now()
        .with_timezone(&FixedOffset::east_opt(8 * 3600).unwrap())
        .date_naive()
}

pub fn midnight(day: NaiveDate) -> f64 {
    FixedOffset::east_opt(8 * 3600)
        .unwrap()
        .from_local_datetime(&day.and_hms_opt(0, 0, 0).unwrap())
        .unwrap()
        .timestamp() as f64
}

pub fn date(value: &str) -> Result<NaiveDate> {
    let parsed = NaiveDate::parse_from_str(value, "%Y-%m-%d")?;
    anyhow::ensure!(
        parsed.year_ce().0 && parsed.format("%Y-%m-%d").to_string() == value,
        "日期应为 YYYY-MM-DD"
    );
    Ok(parsed)
}

use chrono::Datelike;

pub fn date_range(start: &str, end: &str) -> Result<(NaiveDate, usize)> {
    let first = date(start)?;
    let day_count = (date(end)? - first).num_days() + 1;
    anyhow::ensure!((1..=366).contains(&day_count), "日期范围须为 1–366 天");
    Ok((first, day_count as usize))
}

pub fn row_object(row: &Row<'_>) -> Result<Map<String, Value>> {
    let columns = row.as_ref();
    (0..columns.column_count())
        .map(|index| {
            let value = match row.get_ref(index)? {
                ValueRef::Null => Value::Null,
                ValueRef::Integer(value) => Value::from(value),
                ValueRef::Real(value) => Value::from(value),
                ValueRef::Text(value) => Value::from(std::str::from_utf8(value)?),
                ValueRef::Blob(_) => return Err(anyhow!("不支持在事件中导出二进制列")),
            };
            Ok((columns.column_name(index)?.to_owned(), value))
        })
        .collect()
}
