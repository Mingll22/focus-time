use anyhow::Result;
use focus_time_core::timeline::Timeline;
use serde::{Deserialize, Serialize};
use tauri::{
    AppHandle, Manager,
    menu::{Menu, MenuBuilder, MenuItemBuilder},
};

const SETTING: &str = "ui_language";

#[derive(Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
pub(super) enum Language {
    #[default]
    #[serde(rename = "zh-CN")]
    Chinese,
    #[serde(rename = "en")]
    English,
}

impl Language {
    pub(super) fn load(store: &Timeline) -> Result<Self> {
        Ok(store.option(SETTING)?.unwrap_or_default())
    }

    pub(super) fn code(self) -> &'static str {
        self.text("zh-CN", "en")
    }

    pub(super) fn text<'a>(self, chinese: &'a str, english: &'a str) -> &'a str {
        match self {
            Self::Chinese => chinese,
            Self::English => english,
        }
    }

    pub(super) fn tray_menu(self, app: &AppHandle) -> Result<Menu<tauri::Wry>> {
        let open =
            MenuItemBuilder::with_id("open", self.text("打开 Focus Time", "Open Focus Time"))
                .build(app)?;
        let screenshot =
            MenuItemBuilder::with_id("capture", self.text("截图", "Take screenshot")).build(app)?;
        let pin = MenuItemBuilder::with_id("pin", self.text("截图并置顶", "Capture and pin"))
            .build(app)?;
        let quit =
            MenuItemBuilder::with_id("quit", self.text("退出 Focus Time", "Quit Focus Time"))
                .build(app)?;
        Ok(MenuBuilder::new(app)
            .items(&[&open, &screenshot, &pin])
            .separator()
            .item(&quit)
            .build()?)
    }

    pub(super) fn save(self, store: &Timeline, app: &AppHandle) -> Result<()> {
        let menu = self.tray_menu(app)?;
        store.set_option(SETTING, self)?;
        *app.state::<super::State>().ui_language.lock().unwrap() = self;
        if let Some(tray) = app.tray_by_id("focus-time")
            && let Err(error) = tray.set_menu(Some(menu))
        {
            super::log(store.root(), &format!("更新托盘语言失败：{error}"));
        }
        Ok(())
    }
}
