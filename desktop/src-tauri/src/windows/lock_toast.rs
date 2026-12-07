use std::{
    cell::RefCell,
    io,
    mem::size_of,
    ptr::{null, null_mut},
};

use anyhow::{Result, ensure};
use windows_sys::Win32::{
    Foundation::{HWND, LPARAM, LRESULT, POINT, RECT, WPARAM},
    Graphics::Gdi::{
        BeginPaint, CreateFontW, CreateRoundRectRgn, CreateSolidBrush, DEFAULT_CHARSET, DT_CENTER,
        DT_LEFT, DT_NOPREFIX, DT_RIGHT, DT_SINGLELINE, DT_VCENTER, DeleteObject, DrawTextW,
        EndPaint, FIXED, FW_NORMAL, FW_SEMIBOLD, FillRect, FillRgn, GDI_ERROR, GGO_METRICS,
        GLYPHMETRICS, GetGlyphOutlineW, GetMonitorInfoW, HDC, MAT2, MONITOR_DEFAULTTONEAREST,
        MONITORINFO, MonitorFromPoint, MonitorFromWindow, PAINTSTRUCT, SelectObject, SetBkMode,
        SetTextAlign, SetTextColor, SetWindowRgn, TA_BASELINE, TRANSPARENT, TextOutW,
    },
    System::LibraryLoader::GetModuleHandleW,
    UI::{
        HiDpi::{
            DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2, GetDpiForWindow,
            SetThreadDpiAwarenessContext,
        },
        Input::KeyboardAndMouse::VK_ESCAPE,
        WindowsAndMessaging::{
            CREATESTRUCTW, CreateWindowExW, DefWindowProcW, DestroyWindow, GWLP_USERDATA,
            GetClientRect, GetCursorPos, GetForegroundWindow, GetWindowLongPtrW, LWA_ALPHA,
            RegisterClassW, SW_SHOWNOACTIVATE, SWP_NOACTIVATE, SWP_NOZORDER,
            SetLayeredWindowAttributes, SetTimer, SetWindowLongPtrW, SetWindowPos, ShowWindow,
            WM_CLOSE, WM_KEYDOWN, WM_NCCREATE, WM_NCDESTROY, WM_PAINT, WM_RBUTTONDOWN, WM_TIMER,
            WNDCLASSW, WS_EX_LAYERED, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST,
            WS_EX_TRANSPARENT, WS_POPUP,
        },
    },
};

use super::{indicator::Indicator, wide};

pub enum LockKey {
    Caps,
    Num,
    Scroll,
}

impl LockKey {
    fn labels(&self) -> (&'static str, char) {
        match self {
            Self::Caps => ("Caps Lock", 'A'),
            Self::Num => ("Num Lock", '1'),
            Self::Scroll => ("Scroll Lock", '↕'),
        }
    }
}

struct Window {
    key: LockKey,
    on: bool,
    settings: Indicator,
}
thread_local! {
    static TOAST: RefCell<HWND> = const { RefCell::new(null_mut()) };
}

struct Dpi(windows_sys::Win32::UI::HiDpi::DPI_AWARENESS_CONTEXT);
impl Dpi {
    fn physical() -> Self {
        Self(unsafe { SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2) })
    }
}
impl Drop for Dpi {
    fn drop(&mut self) {
        if !self.0.is_null() {
            unsafe { SetThreadDpiAwarenessContext(self.0) };
        }
    }
}

pub fn show(key: LockKey, on: bool, settings: Indicator) -> Result<()> {
    let _dpi = Dpi::physical();
    let foreground = unsafe { GetForegroundWindow() };
    let monitor = if foreground.is_null() {
        let mut point = POINT::default();
        unsafe {
            GetCursorPos(&mut point);
            MonitorFromPoint(point, MONITOR_DEFAULTTONEAREST)
        }
    } else {
        unsafe { MonitorFromWindow(foreground, MONITOR_DEFAULTTONEAREST) }
    };
    let mut info = MONITORINFO {
        cbSize: size_of::<MONITORINFO>() as u32,
        ..Default::default()
    };
    if unsafe { GetMonitorInfoW(monitor, &mut info) } == 0 {
        return Err(io::Error::last_os_error().into());
    }
    let previous = TOAST.with_borrow(|toast| *toast);
    if !previous.is_null() {
        unsafe { DestroyWindow(previous) };
    }
    let (width, height) = settings.dimensions();
    let area = info.rcWork;
    let window = create(
        "Focus Time 锁定键",
        Window { key, on, settings },
        WS_POPUP,
        area.left,
        area.top,
        width,
        height,
    )?;
    unsafe {
        let dpi = GetDpiForWindow(window);
        let width = scale_indicator(width, dpi);
        let height = scale_indicator(height, dpi);
        let (x, y) = settings.position(area, width, height, scale_indicator(18, dpi));
        let rounding = scale_indicator(12, dpi);
        let region = CreateRoundRectRgn(0, 0, width, height, rounding, rounding);
        if !region.is_null() && SetWindowRgn(window, region, 0) == 0 {
            DeleteObject(region);
        }
        if SetWindowPos(
            window,
            null_mut(),
            x,
            y,
            width,
            height,
            SWP_NOACTIVATE | SWP_NOZORDER,
        ) == 0
            || SetLayeredWindowAttributes(window, 0, 255, LWA_ALPHA) == 0
            || SetTimer(window, 1, 1250, None) == 0
        {
            let error = io::Error::last_os_error();
            DestroyWindow(window);
            return Err(error.into());
        }
        TOAST.set(window);
        ShowWindow(window, SW_SHOWNOACTIVATE);
    }
    Ok(())
}

fn scale_indicator(value: i32, dpi: u32) -> i32 {
    (value * if dpi == 0 { 96 } else { dpi as i32 } + 48) / 96
}

fn create(title: &str, window: Window, style: u32, x: i32, y: i32, w: i32, h: i32) -> Result<HWND> {
    static CLASS: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    let class = wide("FocusTimeLockIndicator");
    let instance = unsafe { GetModuleHandleW(null()) };
    let registered = CLASS.get_or_init(|| unsafe {
        RegisterClassW(&WNDCLASSW {
            lpfnWndProc: Some(procedure),
            hInstance: instance,
            lpszClassName: class.as_ptr(),
            ..Default::default()
        }) != 0
    });
    ensure!(*registered, "无法注册 Windows 锁定键提示窗口");
    // Ownership transfers to the window in WM_NCCREATE. On failure before that
    // message the caller still owns the state.
    let mut state = Some(Box::new(window));
    let handle = unsafe {
        CreateWindowExW(
            WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TRANSPARENT,
            class.as_ptr(),
            wide(title).as_ptr(),
            style,
            x,
            y,
            w,
            h,
            null_mut(),
            null_mut(),
            instance,
            (&mut state as *mut Option<Box<Window>>).cast(),
        )
    };
    if handle.is_null() {
        return Err(io::Error::last_os_error().into());
    }
    Ok(handle)
}

unsafe extern "system" fn procedure(window: HWND, message: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    if message == WM_NCCREATE {
        let create = unsafe { &*(l as *const CREATESTRUCTW) };
        let state = unsafe { &mut *create.lpCreateParams.cast::<Option<Box<Window>>>() };
        if let Some(data) = state.take() {
            unsafe { SetWindowLongPtrW(window, GWLP_USERDATA, Box::into_raw(data) as isize) };
            return unsafe { DefWindowProcW(window, message, w, l) };
        }
        return 0;
    }
    let state = unsafe { GetWindowLongPtrW(window, GWLP_USERDATA) as *mut Window };
    if state.is_null() {
        return unsafe { DefWindowProcW(window, message, w, l) };
    }
    if message == WM_NCDESTROY {
        TOAST.with_borrow_mut(|toast| {
            if *toast == window {
                *toast = null_mut()
            }
        });
        unsafe {
            SetWindowLongPtrW(window, GWLP_USERDATA, 0);
            drop(Box::from_raw(state));
        }
        return unsafe { DefWindowProcW(window, message, w, l) };
    }
    if message == WM_PAINT {
        paint(window, unsafe { &*state });
        return 0;
    }
    if message == WM_CLOSE
        || message == WM_TIMER
        || message == WM_RBUTTONDOWN
        || (message == WM_KEYDOWN && w == usize::from(VK_ESCAPE))
    {
        unsafe { DestroyWindow(window) };
        return 0;
    }
    unsafe { DefWindowProcW(window, message, w, l) }
}

fn paint(window: HWND, state: &Window) {
    unsafe {
        let mut painting = PAINTSTRUCT::default();
        let dc = BeginPaint(window, &mut painting);
        let mut client = RECT::default();
        GetClientRect(window, &mut client);
        let Window { key, on, settings } = state;
        let (background, key_background, ink) = settings.colors();
        let brush = CreateSolidBrush(background);
        FillRect(dc, &client, brush);
        DeleteObject(brush);
        SetBkMode(dc, TRANSPARENT as i32);
        SetTextColor(dc, ink);
        let dpi = GetDpiForWindow(window);
        let scale = |value| scale_indicator(value, dpi);
        let (name, mark) = key.labels();
        let font = settings.font_size();
        let inset = scale(12);
        let key_size = client.bottom - 2 * inset;
        let key_rect = RECT {
            left: inset,
            top: inset,
            right: inset + key_size,
            bottom: inset + key_size,
        };
        let tile = CreateRoundRectRgn(
            key_rect.left,
            key_rect.top,
            key_rect.right,
            key_rect.bottom,
            scale(8),
            scale(8),
        );
        if !tile.is_null() {
            let brush = CreateSolidBrush(key_background);
            FillRgn(dc, tile, brush);
            DeleteObject(brush);
            DeleteObject(tile);
        }
        let text_rect = RECT {
            left: key_rect.right + inset,
            right: client.right - scale(16),
            ..client
        };
        draw_mark(dc, mark, key_rect, scale(font - 6));
        draw_label(dc, name, text_rect, scale(font / 2 + 5), FW_NORMAL, DT_LEFT);
        let status = if *on { "On" } else { "Off" };
        draw_label(dc, status, text_rect, scale(font), FW_SEMIBOLD, DT_RIGHT);
        EndPaint(window, &painting);
    }
}

fn draw_mark(dc: HDC, mark: char, mut rect: RECT, font_size: i32) {
    let mut utf16 = [0; 2];
    let glyph = mark.encode_utf16(&mut utf16);
    with_label_font(dc, font_size, FW_SEMIBOLD, || unsafe {
        let unit = FIXED { fract: 0, value: 1 };
        let identity = MAT2 {
            eM11: unit,
            eM22: unit,
            ..Default::default()
        };
        let mut metrics = GLYPHMETRICS::default();
        if GetGlyphOutlineW(
            dc,
            mark as u32,
            GGO_METRICS,
            &mut metrics,
            0,
            null_mut(),
            &identity,
        ) == GDI_ERROR as u32
        {
            DrawTextW(
                dc,
                glyph.as_ptr(),
                glyph.len() as i32,
                &mut rect,
                DT_CENTER | DT_VCENTER | DT_SINGLELINE,
            );
            return;
        }

        // Center the visible glyph instead of the font's advance and line box.
        let x = rect.left + (rect.right - rect.left - metrics.gmBlackBoxX as i32) / 2
            - metrics.gmptGlyphOrigin.x;
        let baseline = rect.top
            + (rect.bottom - rect.top - metrics.gmBlackBoxY as i32) / 2
            + metrics.gmptGlyphOrigin.y;
        let align = SetTextAlign(dc, TA_BASELINE);
        TextOutW(dc, x, baseline, glyph.as_ptr(), glyph.len() as i32);
        SetTextAlign(dc, align);
    });
}

fn draw_label(dc: HDC, text: &str, mut rect: RECT, font_size: i32, weight: u32, align: u32) {
    let text = wide(text);
    with_label_font(dc, font_size, weight, || unsafe {
        DrawTextW(
            dc,
            text.as_ptr(),
            (text.len() - 1) as i32,
            &mut rect,
            align | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX,
        );
    });
}

fn with_label_font(dc: HDC, font_size: i32, weight: u32, draw: impl FnOnce()) {
    unsafe {
        let font = CreateFontW(
            -font_size,
            0,
            0,
            0,
            weight as i32,
            0,
            0,
            0,
            DEFAULT_CHARSET as u32,
            0,
            0,
            0,
            0,
            wide("Segoe UI").as_ptr(),
        );
        let previous = if font.is_null() {
            null_mut()
        } else {
            SelectObject(dc, font)
        };
        draw();
        if !font.is_null() {
            if !previous.is_null() {
                SelectObject(dc, previous);
            }
            DeleteObject(font);
        }
    }
}
