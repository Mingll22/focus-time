use std::{
    cell::RefCell,
    io,
    mem::size_of,
    ptr::{null, null_mut},
};

use anyhow::{Result, ensure};
use image::{ImageEncoder, RgbImage, codecs::png::PngEncoder};
use windows_sys::Win32::{
    Foundation::{HWND, LPARAM, LRESULT, POINT, RECT, WPARAM},
    Graphics::Gdi::{
        BI_RGB, BITMAPINFO, BITMAPINFOHEADER, BeginPaint, BitBlt, CAPTUREBLT, CreateCompatibleDC,
        CreateDIBSection, CreateFontW, CreateRoundRectRgn, CreateSolidBrush, DEFAULT_CHARSET,
        DIB_RGB_COLORS, DT_CENTER, DT_NOPREFIX, DT_SINGLELINE, DT_VCENTER, DeleteDC, DeleteObject,
        DrawTextW, EndPaint, FW_SEMIBOLD, FillRect, FrameRect, GetDC, InvalidateRect, PAINTSTRUCT,
        ReleaseDC, SRCCOPY, SelectObject, SetBkMode, SetTextColor, SetWindowRgn, StretchDIBits,
        TRANSPARENT, TextOutW,
    },
    System::LibraryLoader::GetModuleHandleW,
    UI::{
        HiDpi::{
            DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2, GetDpiForWindow,
            SetThreadDpiAwarenessContext,
        },
        Input::KeyboardAndMouse::{
            GetKeyState, ReleaseCapture, SetCapture, VK_DOWN, VK_ESCAPE, VK_LEFT, VK_RETURN,
            VK_RIGHT, VK_SHIFT, VK_UP,
        },
        WindowsAndMessaging::{
            CREATESTRUCTW, CreateWindowExW, DefWindowProcW, DestroyWindow, GWLP_USERDATA,
            GetClientRect, GetCursorPos, GetSystemMetrics, GetWindowLongPtrW, IDC_CROSS,
            LoadCursorW, RegisterClassW, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN, SM_XVIRTUALSCREEN,
            SM_YVIRTUALSCREEN, SW_SHOW, SetForegroundWindow, SetWindowLongPtrW, ShowWindow,
            WM_CLOSE, WM_KEYDOWN, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_MOUSEMOVE, WM_NCCREATE,
            WM_NCDESTROY, WM_PAINT, WM_RBUTTONDOWN, WNDCLASSW, WS_EX_TOOLWINDOW, WS_EX_TOPMOST,
            WS_OVERLAPPEDWINDOW, WS_POPUP,
        },
    },
};

use windows_sys::Win32::{
    Graphics::Gdi::{
        GetMonitorInfoW, MONITOR_DEFAULTTONEAREST, MONITORINFO, MonitorFromPoint, MonitorFromWindow,
    },
    UI::WindowsAndMessaging::{
        GetForegroundWindow, LWA_ALPHA, SW_SHOWNOACTIVATE, SWP_NOACTIVATE, SWP_NOZORDER,
        SetLayeredWindowAttributes, SetTimer, SetWindowPos, WM_TIMER, WS_EX_LAYERED,
        WS_EX_NOACTIVATE, WS_EX_TRANSPARENT,
    },
};

use super::{indicator::Indicator, wide};

struct Frame {
    width: i32,
    height: i32,
    pixels: Pixels,
}

enum Pixels {
    Desktop(Dib),
    Pinned(Vec<u8>),
}

struct Dib {
    bitmap: windows_sys::Win32::Graphics::Gdi::HBITMAP,
    data: std::ptr::NonNull<u8>,
    len: usize,
}

impl Drop for Dib {
    fn drop(&mut self) {
        unsafe { DeleteObject(self.bitmap) };
    }
}

fn info(width: i32, height: i32) -> BITMAPINFO {
    BITMAPINFO {
        bmiHeader: BITMAPINFOHEADER {
            biSize: size_of::<BITMAPINFOHEADER>() as u32,
            biWidth: width,
            biHeight: -height,
            biPlanes: 1,
            biBitCount: 32,
            biCompression: BI_RGB,
            ..Default::default()
        },
        ..Default::default()
    }
}

impl Frame {
    fn grab(width: i32, height: i32, x: i32, y: i32) -> Result<Self> {
        let pixels = i64::from(width) * i64::from(height);
        ensure!(
            width > 0 && height > 0 && pixels <= 64_000_000,
            "虚拟屏幕尺寸超出允许范围"
        );
        let frame = unsafe {
            let screen = GetDC(null_mut());
            if screen.is_null() {
                return Err(io::Error::last_os_error().into());
            }
            let dc = CreateCompatibleDC(screen);
            let mut data = null_mut();
            let bitmap = CreateDIBSection(
                screen,
                &info(width, height),
                DIB_RGB_COLORS,
                &mut data,
                null_mut(),
                0,
            );
            let result = if dc.is_null() || bitmap.is_null() || data.is_null() {
                Err(io::Error::last_os_error())
            } else {
                let original = SelectObject(dc, bitmap);
                let copied = !original.is_null()
                    && BitBlt(dc, 0, 0, width, height, screen, x, y, SRCCOPY | CAPTUREBLT) != 0
                    && windows_sys::Win32::Graphics::Gdi::GdiFlush() != 0;
                let result = if copied {
                    Ok(Dib {
                        bitmap,
                        data: std::ptr::NonNull::new(data.cast::<u8>()).unwrap(),
                        len: pixels as usize * 4,
                    })
                } else {
                    Err(io::Error::last_os_error())
                };
                SelectObject(dc, original);
                result
            };
            if result.is_err() && !bitmap.is_null() {
                DeleteObject(bitmap);
            }
            if !dc.is_null() {
                DeleteDC(dc);
            }
            ReleaseDC(null_mut(), screen);
            result?
        };
        Ok(Self {
            width,
            height,
            pixels: Pixels::Desktop(frame),
        })
    }

    fn pixels(&self) -> &[u8] {
        match &self.pixels {
            Pixels::Desktop(dib) => {
                // The selected bitmap is detached from the DC, flushed, and owned by this frame.
                unsafe { std::slice::from_raw_parts(dib.data.as_ptr(), dib.len) }
            }
            Pixels::Pinned(bytes) => bytes,
        }
    }

    fn crop(&self, rect: RECT) -> Result<RgbImage> {
        let width = rect.right - rect.left;
        let height = rect.bottom - rect.top;
        ensure!(width > 0 && height > 0, "请先选择截图区域");
        let mut rgb = Vec::with_capacity(width as usize * height as usize * 3);
        let pixels = self.pixels();
        for y in rect.top..rect.bottom {
            let start = ((y * self.width + rect.left) * 4) as usize;
            for pixel in pixels[start..start + width as usize * 4].chunks_exact(4) {
                rgb.extend([pixel[2], pixel[1], pixel[0]]);
            }
        }
        RgbImage::from_raw(width as u32, height as u32, rgb)
            .ok_or_else(|| anyhow::anyhow!("截图尺寸无效"))
    }
}

type Finished = Box<dyn FnOnce(Result<RgbImage>)>;

enum Content {
    Selection {
        origin: POINT,
        rect: Option<RECT>,
        drag: Option<(POINT, RECT, (i32, i32))>,
        finished: Option<Finished>,
    },
    Pin,
    Indicator(String, Indicator),
}

struct Window {
    frame: Option<Frame>,
    content: Content,
}

thread_local! {
    static TOAST: RefCell<HWND> = const { RefCell::new(null_mut()) };
    static ACTIVE: RefCell<HWND> = const { RefCell::new(null_mut()) };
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

pub fn select(finished: impl FnOnce(Result<RgbImage>) + 'static) -> Result<()> {
    if ACTIVE.with_borrow(|window| !window.is_null()) {
        return Ok(());
    }
    let _dpi = Dpi::physical();
    let (x, y, width, height) = unsafe {
        (
            GetSystemMetrics(SM_XVIRTUALSCREEN),
            GetSystemMetrics(SM_YVIRTUALSCREEN),
            GetSystemMetrics(SM_CXVIRTUALSCREEN),
            GetSystemMetrics(SM_CYVIRTUALSCREEN),
        )
    };
    let data = Window {
        frame: Some(Frame::grab(width, height, x, y)?),
        content: Content::Selection {
            origin: POINT { x, y },
            rect: None,
            drag: None,
            finished: Some(Box::new(finished)),
        },
    };
    let window = create("Focus Time 截图", data, WS_POPUP, x, y, width, height)?;
    ACTIVE.set(window);
    unsafe { SetForegroundWindow(window) };
    Ok(())
}

pub fn pin(image: RgbImage) -> Result<()> {
    let _dpi = Dpi::physical();
    let (width, height) = (image.width() as i32, image.height() as i32);
    let mut pixels = Vec::with_capacity(width as usize * height as usize * 4);
    for pixel in image.as_raw().chunks_exact(3) {
        pixels.extend([pixel[2], pixel[1], pixel[0], 0]);
    }
    let ratio = (960.0 / f64::from(width))
        .min(640.0 / f64::from(height))
        .min(1.0);
    create(
        "Focus Time 置顶",
        Window {
            frame: Some(Frame {
                width,
                height,
                pixels: Pixels::Pinned(pixels),
            }),
            content: Content::Pin,
        },
        WS_OVERLAPPEDWINDOW,
        90,
        90,
        (f64::from(width) * ratio) as i32,
        (f64::from(height) * ratio) as i32,
    )?;
    Ok(())
}

pub fn indicator(text: String, settings: Indicator) -> Result<()> {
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
        Window {
            frame: None,
            content: Content::Indicator(text, settings),
        },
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
        let rounding = scale_indicator(18, dpi);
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

pub fn encode(image: &RgbImage) -> Result<Vec<u8>> {
    let mut bytes = Vec::new();
    PngEncoder::new(&mut bytes).write_image(
        image.as_raw(),
        image.width(),
        image.height(),
        image::ExtendedColorType::Rgb8,
    )?;
    Ok(bytes)
}

fn create(title: &str, window: Window, style: u32, x: i32, y: i32, w: i32, h: i32) -> Result<HWND> {
    static CLASS: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    let class = wide("FocusTimeNativeCapture");
    let instance = unsafe { GetModuleHandleW(null()) };
    let registered = CLASS.get_or_init(|| unsafe {
        RegisterClassW(&WNDCLASSW {
            lpfnWndProc: Some(procedure),
            hInstance: instance,
            lpszClassName: class.as_ptr(),
            hCursor: LoadCursorW(null_mut(), IDC_CROSS),
            ..Default::default()
        }) != 0
    });
    ensure!(*registered, "无法注册 Windows 截图窗口");
    // Ownership transfers to the window in WM_NCCREATE. On failure before that
    // message the caller still owns the state.
    let toast = matches!(window.content, Content::Indicator(..));
    let mut state = Some(Box::new(window));
    let handle = unsafe {
        CreateWindowExW(
            WS_EX_TOOLWINDOW
                | WS_EX_TOPMOST
                | if toast {
                    WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TRANSPARENT
                } else {
                    0
                },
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
    if !toast {
        unsafe { ShowWindow(handle, SW_SHOW) };
    }
    Ok(handle)
}

fn selection_bounds(rect: RECT, frame: &Frame) -> RECT {
    RECT {
        left: rect.left.min(rect.right).clamp(0, frame.width),
        right: rect.left.max(rect.right).clamp(0, frame.width),
        top: rect.top.min(rect.bottom).clamp(0, frame.height),
        bottom: rect.top.max(rect.bottom).clamp(0, frame.height),
    }
}

fn pointer(origin: POINT) -> POINT {
    let mut point = POINT::default();
    unsafe { GetCursorPos(&mut point) };
    POINT {
        x: point.x - origin.x,
        y: point.y - origin.y,
    }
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
        ACTIVE.with_borrow_mut(|active| {
            if *active == window {
                *active = null_mut()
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
    if !matches!(
        message,
        WM_LBUTTONDOWN | WM_MOUSEMOVE | WM_LBUTTONUP | WM_KEYDOWN
    ) {
        return unsafe { DefWindowProcW(window, message, w, l) };
    }
    let state = unsafe { &mut *state };
    let Content::Selection {
        origin,
        rect,
        drag,
        finished,
    } = &mut state.content
    else {
        return unsafe { DefWindowProcW(window, message, w, l) };
    };
    let frame = state.frame.as_ref().unwrap();
    match message {
        WM_LBUTTONDOWN => {
            let start = pointer(*origin);
            let existing = *rect;
            *drag = Some(match existing {
                Some(old)
                    if start.x >= old.left - 8
                        && start.x <= old.right + 8
                        && start.y >= old.top - 8
                        && start.y <= old.bottom + 8 =>
                {
                    let edge = |point: i32, low: i32, high: i32| {
                        if (point - low).abs() <= 8 {
                            -1
                        } else if (point - high).abs() <= 8 {
                            1
                        } else {
                            0
                        }
                    };
                    (
                        start,
                        old,
                        (
                            edge(start.x, old.left, old.right),
                            edge(start.y, old.top, old.bottom),
                        ),
                    )
                }
                _ => (
                    start,
                    RECT {
                        left: start.x,
                        top: start.y,
                        right: start.x,
                        bottom: start.y,
                    },
                    (1, 1),
                ),
            });
            unsafe { SetCapture(window) };
        }
        WM_MOUSEMOVE | WM_LBUTTONUP => {
            if let Some((start, previous, (horizontal, vertical))) = *drag {
                let current = pointer(*origin);
                let (dx, dy) = (current.x - start.x, current.y - start.y);
                let next = if horizontal == 0 && vertical == 0 {
                    let dx = dx.clamp(-previous.left, frame.width - previous.right);
                    let dy = dy.clamp(-previous.top, frame.height - previous.bottom);
                    RECT {
                        left: previous.left + dx,
                        right: previous.right + dx,
                        top: previous.top + dy,
                        bottom: previous.bottom + dy,
                    }
                } else {
                    RECT {
                        left: previous.left + if horizontal < 0 { dx } else { 0 },
                        right: previous.right + if horizontal > 0 { dx } else { 0 },
                        top: previous.top + if vertical < 0 { dy } else { 0 },
                        bottom: previous.bottom + if vertical > 0 { dy } else { 0 },
                    }
                };
                *rect = Some(selection_bounds(next, frame));
                if message == WM_LBUTTONUP {
                    *drag = None;
                    unsafe { ReleaseCapture() };
                }
                unsafe { InvalidateRect(window, null(), 0) };
            }
        }
        WM_KEYDOWN => {
            if w == usize::from(VK_RETURN) {
                if let Some(rect) =
                    rect.filter(|rect| rect.right > rect.left && rect.bottom > rect.top)
                {
                    let image = frame.crop(rect);
                    let completion = finished.take();
                    unsafe { DestroyWindow(window) };
                    if let Some(completion) = completion {
                        completion(image);
                    }
                }
            } else if let Some(rect) = rect
                .as_mut()
                .filter(|rect| rect.right > rect.left && rect.bottom > rect.top)
            {
                let (dx, dy) = match w as u16 {
                    VK_LEFT => (-1, 0),
                    VK_RIGHT => (1, 0),
                    VK_UP => (0, -1),
                    VK_DOWN => (0, 1),
                    _ => return 0,
                };
                if unsafe { GetKeyState(VK_SHIFT as i32) } < 0 {
                    rect.right = (rect.right + dx).clamp(rect.left + 1, frame.width);
                    rect.bottom = (rect.bottom + dy).clamp(rect.top + 1, frame.height);
                } else {
                    let dx = dx.clamp(-rect.left, frame.width - rect.right);
                    let dy = dy.clamp(-rect.top, frame.height - rect.bottom);
                    rect.left += dx;
                    rect.right += dx;
                    rect.top += dy;
                    rect.bottom += dy;
                }
                unsafe { InvalidateRect(window, null(), 0) };
            }
        }
        _ => return unsafe { DefWindowProcW(window, message, w, l) },
    }
    0
}

fn paint(window: HWND, state: &Window) {
    unsafe {
        let mut painting = PAINTSTRUCT::default();
        let dc = BeginPaint(window, &mut painting);
        let mut client = RECT::default();
        GetClientRect(window, &mut client);
        if let Some(frame) = &state.frame {
            StretchDIBits(
                dc,
                0,
                0,
                client.right,
                client.bottom,
                0,
                0,
                frame.width,
                frame.height,
                frame.pixels().as_ptr().cast(),
                &info(frame.width, frame.height),
                DIB_RGB_COLORS,
                SRCCOPY,
            );
        }
        if let Content::Selection { rect, .. } = &state.content {
            let green = CreateSolidBrush(0x00577126);
            if let Some(rect) = rect {
                FrameRect(dc, rect, green);
                let inner = RECT {
                    left: rect.left + 1,
                    top: rect.top + 1,
                    right: rect.right - 1,
                    bottom: rect.bottom - 1,
                };
                FrameRect(dc, &inner, green);
            }
            let label = RECT {
                left: 20,
                top: 20,
                right: 390,
                bottom: 51,
            };
            FillRect(dc, &label, green);
            SetBkMode(dc, TRANSPARENT as i32);
            SetTextColor(dc, 0x00ffffff);
            let text = wide("拖动选择区域 · Enter 确认 · Esc 取消");
            TextOutW(dc, 27, 25, text.as_ptr(), (text.len() - 1) as i32);
            DeleteObject(green);
        }
        if let Content::Indicator(text, settings) = &state.content {
            let (background, ink) = settings.colors();
            let brush = CreateSolidBrush(background);
            FillRect(dc, &client, brush);
            DeleteObject(brush);
            SetBkMode(dc, TRANSPARENT as i32);
            SetTextColor(dc, ink);
            let font = CreateFontW(
                -scale_indicator(settings.font_size(), GetDpiForWindow(window)),
                0,
                0,
                0,
                FW_SEMIBOLD as i32,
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
            let text = wide(text);
            DrawTextW(
                dc,
                text.as_ptr(),
                (text.len() - 1) as i32,
                &mut client,
                DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX,
            );
            if !previous.is_null() {
                SelectObject(dc, previous);
                DeleteObject(font);
            }
        }
        EndPaint(window, &painting);
    }
}
