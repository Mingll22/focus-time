# Focus Time

[简体中文](README.md) · English

Focus Time is a lightweight Windows app for tracking how you spend time and keeping screenshots and Markdown notes together. It records activity from the system tray so you can review daily focus time and long-term trends. Screenshots, existing images, and notes live in a searchable local timeline. The web service and MCP are optional.

[Download Focus Time](https://github.com/Mingll22/focus-time/releases) · [User guide](docs/USAGE.md) · [Contributing](CONTRIBUTING.md)

## Features

| Feature | What you can do |
| --- | --- |
| Focus tracking | Estimate active time from keyboard and mouse activity, idle time, screen locks, and manual pauses. Check your daily goal, activity timeline, and time-of-day breakdown. |
| Historical analysis | Review total and average focus time, active days, and your longest uninterrupted session. Use the six-month heatmap to explore individual days and trends. |
| Screenshots and annotations | Capture a window or region with a global shortcut. Add annotations, a note, and a tag. Confirm to save to the timeline and copy to the clipboard, or pin the image for reference. |
| Screenshot timeline | Organize captures, imported images, and text-only notes together. Filter, search, edit, and export records in batches. [See how it works](#screenshot-timeline) |
| Input activity | View keyboard, mouse click, and scroll counts. Filter and search recent input events. |
| Data and integrations | Export statistics as CSV, back up your data, and import older records. Enable the local web service and MCP independently. Use MCP to read and manage the screenshot timeline. |
| App language | Switch between Simplified Chinese and English. The tray menu and screenshot toolbar follow the app language. |

Focus time is estimated from computer activity. See [how focus time is calculated](docs/DATA.md#计时口径).

## Screenshots

These Windows app screenshots use sample records from an isolated preview.

### Screenshot timeline

- **Capture and save.** Press `Ctrl+Alt+Shift+S` from any app to capture a window or custom region. Add shapes, arrows, or text, then write a note or choose a tag. Select ✓ or press Enter to save the capture to the timeline and copy it to the clipboard.
- **Add an existing image or note.** Open **Screenshots → New record** to select or drop in an image, or write a Markdown note on its own. Select ✓ in the top-right corner to save the draft and its tags.
- **Find and organize records.** Filter by date or tag, or search notes and annotation text. Reopen a record to edit its note or image annotations. Select multiple records to copy them or export them as an offline HTML page.

![Screenshot timeline listing image and text-only records by date, with tags, an image preview, and a Markdown note in the selected record](docs/screenshots/screenshot-timeline.png)

[Read the guide to screenshot shortcuts, annotations, and batch export (Chinese)](docs/USAGE.md#windows-截图与时间轴)

### Analysis

![Analysis showing focus statistics, the six-month heatmap, and activity trends](docs/screenshots/analysis.png)

### Daily overview

![Daily focus totals, activity by time of day, and the daily timeline](docs/screenshots/day-record.png)

## Quick start

1. Download the Windows x64 installer, `Focus.Time_*_x64-setup.exe`, from [GitHub Releases](https://github.com/Mingll22/focus-time/releases).
2. Run the installer and open **Focus Time** from the Start menu. If WebView2 is missing, setup installs it using the Microsoft Evergreen installer.
3. Open **Today** to review your activity. Use the system tray to open the main window, take a screenshot, or quit. In **Settings → App & window**, choose whether Focus Time starts with Windows and what happens when you close the main window. Change the app language under **Appearance**.
4. Press `Ctrl+Alt+Shift+S` to take a screenshot. Change the shortcut in the keyboard settings. See [how to import older records](docs/USAGE.md#迁移旧数据).

## Data and privacy

The database and screenshots are stored locally under `%LOCALAPPDATA%\com.mingll.focus-time` by default. The web and MCP services are off by default. When enabled, they listen on the local loopback interface, and MCP requires an access token. Keyboard events include key identifiers. Review [the data and privacy guide](docs/DATA.md#数据与隐私) before sharing logs, databases, or raw event exports.

## Development and license

The Windows client uses Rust, Tauri 2, SQLite, and plain HTML, CSS, and JavaScript, with a native Windows component for screenshot selection and annotations.

- [Development, building, and testing](docs/DEVELOPMENT.md)
- [Installation, releases, and backups](docs/OPERATIONS.md)
- [HTTP and MCP reference](docs/API.md)
- [Product scope](PRODUCT.md) · [Design](DESIGN.md)

The linked project documentation is currently available in Chinese.

Project source code is licensed under the [MIT License](LICENSE). See the [third-party notices](desktop/THIRD-PARTY-NOTICES.txt) for dependencies distributed with the Windows installer.
