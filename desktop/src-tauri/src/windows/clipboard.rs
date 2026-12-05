use std::{
    fmt::Write,
    io::{self, Cursor},
    ptr::copy_nonoverlapping,
    thread,
    time::Duration,
};

use anyhow::{Result, ensure};
use base64::{Engine, engine::general_purpose::STANDARD};
use focus_time_core::timeline::{Node, Timeline, escape_html};
use image::{DynamicImage, ImageFormat};
use windows_sys::Win32::{
    Foundation::{GlobalFree, HGLOBAL, HWND},
    System::{
        DataExchange::{
            CloseClipboard, EmptyClipboard, OpenClipboard, RegisterClipboardFormatW,
            SetClipboardData,
        },
        Memory::{GMEM_MOVEABLE, GlobalAlloc, GlobalLock, GlobalUnlock},
    },
};

use super::wide;

const CF_DIB: u32 = 8;
const CF_UNICODETEXT: u32 = 13;
const CF_HDROP: u32 = 15;

fn utf16(text: &str) -> Vec<u8> {
    wide(text).into_iter().flat_map(u16::to_le_bytes).collect()
}

fn format(name: &str) -> Result<u32> {
    let id = unsafe { RegisterClipboardFormatW(wide(name).as_ptr()) };
    if id == 0 {
        return Err(io::Error::last_os_error().into());
    }
    Ok(id)
}

struct ClipboardMemory(HGLOBAL);

impl ClipboardMemory {
    fn new(bytes: &[u8]) -> Result<Self> {
        let memory = Self(unsafe { GlobalAlloc(GMEM_MOVEABLE, bytes.len()) });
        if memory.0.is_null() {
            return Err(io::Error::last_os_error().into());
        }
        let destination = unsafe { GlobalLock(memory.0) };
        if destination.is_null() {
            return Err(io::Error::last_os_error().into());
        }
        unsafe {
            copy_nonoverlapping(bytes.as_ptr(), destination.cast(), bytes.len());
            GlobalUnlock(memory.0);
        }
        Ok(memory)
    }

    fn publish(mut self, format: u32) -> Result<()> {
        if unsafe { SetClipboardData(format, self.0) }.is_null() {
            return Err(io::Error::last_os_error().into());
        }
        self.0 = std::ptr::null_mut();
        Ok(())
    }
}

impl Drop for ClipboardMemory {
    fn drop(&mut self) {
        if !self.0.is_null() {
            unsafe { GlobalFree(self.0) };
        }
    }
}

struct Open;

impl Open {
    fn clipboard(owner: HWND) -> Result<Self> {
        for attempt in 0..5 {
            if unsafe { OpenClipboard(owner) } != 0 {
                return Ok(Self);
            }
            if attempt < 4 {
                thread::sleep(Duration::from_millis(12));
            }
        }
        Err(io::Error::last_os_error().into())
    }
}

impl Drop for Open {
    fn drop(&mut self) {
        unsafe { CloseClipboard() };
    }
}

fn append_rtf(rtf: &mut String, text: &str) {
    for unit in text.encode_utf16() {
        match unit {
            0x5c | 0x7b | 0x7d => {
                rtf.push('\\');
                rtf.push(char::from_u32(unit.into()).unwrap());
            }
            0x0a => rtf.push_str("\\par "),
            0x09 => rtf.push_str("\\tab "),
            0x20..=0x7e => rtf.push(char::from_u32(unit.into()).unwrap()),
            _ => {
                write!(rtf, "\\u{}?", unit as i16).unwrap();
            }
        }
    }
}

fn clipboard_html(fragment: &str) -> Vec<u8> {
    let head = "<html><body><!--StartFragment-->";
    let tail = "<!--EndFragment--></body></html>";
    let header = |a, b, c, d| {
        format!(
            "Version:1.0\r\nStartHTML:{a:010}\r\nEndHTML:{b:010}\r\nStartFragment:{c:010}\r\nEndFragment:{d:010}\r\n"
        )
    };
    let start = header(0, 0, 0, 0).len();
    let start_fragment = start + head.len();
    let end_fragment = start_fragment + fragment.len();
    format!(
        "{}{head}{fragment}{tail}\0",
        header(
            start,
            end_fragment + tail.len(),
            start_fragment,
            end_fragment
        )
    )
    .into_bytes()
}

pub fn copy(owner: HWND, timeline: &Timeline, nodes: &[Node]) -> Result<()> {
    let single = matches!(nodes, [node] if node.note.trim().is_empty() && node.url.is_some());
    let mut items = Vec::new();
    let mut text = Vec::new();
    let mut html = String::from("<div style=\"white-space:pre-wrap\">");
    let mut rtf = String::from("{\\rtf1\\ansi\\uc1 ");
    let mut image_bytes = 0;
    for node in nodes {
        if !node.note.trim().is_empty() {
            let note = node.note.replace("\r\n", "\n").replace('\r', "\n");
            text.push(note.clone());
            html.push_str(&escape_html(&note).replace('\n', "<br>"));
            html.push_str("<br>");
            append_rtf(&mut rtf, &note);
            rtf.push_str("\\par ");
        }
        if let Some(path) = &node.path {
            let (mime, bytes) = timeline.image(&node.id, None)?;
            let image = image::load_from_memory(&bytes)?;
            let png = if mime == "image/png" {
                bytes
            } else {
                encode(&image, ImageFormat::Png)?
            };
            image_bytes += png.len();
            ensure!(
                image_bytes <= 32 * 1024 * 1024,
                "图文复制的图片数据超过 32 MiB，请分段复制"
            );
            let width = image.width().min(600);
            let height =
                ((u64::from(width) * u64::from(image.height())) / u64::from(image.width())).max(1);
            write!(
                html,
                "<img alt=\"\" width=\"{width}\" height=\"{height}\" src=\"data:image/png;base64,{}\"><br>",
                STANDARD.encode(&png)
            )?;
            write!(
                rtf,
                "{{\\pict\\pngblip\\picw{}\\pich{}\\picwgoal{}\\pichgoal{}\n",
                image.width(),
                image.height(),
                width * 15,
                height * 15
            )?;
            for byte in &png {
                write!(rtf, "{byte:02X}")?;
            }
            rtf.push_str("}\\par ");
            text.push(path.clone());
            if single {
                let mut hdrop = vec![0u8; 20];
                hdrop[..4].copy_from_slice(&20_u32.to_le_bytes());
                hdrop[16..20].copy_from_slice(&1_u32.to_le_bytes());
                hdrop.extend(utf16(node.windows_path.as_deref().unwrap_or(path)));
                hdrop.extend([0, 0]);
                let bmp = encode(&image, ImageFormat::Bmp)?;
                items.push((format("PNG")?, png));
                items.push((CF_DIB, bmp[14..].to_vec()));
                items.push((CF_HDROP, hdrop));
            }
        }
    }
    ensure!(!text.is_empty(), "所选记录没有可复制的内容");
    html.push_str("</div>");
    rtf.push_str("}\0");
    items.push((format("HTML Format")?, clipboard_html(&html)));
    items.push((format("Rich Text Format")?, rtf.into_bytes()));
    items.push((
        CF_UNICODETEXT,
        utf16(&text.join("\n").replace('\n', "\r\n")),
    ));

    let prepared = items
        .into_iter()
        .map(|(format, bytes)| Ok((format, ClipboardMemory::new(&bytes)?)))
        .collect::<Result<Vec<_>>>()?;
    let _open = Open::clipboard(owner)?;
    if unsafe { EmptyClipboard() } == 0 {
        return Err(io::Error::last_os_error().into());
    }
    for (format, memory) in prepared {
        memory.publish(format)?;
    }
    Ok(())
}

fn encode(image: &DynamicImage, format: ImageFormat) -> Result<Vec<u8>> {
    let mut bytes = Cursor::new(Vec::new());
    image.write_to(&mut bytes, format)?;
    Ok(bytes.into_inner())
}
