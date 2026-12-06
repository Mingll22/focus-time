use std::{
    path::PathBuf,
    sync::{Arc, Mutex, mpsc},
    thread::{self, JoinHandle},
    time::Duration,
};

use anyhow::Result;
use focus_time_core::{
    now,
    tracker::{Changes, InputEvent, Sample, Tracker},
};
use serde_json::Value;
use uuid::Uuid;

use crate::{
    input::{self, Input},
    log,
};

pub(crate) struct Collector {
    pub tracker: Tracker,
    input: Option<Input>,
    pending: Vec<InputEvent>,
    run: String,
}

impl Collector {
    pub fn open(
        tracker: Tracker,
        no_collection: bool,
        on_toggle: impl Fn(u32) + Send + Sync + 'static,
    ) -> Result<Self> {
        let input = if no_collection {
            None
        } else {
            Some(Input::start(!tracker.settings().paused, on_toggle)?)
        };
        let mut collector = Self {
            tracker,
            input,
            pending: Vec::new(),
            run: Uuid::new_v4().simple().to_string(),
        };
        collector.sample()?;
        Ok(collector)
    }

    fn sample(&mut self) -> Result<()> {
        let Some(input) = &self.input else {
            return Ok(());
        };
        let session = input::locked();
        let (idle, mut events, mut error) = input.take();
        if let Err(ref locked_error) = session {
            error = Some(format!("读取 Windows 会话状态：{locked_error:#}"));
        }
        self.pending.append(&mut events);
        if self.pending.len() > 32_768 {
            self.pending.truncate(32_768);
            error = Some("键鼠事件缓冲已满，部分事件未记录".into());
        }
        self.tracker.sample(
            &Sample {
                at: now(),
                mono: input::monotonic(),
                idle: idle.unwrap_or(f64::from(self.tracker.settings().idle_minutes) * 60.0),
                locked: session.unwrap_or(false),
                error: error.as_deref(),
                run: &self.run,
            },
            &self.pending,
        )?;
        self.pending.clear();
        Ok(())
    }

    pub fn pause(&mut self, pause: bool) -> Result<Value> {
        if pause && let Some(input) = &self.input {
            input.set_recording(false);
        }
        let outcome = (|| {
            self.sample()?;
            if self.tracker.settings().paused != pause {
                self.tracker.pause(pause)?;
                self.sample()?;
            }
            Ok(self.tracker.status(now()))
        })();
        if let Some(input) = &self.input {
            input.set_recording(!self.tracker.settings().paused);
        }
        outcome
    }

    pub fn configure(&mut self, changes: Changes) -> Result<focus_time_core::tracker::Settings> {
        self.sample()?;
        let settings = self.tracker.configure(changes)?;
        self.sample()?;
        Ok(settings)
    }
}

pub(crate) struct Worker {
    stop: mpsc::Sender<()>,
    thread: Option<JoinHandle<()>>,
}

impl Worker {
    pub fn start(collector: Arc<Mutex<Collector>>, root: PathBuf) -> Result<Self> {
        let (stop, wait) = mpsc::channel();
        let thread = thread::Builder::new()
            .name("focus-collector".into())
            .spawn(move || {
                while let Err(mpsc::RecvTimeoutError::Timeout) =
                    wait.recv_timeout(Duration::from_secs(2))
                {
                    if let Err(error) = collector.lock().unwrap().sample() {
                        log(&root, &format!("采集写入失败：{error:#}"));
                    }
                }
                let mut collector = collector.lock().unwrap();
                if let Some(input) = &collector.input {
                    input.set_recording(false);
                }
                if let Err(error) = collector.sample() {
                    log(&root, &format!("退出时保存采集失败：{error:#}"));
                }
                collector.input.take();
            })?;
        Ok(Self {
            stop,
            thread: Some(thread),
        })
    }
}

impl Drop for Worker {
    fn drop(&mut self) {
        let _ = self.stop.send(());
        if let Some(thread) = self.thread.take() {
            let _ = thread.join();
        }
    }
}
