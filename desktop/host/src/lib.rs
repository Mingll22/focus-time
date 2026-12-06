#![cfg(windows)]

pub mod api;
mod collector;
mod input;
pub mod manage_data;
mod network;
mod path;

use std::{
    fs::{self, File, OpenOptions},
    io::Write,
    path::{Path, PathBuf},
    sync::{Arc, Mutex},
};

use anyhow::{Context, Result};
use collector::{Collector, Worker};
use focus_time_core::{
    data::{self, FOCUS_DB, TIMELINE},
    now,
    timeline::Timeline,
    tracker::Tracker,
};

pub use path::wsl_path;

pub struct Service {
    pub root: PathBuf,
    pub database: PathBuf,
    pub timeline: Arc<Timeline>,
    pub isolated: bool,
    pub port: u16,
    collector: Arc<Mutex<Collector>>,
    worker: Mutex<Option<Worker>>,
    network: Mutex<network::Network>,
    _lock: File,
}

impl Service {
    pub fn open(
        root: PathBuf,
        import: Option<&Path>,
        port: u16,
        isolated: bool,
        no_collection: bool,
        on_toggle: impl Fn(u32) + Send + Sync + 'static,
    ) -> Result<Self> {
        if let Some(source) = import {
            data::import_legacy(source, &root)?;
        }
        fs::create_dir_all(&root)?;
        let root = fs::canonicalize(root)?;
        let name = root.to_string_lossy();
        let root = if let Some(unc) = name.strip_prefix(r"\\?\UNC\") {
            PathBuf::from(format!(r"\\{unc}"))
        } else {
            PathBuf::from(name.trim_start_matches(r"\\?\"))
        };
        let lock = OpenOptions::new()
            .read(true)
            .write(true)
            .create(true)
            .truncate(false)
            .open(root.join("desktop.lock"))?;
        lock.try_lock().context("此数据目录已有 Focus Time 实例")?;
        let database = root.join(FOCUS_DB);
        let tracker = Tracker::open(&database)?;
        let mut timeline = Timeline::open(&root.join(TIMELINE))?;
        let images = timeline.root().join("images");
        let wsl = images
            .to_str()
            .and_then(|name| wsl_path("-u", name).ok())
            .filter(|path| path.starts_with('/'));
        timeline.set_wsl_images(wsl);
        let network = network::Network::new(&timeline)?;
        let collector = Arc::new(Mutex::new(Collector::open(
            tracker,
            no_collection,
            on_toggle,
        )?));
        let worker = if no_collection {
            None
        } else {
            Some(Worker::start(collector.clone(), root.clone())?)
        };
        Ok(Self {
            root,
            database,
            timeline: Arc::new(timeline),
            isolated,
            port,
            collector,
            worker: Mutex::new(worker),
            network: Mutex::new(network),
            _lock: lock,
        })
    }

    pub fn start(&self, desktop: &impl api::Desktop) -> Result<()> {
        self.network.lock().unwrap().start(desktop, self.port)
    }

    pub fn stop(&self) {
        self.network.lock().unwrap().stop();
        self.worker.lock().unwrap().take();
    }
}

pub fn log(root: &Path, message: &str) {
    if let Ok(mut file) = OpenOptions::new()
        .append(true)
        .create(true)
        .open(root.join("desktop.log"))
    {
        let _ = writeln!(file, "{:.3} {message}", now());
    }
}
