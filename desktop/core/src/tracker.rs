use std::{
    path::{Path, PathBuf},
    time::Duration,
};

use anyhow::{Result, ensure};
use rusqlite::{Connection, OpenFlags, Transaction, params};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

use crate::TIMEZONE;

pub const ALGORITHM: &str = "grace-backdate-keys-buttons-wheel-v2";
pub const SAMPLE_GAP: f64 = 10.0;
pub const CLOCK_TOLERANCE: f64 = 5.0;
pub const MAX_IDLE: f64 = 3600.0;

const SCHEMA: &str = "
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
        id INTEGER PRIMARY KEY, start REAL NOT NULL, end REAL NOT NULL, kind TEXT NOT NULL,
        count INTEGER NOT NULL, injected INTEGER NOT NULL);
    CREATE INDEX IF NOT EXISTS input_events_start ON input_events(start);
";

#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Kind {
    Active,
    Away,
    Locked,
    Paused,
    Offline,
    Unknown,
}

impl Kind {
    pub(crate) fn as_str(self) -> &'static str {
        match self {
            Self::Active => "active",
            Self::Away => "away",
            Self::Locked => "locked",
            Self::Paused => "paused",
            Self::Offline => "offline",
            Self::Unknown => "unknown",
        }
    }

    pub(crate) fn parse(value: &str) -> Result<Self> {
        match value {
            "active" => Ok(Self::Active),
            "away" => Ok(Self::Away),
            "locked" => Ok(Self::Locked),
            "paused" => Ok(Self::Paused),
            "offline" => Ok(Self::Offline),
            "unknown" => Ok(Self::Unknown),
            _ => anyhow::bail!("无法识别的采集状态 {value}"),
        }
    }
}

#[derive(Clone, Copy, Debug, Deserialize, Serialize)]
#[serde(default)]
pub struct Settings {
    pub idle_minutes: u32,
    pub daily_goal_minutes: u32,
    pub paused: bool,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            idle_minutes: 5,
            daily_goal_minutes: 240,
            paused: false,
        }
    }
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Changes {
    pub idle_minutes: Option<u32>,
    pub daily_goal_minutes: Option<u32>,
}

#[derive(Clone, Debug)]
pub struct InputEvent {
    pub at: f64,
    pub kind: &'static str,
    pub injected: bool,
    pub vk: Option<u32>,
    pub scan: Option<u32>,
    pub key: Option<String>,
    pub button: Option<String>,
    pub delta: Option<i16>,
    pub flags: u32,
}

pub struct Sample<'a> {
    pub at: f64,
    pub mono: f64,
    pub idle: f64,
    pub locked: bool,
    pub error: Option<&'a str>,
    pub run: &'a str,
}

#[derive(Clone, Debug)]
struct Live {
    state: Kind,
    interval: Option<(i64, f64)>,
    last: Option<(f64, f64)>,
    floor: Option<f64>,
    idle: f64,
    error: Option<String>,
    session_start: Option<f64>,
    session_seconds: f64,
    pause_mono: Option<f64>,
}

impl Live {
    fn new(floor: Option<f64>) -> Self {
        Self {
            state: Kind::Offline,
            interval: None,
            last: None,
            floor,
            idle: 0.0,
            error: None,
            session_start: None,
            session_seconds: 0.0,
            pause_mono: None,
        }
    }

    fn begin(&mut self, tx: &Transaction<'_>, kind: Kind, start: f64, end: f64) -> Result<()> {
        tx.execute(
            "INSERT INTO intervals (start,end,kind) VALUES (?1,?2,?3)",
            params![start, end, kind.as_str()],
        )?;
        self.interval = Some((tx.last_insert_rowid(), start));
        self.state = kind;
        Ok(())
    }

    fn derive(
        &mut self,
        tx: &Transaction<'_>,
        sample: &Sample<'_>,
        settings: Settings,
    ) -> Result<()> {
        let Sample {
            at,
            mono,
            idle,
            locked,
            error,
            ..
        } = *sample;
        self.error = error.map(str::to_owned);
        self.idle = idle.max(0.0);

        if self.floor.is_some_and(|floor| at < floor) {
            self.error = Some("系统时间早于已有记录，等待时钟恢复后继续采集".into());
            self.state = Kind::Unknown;
            self.pause_mono = None;
            return Ok(());
        }
        let limit = f64::from(settings.idle_minutes) * 60.0;
        let observed = if error.is_some_and(|message| !message.is_empty()) {
            Kind::Unknown
        } else if locked {
            Kind::Locked
        } else if idle >= limit {
            Kind::Away
        } else {
            Kind::Active
        };
        let desired = if settings.paused {
            Kind::Paused
        } else {
            observed
        };
        let mut previous = self.state;
        let elapsed = self.last.map_or(0.0, |(last, _)| at - last);
        if let Some(((last, last_mono), (id, start))) = self.last.zip(self.interval) {
            if elapsed > SAMPLE_GAP || (elapsed - (mono - last_mono)).abs() > CLOCK_TOLERANCE {
                self.begin(tx, Kind::Offline, last, at)?;
                previous = Kind::Offline;
                self.pause_mono = None;
                self.begin(tx, desired, at, at)?;
            } else if desired != self.state {
                let boundary = match (self.state, desired) {
                    (Kind::Active, Kind::Away) => start.max(at - idle),
                    (Kind::Away, Kind::Active) => last.max(at - idle),
                    _ => at,
                };
                tx.execute(
                    "UPDATE intervals SET end=?1 WHERE id=?2",
                    params![boundary, id],
                )?;
                self.begin(tx, desired, boundary, at)?;
            } else {
                tx.execute("UPDATE intervals SET end=?1 WHERE id=?2", params![at, id])?;
            }
        } else {
            self.begin(tx, desired, at, at)?;
        }
        match desired {
            Kind::Paused => {
                if previous == Kind::Active {
                    self.session_seconds += elapsed;
                    self.pause_mono = Some(mono);
                }
                if observed != Kind::Active {
                    self.pause_mono = None;
                }
            }
            Kind::Active => {
                if previous == Kind::Active {
                    self.session_seconds += elapsed;
                } else if previous != Kind::Paused
                    || self.pause_mono.is_none_or(|start| mono - start >= limit)
                {
                    self.session_start = self.interval.map(|(_, start)| start);
                    self.session_seconds = at - self.session_start.unwrap_or(at);
                }
                self.pause_mono = None;
            }
            _ => {
                self.session_start = None;
                self.session_seconds = 0.0;
                self.pause_mono = None;
            }
        }
        self.last = Some((at, mono));
        self.floor = Some(at);
        Ok(())
    }
}

pub fn read_db(path: &Path) -> Result<Connection> {
    let db = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
    db.busy_timeout(Duration::from_secs(5))?;
    Ok(db)
}

pub struct Tracker {
    path: PathBuf,
    db: Connection,
    settings: Settings,
    live: Live,
}

impl Tracker {
    pub fn open(path: &Path) -> Result<Self> {
        if let Some(parent) = path.parent().filter(|path| !path.as_os_str().is_empty()) {
            std::fs::create_dir_all(parent)?;
        }
        let mut db = Connection::open(path)?;
        db.busy_timeout(Duration::from_secs(5))?;
        db.pragma_update(None, "journal_mode", "WAL")?;
        let tx = db.transaction()?;
        tx.execute_batch(SCHEMA)?;
        let columns = {
            let mut statement = tx.prepare("PRAGMA table_info(input_events)")?;
            statement
                .query_map([], |row| row.get::<_, String>(1))?
                .collect::<rusqlite::Result<Vec<_>>>()?
        };
        for (name, sql_type) in [
            ("vk_code", "INTEGER"),
            ("scan_code", "INTEGER"),
            ("key_name", "TEXT"),
            ("mouse_button", "TEXT"),
            ("wheel_delta", "INTEGER"),
            ("flags", "INTEGER"),
        ] {
            if !columns.iter().any(|column| column == name) {
                tx.execute(
                    &format!("ALTER TABLE input_events ADD COLUMN {name} {sql_type}"),
                    [],
                )?;
            }
        }
        tx.commit()?;
        let mut settings = Settings::default();
        {
            let mut statement = db.prepare("SELECT key, value FROM settings")?;
            let mut rows = statement.query([])?;
            while let Some(row) = rows.next()? {
                let key: String = row.get(0)?;
                let value: String = row.get(1)?;
                match key.as_str() {
                    "idle_minutes" => settings.idle_minutes = serde_json::from_str(&value)?,
                    "daily_goal_minutes" => {
                        settings.daily_goal_minutes = serde_json::from_str(&value)?
                    }
                    "paused" => settings.paused = serde_json::from_str(&value)?,
                    _ => (),
                }
            }
        }
        let floor = db.query_row("SELECT MAX(end) FROM intervals", [], |row| row.get(0))?;
        Ok(Self {
            path: path.to_owned(),
            db,
            settings,
            live: Live::new(floor),
        })
    }

    pub fn settings(&self) -> Settings {
        self.settings
    }

    pub fn path(&self) -> &Path {
        &self.path
    }

    pub fn last_sample(&self) -> Option<f64> {
        self.live.last.map(|(at, _)| at)
    }

    pub fn status(&self, now: f64) -> Value {
        let stale = self
            .last_sample()
            .is_none_or(|last| now - last > SAMPLE_GAP);
        let has_session = !stale && matches!(self.live.state, Kind::Active | Kind::Paused);
        json!({
            "app": "focus-time",
            "version": env!("CARGO_PKG_VERSION"),
            "state": if stale { Kind::Offline } else { self.live.state },
            "last_sample": self.last_sample(),
            "idle_seconds": self.live.idle.round_ties_even(),
            "error": self.live.error,
            "state_since": self.live.interval.map(|(_, start)| start),
            "session_started_at": if has_session { self.live.session_start } else { None },
            "session_seconds": if has_session { self.live.session_seconds.round_ties_even() } else { 0.0 },
            "settings": self.settings,
            "timezone": TIMEZONE,
        })
    }

    pub fn configure(&mut self, changes: Changes) -> Result<Settings> {
        ensure!(
            changes.idle_minutes.is_some() || changes.daily_goal_minutes.is_some(),
            "仅支持 idle_minutes 和 daily_goal_minutes"
        );
        let tx = self.db.transaction()?;
        let mut live = self.live.clone();
        let mut settings = self.settings;
        if let Some(minutes) = changes.idle_minutes {
            ensure!((1..=60).contains(&minutes), "idle_minutes 须为 1–60");
            if let Some((last, _)) = live.last {
                live.begin(&tx, live.state, last, last)?;
            }
            save_setting(&tx, "idle_minutes", minutes)?;
            settings.idle_minutes = minutes;
        }
        if let Some(minutes) = changes.daily_goal_minutes {
            ensure!(
                (15..=1440).contains(&minutes),
                "daily_goal_minutes 须为 15–1440"
            );
            save_setting(&tx, "daily_goal_minutes", minutes)?;
            settings.daily_goal_minutes = minutes;
        }
        tx.commit()?;
        self.live = live;
        self.settings = settings;
        Ok(settings)
    }

    pub fn pause(&mut self, paused: bool) -> Result<()> {
        save_setting(&self.db, "paused", paused)?;
        self.settings.paused = paused;
        Ok(())
    }

    pub fn sample(&mut self, sample: &Sample<'_>, events: &[InputEvent]) -> Result<()> {
        let tx = self.db.transaction()?;
        if !events.is_empty() {
            let mut statement = tx.prepare(
                "INSERT INTO input_events (start,end,kind,count,injected,vk_code,scan_code,key_name,mouse_button,wheel_delta,flags)
                VALUES (?1,?1,?2,1,?3,?4,?5,?6,?7,?8,?9)"
            )?;
            for event in events {
                statement.execute(params![
                    event.at,
                    event.kind,
                    event.injected,
                    event.vk,
                    event.scan,
                    event.key,
                    event.button,
                    event.delta,
                    event.flags
                ])?;
            }
        }
        tx.execute(
            "INSERT INTO observations (at,mono,idle,locked,error,paused,idle_minutes,run_id,algorithm)
             VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9)",
            params![sample.at, sample.mono, sample.idle, sample.locked, sample.error,
                self.settings.paused, self.settings.idle_minutes, sample.run, ALGORITHM],
        )?;
        let mut next = self.live.clone();
        next.derive(&tx, sample, self.settings)?;
        tx.commit()?;
        self.live = next;
        Ok(())
    }

    pub(crate) fn replay(
        &mut self,
        samples: &Connection,
        override_minutes: Option<u32>,
    ) -> Result<usize> {
        let mut statement = samples.prepare(
            "SELECT id,at,mono,idle,locked,error,paused,idle_minutes,run_id,algorithm FROM observations ORDER BY id"
        )?;
        let mut rows = statement.query([])?;
        let tx = self.db.transaction()?;
        tx.execute("DELETE FROM intervals", [])?;
        tx.execute("DELETE FROM settings WHERE key='_replay_idle_override'", [])?;

        let mut live = Live::new(None);
        let mut prior_run = String::new();
        let mut prior_threshold = 0;
        let mut seen_input = false;
        let mut count = 0;
        let mut last_id: i64 = 0;
        while let Some(row) = rows.next()? {
            let recorded_minutes: u32 = row.get(7)?;
            let threshold = override_minutes.unwrap_or(recorded_minutes);
            let run: String = row.get(8)?;
            if count == 0 || run != prior_run {
                live = Live::new(live.floor);
                seen_input = false;
            } else if threshold != prior_threshold
                && let Some((last, _)) = live.last
            {
                live.begin(&tx, live.state, last, last)?;
                save_setting(&tx, "idle_minutes", threshold)?;
            }
            let error: Option<String> = row.get(5)?;
            let mut idle: f64 = row.get(3)?;
            if !seen_input && error.is_none() && row.get::<_, String>(9)? == ALGORITHM {
                if idle == f64::from(recorded_minutes) * 60.0 {
                    idle = f64::from(threshold) * 60.0;
                } else {
                    seen_input = true;
                }
            }
            let sample = Sample {
                at: row.get(1)?,
                mono: row.get(2)?,
                idle,
                locked: row.get(4)?,
                error: error.as_deref(),
                run: &run,
            };
            live.derive(
                &tx,
                &sample,
                Settings {
                    idle_minutes: threshold,
                    paused: row.get(6)?,
                    ..self.settings
                },
            )?;
            prior_run = run;
            prior_threshold = threshold;
            last_id = row.get(0)?;
            count += 1;
        }
        if let Some(minutes) = override_minutes {
            save_setting(&tx, "idle_minutes", minutes)?;
            save_setting(
                &tx,
                "_replay_idle_override",
                json!({"idle_minutes": minutes, "through_id": last_id}),
            )?;
        }
        tx.commit()?;
        Ok(count)
    }
}

pub(crate) fn save_setting(db: &Connection, key: &str, value: impl Serialize) -> Result<()> {
    db.execute(
        "INSERT OR REPLACE INTO settings VALUES (?1,?2)",
        params![key, serde_json::to_string(&value)?],
    )?;
    Ok(())
}
