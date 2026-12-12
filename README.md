# Focus Time

简体中文 · [English](README.en.md)

Focus Time 是一款轻量的 Windows 本地工具。它在托盘后台记录电脑活动，帮助你回顾每天的专注时间和长期趋势。截图、已有图片和 Markdown 笔记可保存在同一个时间轴里，随时搜索、整理或导出。数据保存在本机，Web 服务和 MCP 可按需开启。

[下载安装包](https://github.com/Mingll22/focus-time/releases) · [使用指南](docs/USAGE.md) · [参与开发](CONTRIBUTING.md)

## 功能

| 功能 | 可以做什么 |
| --- | --- |
| 专注记录 | 根据键鼠活动、离开阈值、锁屏和手动暂停推算活动时段。查看每日目标、当天时间轴和分时段统计。 |
| 历史分析 | 按日期范围查看总时长、日均时长、活跃天数和最长连续专注。用半年热力图选日，查看趋势和各小时的专注分布。 |
| 截图与标注 | 用全局快捷键截取窗口或自选区域，可添加标注、备注和标签。确认时保存到时间轴并复制到剪贴板，也可临时置顶便于对照。 |
| 截图时间轴 | 在同一个时间轴管理截图、导入的图片和纯文字笔记。支持筛选、搜索、继续编辑和批量导出。[查看使用流程](#截图时间轴) |
| 输入活动 | 查看键盘输入、鼠标点击和滚轮次数，筛选和搜索最近的输入事件。 |
| 数据管理与连接 | 导出 CSV 统计、备份完整数据集和导入旧版记录。可单独开启本机 Web 服务或 MCP，MCP 用于读取和管理截图时间轴。 |
| 界面语言 | 在简体中文和 English 之间切换，托盘菜单和截图工具栏随应用语言更新。 |

专注时长是根据电脑活动估算的时间。[查看计时口径](docs/DATA.md#计时口径)

## 界面截图

以下是 Windows 客户端的局部截图，使用独立预览中的示例数据。

### 截图时间轴

- **截图并保存**。在任意应用中按 `Ctrl+Alt+Shift+S` 截取窗口或自选区域。可以先画框、加箭头或文字，再填写备注和选择标签。点 ✓ 或按 Enter 确认后，截图会保存到时间轴，并复制到剪贴板。
- **添加已有图片或笔记**。在「截图 → 新建记录」选择或拖入已有图片，也可以只写一条 Markdown 备注。点右上角 ✓ 保存草稿中的内容和标签。
- **找回和整理记录**。按日期或标签筛选，也能搜索备注和通过标注工具添加的文字。打开记录可继续编辑备注和标注，选中多条可批量复制或导出为离线 HTML。

![截图时间轴左侧按日期列出图片和纯文字记录，右侧显示选中记录的标签、图片和 Markdown 备注](docs/screenshots/screenshot-timeline.png)

[查看截图快捷键、标注和批量导出的详细用法](docs/USAGE.md#windows-截图与时间轴)

### 统计分析

![统计分析页，包括专注指标、半年热力图和活动趋势](docs/screenshots/analysis.png)

### 每日记录

![单日专注指标、时段分布和记录时间轴](docs/screenshots/day-record.png)

## 快速开始

1. 在 [GitHub Releases](https://github.com/Mingll22/focus-time/releases) 下载 Windows x64 的 `Focus.Time_*_x64-setup.exe`。
2. 运行安装程序，然后从开始菜单打开 **Focus Time**。缺少 WebView2 时，安装程序会通过 Microsoft Evergreen 安装程序补齐。
3. 在「今天」查看记录；可从托盘打开窗口、启动截图或退出。在「设置 → 应用与窗口」配置开机自启动和关闭窗口的行为，在「设置 → 外观」切换应用语言。
4. 截图默认快捷键为 `Ctrl+Alt+Shift+S`，可在「设置 → 键盘」调整。[导入旧版数据](docs/USAGE.md#迁移旧数据)。

## 数据与隐私

数据库和截图默认保存在 `%LOCALAPPDATA%\com.mingll.focus-time`，由当前 Windows 用户本机管理。网页和 MCP 默认关闭，开启后仅在本机回环地址监听，MCP 需要授权值。键盘事件包含按键标识；分享日志、数据库或原始事件导出前，请按[数据与隐私](docs/DATA.md#数据与隐私)处理。

## 开发与许可证

Windows 客户端使用 Rust、Tauri 2、SQLite 和原生 HTML、CSS、JavaScript，截图选区和标注由 Windows 原生组件处理。

- [开发环境、构建和测试](docs/DEVELOPMENT.md)
- [安装、发布和备份](docs/OPERATIONS.md)
- [HTTP 与 MCP 接口](docs/API.md)
- [产品范围](PRODUCT.md) · [设计说明](DESIGN.md)

项目自有源码采用 [MIT 许可证](LICENSE)。随 Windows 安装包分发的依赖许可见[第三方许可声明](desktop/THIRD-PARTY-NOTICES.txt)。
