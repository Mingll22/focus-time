use std::{fs, path::Path};

use anyhow::Result;
use serde::{Deserialize, Serialize};

#[derive(Clone, Copy, Debug, Default, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum Style {
    #[default]
    Dark,
    Light,
    Green,
}

#[derive(Clone, Copy, Debug, Default, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum Position {
    #[default]
    TopLeft,
    TopCenter,
    TopRight,
    BottomLeft,
    BottomCenter,
    BottomRight,
}

#[derive(Clone, Copy, Debug, Default, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum Size {
    Small,
    #[default]
    Medium,
    Large,
}

#[derive(Clone, Copy, Debug, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Indicator {
    pub enabled: bool,
    pub style: Style,
    pub position: Position,
    pub size: Size,
}

impl Indicator {
    pub fn read_legacy(path: &Path) -> Result<Self> {
        match fs::read(path) {
            Ok(settings) => Ok(serde_json::from_slice(&settings)?),
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(Self::default()),
            Err(error) => Err(error.into()),
        }
    }

    pub fn colors(self) -> (u32, u32) {
        match self.style {
            Style::Dark => (0x292e25, 0xf6f8f5),
            Style::Light => (0xf2f6f3, 0x2a3320),
            Style::Green => (0x506b23, 0xffffff),
        }
    }

    pub fn dimensions(self) -> (i32, i32) {
        match self.size {
            Size::Small => (174, 32),
            Size::Medium => (208, 42),
            Size::Large => (248, 54),
        }
    }

    pub fn font_size(self) -> i32 {
        match self.size {
            Size::Small => 13,
            Size::Medium => 16,
            Size::Large => 19,
        }
    }

    pub fn position(
        self,
        available: windows_sys::Win32::Foundation::RECT,
        width: i32,
        height: i32,
        margin: i32,
    ) -> (i32, i32) {
        use Position::*;
        let x = match self.position {
            TopLeft | BottomLeft => available.left + margin,
            TopCenter | BottomCenter => (available.left + available.right - width) / 2,
            TopRight | BottomRight => available.right - width - margin,
        };
        let y = match self.position {
            TopLeft | TopCenter | TopRight => available.top + margin,
            BottomLeft | BottomCenter | BottomRight => available.bottom - height - margin,
        };
        (x, y)
    }
}
