# Focus Time

简体中文 · [English](README.en.md)

Focus Time 是一个 Windows 本地应用，用于自动记录电脑活动、回顾专注时间，以及整理截图和备注。它可以在托盘后台运行，随时打开统计窗口查看当天进度。

[下载安装包](https://github.com/Mingll22/focus-time/releases) · [使用指南](docs/USAGE.md) · [参与开发](CONTRIBUTING.md)

## 功能

| 功能 | 可以做什么 |
| --- | --- |
| 专注记录 | 根据键鼠活动、离开阈值、锁屏和手动暂停推算活动时段。查看每日目标、当天时间轴和分时段统计。 |
| 历史分析 | 按日期范围查看总时长、日均时长、活跃天数和最长连续专注。用半年热力图选日，查看趋势和各小时的专注分布。 |
| 输入活动 | 查看键盘输入、鼠标点击和滚轮次数，筛选和搜索最近的输入事件。 |
| 界面语言 | 在简体中文和 English 之间切换，托盘菜单和截图工具栏随应用语言更新。 |
| 截图与标注 | 通过全局快捷键截取窗口或自定义区域，直接在选区内添加画笔、形状、箭头、文字和备注。支持复制到剪贴板或临时置顶。 |
| 截图时间轴 | 保存截图和文字记录，使用标签、日期或关键词查找，继续编辑备注和标注。支持批量复制和导出离线 HTML。 |
| 数据管理与连接 | 导出 CSV 统计、备份完整数据集和导入旧版记录。可单独开启本机 Web 服务或 MCP，MCP 用于读取和管理截图时间轴。 |

专注时长是根据电脑活动估算的时间。[查看计时口径](docs/DATA.md#计时口径)

## 界面截图

以下是 Windows 客户端的局部截图，使用独立预览中的示例数据。

![统计分析页，包括专注指标、半年热力图和活动趋势](docs/screenshots/analysis.png)

<details>
<summary>查看每日记录和截图时间轴</summary>

![单日专注指标、时段分布和记录时间轴](docs/screenshots/day-record.png)

![带标签的截图记录列表、图片预览和备注](docs/screenshots/screenshot-timeline.png)

</details>

## 快速开始

1. 在 [GitHub Releases](https://github.com/Mingll22/focus-time/releases) 下载 Windows x64 的 `Focus.Time_*_x64-setup.exe`。若仓库处于私有阶段，请使用有访问权限的 GitHub 账号。
2. 运行安装程序，然后从开始菜单打开 **Focus Time**。缺少 WebView2 时，安装程序会通过 Microsoft Evergreen 安装程序补齐。
3. 在「今天」查看记录；可从托盘打开窗口、启动截图或退出。在「设置 → 应用与窗口」配置开机自启动和关闭窗口的行为，在「设置 → 外观」切换应用语言。
4. 截图默认快捷键为 `Ctrl+Alt+Shift+S`，可在「设置 → 键盘」调整。[旧版 Python 用户可导入已有数据](docs/USAGE.md#迁移旧数据)。

## 数据与隐私

数据库和截图默认保存在 `%LOCALAPPDATA%\com.mingll.focus-time`，由当前 Windows 用户本机管理。网页和 MCP 默认关闭，开启后仅在本机回环地址监听，MCP 需要授权值。键盘事件包含按键标识；分享日志、数据库或原始事件导出前，请按[数据与隐私](docs/DATA.md#数据与隐私)处理。

## 开发与许可证

Windows 客户端使用 Rust、Tauri 2、SQLite 和原生 HTML、CSS、JavaScript。Python 版用于旧数据迁移、行为对照和回退。

- [开发环境、构建和测试](docs/DEVELOPMENT.md)
- [安装、发布、备份和回退](docs/OPERATIONS.md)
- [HTTP 与 MCP 接口](docs/API.md)
- [产品范围](PRODUCT.md) · [设计说明](DESIGN.md)

项目自有源码采用 [MIT 许可证](LICENSE)。随 Windows 安装包分发的依赖许可见[第三方许可声明](desktop/THIRD-PARTY-NOTICES.txt)。
