# Focus Time

[简体中文](README.md) · English

Focus Time is a local Windows app that tracks computer activity, helps you review focused time, and keeps screenshots and notes organized. It can run in the system tray so you can check your progress when you need it.

[Download Focus Time](https://github.com/Mingll22/focus-time/releases) · [User guide](docs/USAGE.md) · [Contributing](CONTRIBUTING.md)

## Features

| Feature | What you can do |
| --- | --- |
| Focus tracking | Estimate active time from keyboard and mouse activity, idle time, screen locks, and manual pauses. Check your daily goal, activity timeline, and time-of-day breakdown. |
| Historical analysis | Review total and average focus time, active days, and your longest uninterrupted session. Use the six-month heatmap to explore individual days and trends. |
| Input activity | View keyboard, mouse click, and scroll counts. Filter and search recent input events. |
| App language | Switch between Simplified Chinese and English. The tray menu and screenshot toolbar follow the app language. |
| Screenshots and annotations | Capture a window or custom region with a global shortcut. Add freehand marks, shapes, arrows, text, and notes directly in the selection. Copy the result to the clipboard or pin it temporarily. |
| Screenshot timeline | Search saved screenshots and notes by keyword, date, or tag. Edit notes and annotations, copy multiple records, or export them as an offline HTML page. |
| Data and integrations | Export statistics as CSV, back up your data, and import records from the earlier Python version. Enable the local web service and MCP independently. Use MCP to read and manage the screenshot timeline. |

Focus time is estimated from computer activity. See [how focus time is calculated](docs/DATA.md#计时口径).

## Screenshots

These Windows app screenshots use sample records from an isolated preview.

![Analysis showing focus statistics, the six-month heatmap, and activity trends](docs/screenshots/analysis.png)

<details>
<summary>See the daily overview and screenshot timeline</summary>

![Daily focus totals, activity by time of day, and the daily timeline](docs/screenshots/day-record.png)
![Tagged screenshot records with an image preview and notes](docs/screenshots/screenshot-timeline.png)

</details>

## Quick start

1. Download the Windows x64 installer, `Focus.Time_*_x64-setup.exe`, from [GitHub Releases](https://github.com/Mingll22/focus-time/releases). If the repository is private, sign in with an authorized GitHub account.
2. Run the installer and open **Focus Time** from the Start menu. If WebView2 is missing, setup installs it using the Microsoft Evergreen installer.
3. Open **Today** to review your activity. Use the system tray to open the main window, take a screenshot, or quit. In **Settings → App & window**, choose whether Focus Time starts with Windows and what happens when you close the main window. Change the app language under **Appearance**.
4. Press `Ctrl+Alt+Shift+S` to take a screenshot. Change the shortcut in the keyboard settings. See [how to import records from the earlier Python version](docs/USAGE.md#迁移旧数据).

## Data and privacy

The database and screenshots are stored locally under `%LOCALAPPDATA%\com.mingll.focus-time` by default. The web and MCP services are off by default. When enabled, they listen on the local loopback interface, and MCP requires an access token. Keyboard events include key identifiers. Review [the data and privacy guide](docs/DATA.md#数据与隐私) before sharing logs, databases, or raw event exports.

## Development and license

The Windows client uses Rust, Tauri 2, SQLite, and plain HTML, CSS, and JavaScript. The earlier Python version is available for data migration, behavior comparisons, and rollback.

- [Development, building, and testing](docs/DEVELOPMENT.md)
- [Installation, releases, backups, and rollback](docs/OPERATIONS.md)
- [HTTP and MCP reference](docs/API.md)
- [Product scope](PRODUCT.md) · [Design](DESIGN.md)

The linked project documentation is currently available in Chinese.

Project source code is licensed under the [MIT License](LICENSE). See the [third-party notices](desktop/THIRD-PARTY-NOTICES.txt) for dependencies distributed with the Windows installer.
