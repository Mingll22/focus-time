use std::{mem::size_of, ptr::null_mut};

use windows_sys::Win32::{
    Foundation::{HWND, LPARAM, POINT, RECT},
    Graphics::{
        Dwm::{DWMWA_CLOAKED, DWMWA_EXTENDED_FRAME_BOUNDS, DwmGetWindowAttribute},
        Gdi::{
            AC_SRC_OVER, AlphaBlend, BLENDFUNCTION, CreateCompatibleDC, CreateDIBSection,
            CreateSolidBrush, DIB_RGB_COLORS, DT_CENTER, DT_SINGLELINE, DT_VCENTER, DeleteDC,
            DeleteObject, DrawTextW, FillRect, FrameRect, GetMonitorInfoW, HDC,
            MONITOR_DEFAULTTONEAREST, MONITORINFO, MonitorFromPoint, SelectObject, SetBkMode,
            SetTextColor, TRANSPARENT,
        },
    },
    UI::WindowsAndMessaging::{
        EnumWindows, GWL_EXSTYLE, GetClassNameW, GetCursorPos, GetShellWindow, GetWindowLongPtrW,
        GetWindowRect, IsIconic, IsWindowVisible, WS_EX_LAYERED, WS_EX_TRANSPARENT,
    },
};

use super::{info, wide};

const HANDLE_SIZE: i32 = 9;
const WIDTH_BADGE: i32 = 124;
const HEIGHT_BADGE: i32 = 24;
const GAP: i32 = 8;
const INK: u32 = 0x2c3a19;
const PANEL: u32 = 0xf4f7f1;
const OUTLINE: u32 = 0xb8da9c;

pub(super) struct Selection {
    origin: POINT,
    canvas: RECT,
    windows: Vec<RECT>,
    rect: RECT,
    selected: bool,
    drag: Option<Drag>,
}

struct Drag {
    start: POINT,
    original: RECT,
    mode: Gesture,
    moved: bool,
}

#[derive(Clone, Copy)]
enum Gesture {
    Select(RECT),
    Move,
    Resize(i32, i32),
}

impl Selection {
    pub(super) fn new(origin: POINT, width: i32, height: i32) -> Self {
        let mut selection = Self {
            origin,
            canvas: RECT {
                right: width,
                bottom: height,
                ..RECT::default()
            },
            windows: desktop_windows(),
            rect: RECT::default(),
            selected: false,
            drag: None,
        };
        selection.rect = selection.preview_at(cursor());
        selection
    }

    pub(super) fn accepted(&self) -> Option<RECT> {
        (self.selected && self.drag.is_none()).then_some(self.rect)
    }

    pub(super) fn press(&mut self) {
        let cursor = cursor();
        let point = self.local_point(cursor);
        let handle = self
            .selected
            .then(|| handles(self.rect).find(|(rect, _, _)| contains(*rect, point)))
            .flatten();
        let mode = if let Some((_, x, y)) = handle {
            Gesture::Resize(x, y)
        } else if self.selected && contains(self.rect, point) {
            Gesture::Move
        } else {
            Gesture::Select(if self.selected {
                self.rect
            } else {
                self.preview_at(cursor)
            })
        };
        self.drag = Some(Drag {
            start: point,
            original: self.rect,
            mode,
            moved: false,
        });
    }

    pub(super) fn motion(&mut self, released: bool) -> bool {
        let cursor = cursor();
        let point = self.local_point(cursor);
        let previous = self.rect;
        if let Some(drag) = &mut self.drag {
            let dx = point.x - drag.start.x;
            let dy = point.y - drag.start.y;
            drag.moved |= dx.abs() >= 3 || dy.abs() >= 3;
            self.rect = match drag.mode {
                Gesture::Select(click) if !drag.moved => click,
                Gesture::Select(_) => {
                    let start = drag.start;
                    let left = start.x.min(point.x).clamp(0, self.canvas.right - 1);
                    let top = start.y.min(point.y).clamp(0, self.canvas.bottom - 1);
                    RECT {
                        left,
                        top,
                        right: start.x.max(point.x).clamp(left + 1, self.canvas.right),
                        bottom: start.y.max(point.y).clamp(top + 1, self.canvas.bottom),
                    }
                }
                Gesture::Move => moved(drag.original, self.canvas, dx, dy),
                Gesture::Resize(x, y) => resized(drag.original, self.canvas, x, y, dx, dy),
            };
            if released {
                self.selected = true;
                self.drag = None;
                return true;
            }
        } else if !self.selected {
            self.rect = self.preview_at(cursor);
        }
        !same_area(previous, self.rect)
    }

    pub(super) fn release_capture(&mut self) -> bool {
        let Some(drag) = self.drag.take() else {
            return false;
        };
        self.rect = drag.original;
        true
    }

    pub(super) fn nudge(&mut self, dx: i32, dy: i32, resize: bool) -> bool {
        let Some(rect) = self.accepted() else {
            return false;
        };
        self.rect = if resize {
            resized(rect, self.canvas, 1, 1, dx, dy)
        } else {
            moved(rect, self.canvas, dx, dy)
        };
        !same_area(rect, self.rect)
    }

    pub(super) fn paint(&self, dc: HDC) {
        let rect = self.rect;
        dim_outside(dc, self.canvas, rect);
        unsafe {
            let outline = CreateSolidBrush(OUTLINE);
            FrameRect(dc, &rect, outline);
            FrameRect(
                dc,
                &RECT {
                    left: rect.left + 1,
                    top: rect.top + 1,
                    right: rect.right - 1,
                    bottom: rect.bottom - 1,
                },
                outline,
            );
            DeleteObject(outline);
        }
        let moved = self.drag.as_ref().is_some_and(|drag| drag.moved);
        if !self.selected && !moved {
            return;
        }
        unsafe {
            let dark = CreateSolidBrush(INK);
            let left = rect.left.min((self.canvas.right - WIDTH_BADGE).max(0));
            let top = if rect.top >= HEIGHT_BADGE + GAP {
                rect.top - HEIGHT_BADGE - GAP
            } else {
                rect.top + GAP
            };
            let mut badge = RECT {
                left,
                top,
                right: left + WIDTH_BADGE,
                bottom: top + HEIGHT_BADGE,
            };
            FillRect(dc, &badge, dark);
            SetBkMode(dc, TRANSPARENT as i32);
            SetTextColor(dc, 0xffffff);
            let text = wide(format!(
                "{} × {}",
                rect.right - rect.left,
                rect.bottom - rect.top
            ));
            DrawTextW(
                dc,
                text.as_ptr(),
                (text.len() - 1) as i32,
                &mut badge,
                DT_SINGLELINE | DT_CENTER | DT_VCENTER,
            );
            if self.selected && !moved {
                let light = CreateSolidBrush(PANEL);
                for (handle, _, _) in handles(rect) {
                    FillRect(dc, &handle, light);
                    FrameRect(dc, &handle, dark);
                }
                DeleteObject(light);
            }
            DeleteObject(dark);
        }
    }

    fn local_point(&self, point: POINT) -> POINT {
        POINT {
            x: point.x - self.origin.x,
            y: point.y - self.origin.y,
        }
    }

    fn preview_at(&self, point: POINT) -> RECT {
        let bounds = self
            .windows
            .iter()
            .copied()
            .find(|&rect| contains(rect, point))
            .or_else(|| monitor_area(point));
        if let Some(rect) = bounds {
            RECT {
                left: (rect.left - self.origin.x).clamp(0, self.canvas.right - 1),
                top: (rect.top - self.origin.y).clamp(0, self.canvas.bottom - 1),
                right: (rect.right - self.origin.x).clamp(1, self.canvas.right),
                bottom: (rect.bottom - self.origin.y).clamp(1, self.canvas.bottom),
            }
        } else {
            self.canvas
        }
    }
}

fn cursor() -> POINT {
    let mut point = POINT::default();
    unsafe { GetCursorPos(&mut point) };
    point
}

fn monitor_area(point: POINT) -> Option<RECT> {
    let mut info = MONITORINFO {
        cbSize: size_of::<MONITORINFO>() as u32,
        ..Default::default()
    };
    let monitor = unsafe { MonitorFromPoint(point, MONITOR_DEFAULTTONEAREST) };
    (unsafe { GetMonitorInfoW(monitor, &mut info) } != 0).then_some(info.rcMonitor)
}

fn contains(rect: RECT, point: POINT) -> bool {
    point.x >= rect.left && point.x < rect.right && point.y >= rect.top && point.y < rect.bottom
}

fn same_area(a: RECT, b: RECT) -> bool {
    (a.left, a.top, a.right, a.bottom) == (b.left, b.top, b.right, b.bottom)
}

fn moved(rect: RECT, canvas: RECT, dx: i32, dy: i32) -> RECT {
    let dx = dx.clamp(-rect.left, canvas.right - rect.right);
    let dy = dy.clamp(-rect.top, canvas.bottom - rect.bottom);
    RECT {
        left: rect.left + dx,
        right: rect.right + dx,
        top: rect.top + dy,
        bottom: rect.bottom + dy,
    }
}

fn resized(mut rect: RECT, canvas: RECT, x: i32, y: i32, dx: i32, dy: i32) -> RECT {
    if x < 0 {
        rect.left = (rect.left + dx).clamp(0, rect.right - 1);
    } else if x > 0 {
        rect.right = (rect.right + dx).clamp(rect.left + 1, canvas.right);
    }
    if y < 0 {
        rect.top = (rect.top + dy).clamp(0, rect.bottom - 1);
    } else if y > 0 {
        rect.bottom = (rect.bottom + dy).clamp(rect.top + 1, canvas.bottom);
    }
    rect
}

fn handles(rect: RECT) -> impl Iterator<Item = (RECT, i32, i32)> {
    let width = HANDLE_SIZE.min(rect.right - rect.left);
    let height = HANDLE_SIZE.min(rect.bottom - rect.top);
    let xs = [
        rect.left,
        (rect.left + rect.right - width) / 2,
        rect.right - width,
    ];
    let ys = [
        rect.top,
        (rect.top + rect.bottom - height) / 2,
        rect.bottom - height,
    ];
    xs.into_iter().enumerate().flat_map(move |(column, left)| {
        ys.into_iter().enumerate().filter_map(move |(row, top)| {
            (row != 1 || column != 1).then_some((
                RECT {
                    left,
                    top,
                    right: left + width,
                    bottom: top + height,
                },
                column as i32 - 1,
                row as i32 - 1,
            ))
        })
    })
}

fn desktop_windows() -> Vec<RECT> {
    let mut bounds = Vec::<RECT>::new();
    // EnumWindows reports top-level windows in stacking order before our overlay exists.
    unsafe {
        EnumWindows(
            Some(record_window),
            (&mut bounds as *mut Vec<RECT>) as LPARAM,
        )
    };
    bounds
}

unsafe extern "system" fn record_window(window: HWND, parameter: LPARAM) -> i32 {
    unsafe {
        if IsWindowVisible(window) == 0 || IsIconic(window) != 0 || window == GetShellWindow() {
            return 1;
        }
        let style = GetWindowLongPtrW(window, GWL_EXSTYLE) as u32;
        let click_through = WS_EX_LAYERED | WS_EX_TRANSPARENT;
        if style & click_through == click_through {
            return 1;
        }
        let mut class = [0; 64];
        let length = GetClassNameW(window, class.as_mut_ptr(), class.len() as i32);
        if matches!(
            String::from_utf16_lossy(&class[..length as usize]).as_str(),
            "Progman" | "WorkerW" | "Shell_TrayWnd" | "Shell_SecondaryTrayWnd"
        ) {
            return 1;
        }
        let mut cloaked = 0u32;
        if DwmGetWindowAttribute(
            window,
            DWMWA_CLOAKED as u32,
            (&mut cloaked as *mut u32).cast(),
            size_of::<u32>() as u32,
        ) >= 0
            && cloaked != 0
        {
            return 1;
        }
        let mut rect = RECT::default();
        let measured = DwmGetWindowAttribute(
            window,
            DWMWA_EXTENDED_FRAME_BOUNDS as u32,
            (&mut rect as *mut RECT).cast(),
            size_of::<RECT>() as u32,
        ) >= 0
            || GetWindowRect(window, &mut rect) != 0;
        if measured && rect.left < rect.right && rect.top < rect.bottom {
            (&mut *(parameter as *mut Vec<RECT>)).push(rect);
        }
    }
    1
}

fn dim_outside(dc: HDC, canvas: RECT, clear: RECT) {
    let mut color = null_mut();
    unsafe {
        let bitmap = CreateDIBSection(dc, &info(1, 1), DIB_RGB_COLORS, &mut color, null_mut(), 0);
        if bitmap.is_null() {
            return;
        }
        let source = CreateCompatibleDC(dc);
        if !source.is_null() {
            color.cast::<u32>().write(0x121e19);
            let previous = SelectObject(source, bitmap);
            let blend = BLENDFUNCTION {
                BlendOp: AC_SRC_OVER as u8,
                SourceConstantAlpha: 138,
                ..Default::default()
            };
            for (x, y, width, height) in [
                (0, 0, canvas.right, clear.top),
                (0, clear.bottom, canvas.right, canvas.bottom - clear.bottom),
                (0, clear.top, clear.left, clear.bottom - clear.top),
                (
                    clear.right,
                    clear.top,
                    canvas.right - clear.right,
                    clear.bottom - clear.top,
                ),
            ] {
                if width > 0 && height > 0 {
                    AlphaBlend(dc, x, y, width, height, source, 0, 0, 1, 1, blend);
                }
            }
            SelectObject(source, previous);
            DeleteDC(source);
        }
        DeleteObject(bitmap);
    }
}
