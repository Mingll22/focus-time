use std::{
    cell::RefCell,
    io,
    mem::{size_of, zeroed},
    ptr::{null, null_mut},
    sync::{Arc, Mutex, mpsc},
    thread::{self, JoinHandle},
    time::Duration,
};

use anyhow::{Result, ensure};
use focus_time_core::{now, tracker::InputEvent};
use windows_sys::Win32::{
    Foundation::{LPARAM, LRESULT, WPARAM},
    System::{
        LibraryLoader::GetModuleHandleW,
        Performance::{QueryPerformanceCounter, QueryPerformanceFrequency},
        RemoteDesktop::{
            WTS_CURRENT_SESSION, WTS_SESSIONSTATE_LOCK, WTS_SESSIONSTATE_UNLOCK, WTSActive,
            WTSFreeMemory, WTSINFOEXW, WTSQuerySessionInformationW, WTSSessionInfoEx,
        },
        Threading::GetCurrentThreadId,
    },
    UI::WindowsAndMessaging::{
        CallNextHookEx, DispatchMessageW, GetMessageW, KBDLLHOOKSTRUCT, MSG, MSLLHOOKSTRUCT,
        PM_NOREMOVE, PeekMessageW, PostThreadMessageW, SetWindowsHookExW, TranslateMessage,
        UnhookWindowsHookEx, WH_KEYBOARD_LL, WH_MOUSE_LL, WM_KEYDOWN, WM_KEYUP, WM_LBUTTONDOWN,
        WM_LBUTTONUP, WM_MBUTTONDOWN, WM_MBUTTONUP, WM_MOUSEHWHEEL, WM_MOUSEWHEEL, WM_QUIT,
        WM_RBUTTONDOWN, WM_RBUTTONUP, WM_SYSKEYDOWN, WM_SYSKEYUP, WM_XBUTTONDOWN, WM_XBUTTONUP,
    },
};

const QUEUE_LIMIT: usize = 16_384;

#[derive(Default)]
struct State {
    recording: bool,
    last_activity: Option<f64>,
    events: Vec<InputEvent>,
    error: Option<String>,
    toggle: Option<Arc<dyn Fn(u32) + Send + Sync>>,
}

thread_local! {
    static STATE: RefCell<Option<Arc<Mutex<State>>>> = const { RefCell::new(None) };
}

pub struct Input {
    id: u32,
    thread: Option<JoinHandle<()>>,
    state: Arc<Mutex<State>>,
}

pub fn monotonic() -> f64 {
    static FREQUENCY: std::sync::OnceLock<f64> = std::sync::OnceLock::new();
    let frequency = *FREQUENCY.get_or_init(|| {
        let mut value = 0;
        unsafe { QueryPerformanceFrequency(&mut value) };
        value as f64
    });
    let mut counter = 0;
    unsafe { QueryPerformanceCounter(&mut counter) };
    counter as f64 / frequency
}

fn record(event: impl FnOnce(f64) -> InputEvent) {
    STATE.with_borrow(|slot| {
        if let Some(state) = slot
            && let Ok(mut state) = state.lock()
        {
            state.last_activity = Some(monotonic());
            if state.recording {
                if state.events.len() < QUEUE_LIMIT {
                    state.events.push(event(now()));
                } else {
                    state.error = Some("键鼠事件缓冲已满，部分事件未记录".into());
                }
            }
        }
    });
}

unsafe extern "system" fn keyboard(code: i32, message: WPARAM, address: LPARAM) -> LRESULT {
    let kind = match message as u32 {
        WM_KEYDOWN | WM_SYSKEYDOWN => Some("key_down"),
        WM_KEYUP | WM_SYSKEYUP => Some("key_up"),
        _ => None,
    };
    if code >= 0
        && let Some(kind) = kind
    {
        record(|at| {
            let packet = unsafe { &*(address as *const KBDLLHOOKSTRUCT) };
            InputEvent {
                at,
                kind,
                injected: packet.flags & 0x10 != 0,
                vk: Some(packet.vkCode),
                scan: Some(packet.scanCode),
                key: Some(key_name(packet.vkCode, packet.scanCode, packet.flags)),
                button: None,
                delta: None,
                flags: packet.flags,
            }
        });
    }
    if code >= 0 && matches!(message as u32, WM_KEYUP | WM_SYSKEYUP) {
        let key = unsafe { (*(address as *const KBDLLHOOKSTRUCT)).vkCode };
        if matches!(key, 0x14 | 0x90 | 0x91) {
            let toggle = STATE.with_borrow(|slot| {
                slot.as_ref()
                    .and_then(|state| state.lock().ok()?.toggle.clone())
            });
            if let Some(toggle) = toggle {
                toggle(key);
            }
        }
    }
    unsafe { CallNextHookEx(null_mut(), code, message, address) }
}

unsafe extern "system" fn mouse(code: i32, message: WPARAM, address: LPARAM) -> LRESULT {
    let (kind, button) = match message as u32 {
        WM_LBUTTONDOWN => ("mouse_left_down", Some("left")),
        WM_LBUTTONUP => ("mouse_left_up", Some("left")),
        WM_RBUTTONDOWN => ("mouse_right_down", Some("right")),
        WM_RBUTTONUP => ("mouse_right_up", Some("right")),
        WM_MBUTTONDOWN => ("mouse_middle_down", Some("middle")),
        WM_MBUTTONUP => ("mouse_middle_up", Some("middle")),
        WM_XBUTTONDOWN => ("mouse_extra_down", None),
        WM_XBUTTONUP => ("mouse_extra_up", None),
        WM_MOUSEWHEEL => ("mouse_wheel", None),
        WM_MOUSEHWHEEL => ("mouse_wheel_horizontal", None),
        _ => return unsafe { CallNextHookEx(null_mut(), code, message, address) },
    };
    if code >= 0 {
        record(|at| {
            let packet = unsafe { &*(address as *const MSLLHOOKSTRUCT) };
            let high = (packet.mouseData >> 16) as u16;
            let wheel = matches!(message as u32, WM_MOUSEWHEEL | WM_MOUSEHWHEEL);
            let button = button.map(str::to_owned).or_else(|| {
                (!wheel).then(|| {
                    if high == 3 {
                        "x1+x2".to_owned()
                    } else {
                        format!("x{high}")
                    }
                })
            });
            InputEvent {
                at,
                kind,
                injected: packet.flags & 1 != 0,
                vk: None,
                scan: None,
                key: None,
                button,
                delta: wheel.then_some(high as i16),
                flags: packet.flags,
            }
        });
    }
    unsafe { CallNextHookEx(null_mut(), code, message, address) }
}

impl Input {
    pub fn start(recording: bool, toggle: impl Fn(u32) + Send + Sync + 'static) -> Result<Self> {
        let state = Arc::new(Mutex::new(State {
            recording,
            toggle: Some(Arc::new(toggle)),
            ..State::default()
        }));
        let shared = state.clone();
        let (ready, receiver) = mpsc::sync_channel(1);
        let thread = thread::Builder::new()
            .name("focus-input".into())
            .spawn(move || {
                STATE.set(Some(shared.clone()));
                unsafe {
                    let module = GetModuleHandleW(null());
                    let keyboard = SetWindowsHookExW(WH_KEYBOARD_LL, Some(keyboard), module, 0);
                    if keyboard.is_null() {
                        let _ = ready.send(Err(io::Error::last_os_error()));
                        return;
                    }
                    let mouse = SetWindowsHookExW(WH_MOUSE_LL, Some(mouse), module, 0);
                    if mouse.is_null() {
                        let error = io::Error::last_os_error();
                        UnhookWindowsHookEx(keyboard);
                        let _ = ready.send(Err(error));
                        return;
                    }
                    let mut message: MSG = zeroed();
                    PeekMessageW(&mut message, null_mut(), 0, 0, PM_NOREMOVE);
                    if ready.send(Ok(GetCurrentThreadId())).is_ok() {
                        loop {
                            let result = GetMessageW(&mut message, null_mut(), 0, 0);
                            if result <= 0 {
                                if result < 0
                                    && let Ok(mut state) = shared.lock()
                                {
                                    state.error = Some(io::Error::last_os_error().to_string());
                                }
                                break;
                            }
                            TranslateMessage(&message);
                            DispatchMessageW(&message);
                        }
                    }
                    UnhookWindowsHookEx(mouse);
                    UnhookWindowsHookEx(keyboard);
                }
            })?;
        let id = receiver.recv_timeout(Duration::from_secs(5))??;
        Ok(Self {
            id,
            thread: Some(thread),
            state,
        })
    }

    pub fn set_recording(&self, recording: bool) {
        self.state.lock().unwrap().recording = recording;
    }

    pub fn take(&self) -> (Option<f64>, Vec<InputEvent>, Option<String>) {
        let mut state = self.state.lock().unwrap();
        let idle = state
            .last_activity
            .map(|last| (monotonic() - last).max(0.0));
        let events = std::mem::take(&mut state.events);
        let error = if self.thread.as_ref().is_some_and(JoinHandle::is_finished) {
            Some(
                state
                    .error
                    .clone()
                    .unwrap_or_else(|| "键鼠事件采集线程已停止".into()),
            )
        } else {
            state.error.take()
        };
        (idle, events, error)
    }
}

impl Drop for Input {
    fn drop(&mut self) {
        unsafe { PostThreadMessageW(self.id, WM_QUIT, 0, 0) };
        if let Some(thread) = self.thread.take() {
            let _ = thread.join();
        }
    }
}

pub fn locked() -> Result<bool> {
    let mut pointer = null_mut();
    let mut bytes = 0;
    let success = unsafe {
        WTSQuerySessionInformationW(
            null_mut(),
            WTS_CURRENT_SESSION,
            WTSSessionInfoEx,
            &mut pointer,
            &mut bytes,
        )
    };
    if success == 0 {
        return Err(io::Error::last_os_error().into());
    }
    let result = if bytes as usize >= size_of::<WTSINFOEXW>() && !pointer.is_null() {
        let info = unsafe { &*pointer.cast::<WTSINFOEXW>() };
        let session = unsafe { info.Data.WTSInfoExLevel1 };
        if info.Level == 1
            && matches!(
                session.SessionFlags as u32,
                WTS_SESSIONSTATE_LOCK | WTS_SESSIONSTATE_UNLOCK
            )
        {
            Some(
                session.SessionFlags as u32 == WTS_SESSIONSTATE_LOCK
                    || session.SessionState != WTSActive,
            )
        } else {
            None
        }
    } else {
        None
    };
    unsafe { WTSFreeMemory(pointer.cast()) };
    ensure!(result.is_some(), "Windows 会话状态未知");
    Ok(result.unwrap())
}

fn key_name(vk: u32, scan: u32, flags: u32) -> String {
    match vk {
        0x30..=0x39 | 0x41..=0x5a => char::from_u32(vk).unwrap().to_string(),
        0x70..=0x87 => format!("F{}", vk - 0x6f),
        0x60..=0x69 => format!("Numpad {}", vk - 0x60),
        0x0d if flags & 1 != 0 => "Numpad Enter".into(),
        0x10..=0x12 => {
            let right = if vk == 0x10 {
                scan == 0x36
            } else {
                flags & 1 != 0
            };
            format!(
                "{} {}",
                if right { "右" } else { "左" },
                ["Shift", "Ctrl", "Alt"][(vk - 0x10) as usize]
            )
        }
        _ => match vk {
            0x08 => "Backspace",
            0x09 => "Tab",
            0x0c => "Clear",
            0x0d => "Enter",
            0x13 => "Pause",
            0x14 => "Caps Lock",
            0x1b => "Esc",
            0x20 => "Space",
            0x21 => "Page Up",
            0x22 => "Page Down",
            0x23 => "End",
            0x24 => "Home",
            0x25 => "Left",
            0x26 => "Up",
            0x27 => "Right",
            0x28 => "Down",
            0x2c => "Print Screen",
            0x2d => "Insert",
            0x2e => "Delete",
            0x5b => "左 Win",
            0x5c => "右 Win",
            0x5d => "Menu",
            0x6a => "Numpad *",
            0x6b => "Numpad +",
            0x6c => "Numpad Separator",
            0x6d => "Numpad -",
            0x6e => "Numpad .",
            0x6f => "Numpad /",
            0x90 => "Num Lock",
            0x91 => "Scroll Lock",
            0xa0 => "左 Shift",
            0xa1 => "右 Shift",
            0xa2 => "左 Ctrl",
            0xa3 => "右 Ctrl",
            0xa4 => "左 Alt",
            0xa5 => "右 Alt",
            0xad => "Mute",
            0xae => "Volume Down",
            0xaf => "Volume Up",
            0xb0 => "Media Next",
            0xb1 => "Media Previous",
            0xb2 => "Media Stop",
            0xb3 => "Media Play/Pause",
            0xba => "OEM_1",
            0xbb => "OEM_PLUS",
            0xbc => "OEM_COMMA",
            0xbd => "OEM_MINUS",
            0xbe => "OEM_PERIOD",
            0xbf => "OEM_2",
            0xc0 => "OEM_3",
            0xdb => "OEM_4",
            0xdc => "OEM_5",
            0xdd => "OEM_6",
            0xde => "OEM_7",
            0xdf => "OEM_8",
            0xe2 => "OEM_102",
            _ => return format!("VK_0x{vk:02X}"),
        }
        .into(),
    }
}
