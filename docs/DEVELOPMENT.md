# 开发与验收

## 工作区和 Git

在 Windows PowerShell 中克隆仓库，切到开发分支：

```powershell
git clone https://github.com/Mingll22/focus-time.git
Set-Location focus-time
git switch dev
```

以 `dev` 为基线建立任务分支，本地验证后提交 PR。独立预览使用单独的数据目录，验收完成后退出预览。反馈与提交要求见[参与开发](../CONTRIBUTING.md)，发布见[正式运行与维护](OPERATIONS.md)。

## Windows 桌面开发

需要 Rust MSVC x64 工具链、Visual Studio C++ Build Tools、Windows SDK、WebView2 和系统 .NET Framework 的 C# 编译器。Tauri CLI 版本锁在 `desktop/build-windows.ps1`，Rust 依赖锁在 `desktop/Cargo.lock`。静态网页无需安装前端运行时依赖。

| 位置 | 职责 |
| --- | --- |
| `desktop/core/` | SQLite、采集派生、报告、时间轴、数据管理及 MCP 工具 |
| `desktop/src-tauri/src/app/` | Tauri 请求、托盘应用生命周期、可选 HTTP 和 MCP |
| `desktop/src-tauri/src/windows/` | Windows 输入、会话状态、锁定键提示、剪贴板和自启 |
| `desktop/native-capture/` | C# 原生截图选区、标注和置顶窗口，由 Windows 构建编译为截图组件 |
| `web/` | 共用的统计、时间轴、设置与截图编辑器 |

在 Windows PowerShell 从检出根目录编译 x64 候选。业务层和共用页面的测试命令见下节。

```powershell
Set-Location desktop
.\build-windows.ps1
```

本机 Release 构建输出到 `desktop/target/x86_64-pc-windows-msvc/release/`，安装包在其 `bundle/nsis/` 下。开发预览直接运行独立实例，避免用安装包把当前用户的正式安装登记到检出中。已发布版本的安装与更新见[正式运行与维护](OPERATIONS.md#安装升级和迁移)。

## 测试

从待验收检出的根目录运行。Rust 数据契约测试使用临时库，覆盖采集与重算、旧数据导入、草稿附件和截图路径。Web 测试覆盖图表、数据加载、时间轴分页与编辑。

```powershell
cargo test --locked --manifest-path desktop/Cargo.toml -p focus-time-core
node --test "tests/test_web*.js"
```

Web 测试使用 Node.js 22+。页面交互通过 Chrome DevTools MCP 核验。锁屏、休眠、注销和登录自启需要使用对应的 Windows 事件验证。

## 隔离预览

在 Windows PowerShell 从检出根目录启动。为每个候选选择独立的数据目录、空闲端口和未被占用的截图快捷键，启动后从设置读取实际注册结果。默认无 TCP 监听，按需在候选实例中开启 Web 服务或 MCP。

```powershell
$focusPreview = Join-Path $env:TEMP ('focus-time-preview-' + [guid]::NewGuid())
.\desktop\target\x86_64-pc-windows-msvc\release\focus-time.exe --data-dir $focusPreview --port 18765 --hotkey Ctrl+Alt+Shift+F8 --no-focus-collector
```

用 `--no-focus-collector` 验收示例数据。要在调试构建预览实时计时，可同时传入 `--demo-activity` 和独立的 `--data-dir`。该模式只生成示例采样，不监听真实输入。用 `--background` 验收直接启动托盘。涉及截图时，用可丢弃的图片核对保存、取消、置顶、图文复制和粘贴。涉及采集时，在 Windows 交互会话确认两次 `/api/status` 的 `last_sample` 推进且 `error` 为空。

系统最小化按钮保留当前页面，可通过任务栏或托盘恢复。主窗口右上角的「×」默认关闭主窗并留在托盘，设置中可改为退出。验收结束后，从候选实例的托盘菜单退出，再检查对应进程和端口。

## 页面读取与响应

Windows 主窗在首次应用导航前配置 WebView2 菜单和错误处理，在主题、首屏和操作监听器就绪后显示。统计数据随后独立更新。打开「截图」导航后才加载时间轴、Markdown 和编辑脚本。桌面启动时在后台初始化原生截图组件，快捷键触发后才读取屏幕。截图组件与托盘进程一起退出。Windows 窗口加载、截图组件和 WebView2 进程错误记录在实例数据目录的 `desktop.log`。

活动页分别读取所选范围的三个键鼠计数和最新 100 条事件。事件类型在 SQL 中筛选，按时间倒序读取，表内搜索在当前结果中进行。时长报表默认只计算时间段。分析页选日只读取所选范围和上期范围，半年热力图按当前半年单独加载。各区块独立显示结果，相同 URL 的在途报表请求共享。换范围取消过期前端请求并丢弃旧结果，已经开始的 SQLite 查询可能继续执行。

采集状态在前台每 30 秒读取一次，回到前台立即刷新。「本次专注」按最近一次采样逐秒更新当前页上的计时数字。页面只保留各区块当前成功的数据与对应 URL，不创建持久缓存。每 15 秒只刷新包含今天的范围，历史范围在手动重试或重新加载页面时刷新；已有请求未完成时不叠加轮询。失败明确显示，换范围不会把旧数据标为新日期。键鼠聚合使用独立的只读 WAL 连接，不持有采集与状态接口的共享锁。

## 实现参考

- [ActivityWatch 采集器架构](https://docs.activitywatch.net/en/latest/watchers.html)
- [WTSINFOEX_LEVEL1_W 会话状态](https://learn.microsoft.com/en-us/windows/win32/api/wtsapi32/ns-wtsapi32-wtsinfoex_level1_w)
- [LowLevelKeyboardProc](https://learn.microsoft.com/en-us/windows/win32/winmsg/lowlevelkeyboardproc)
- [LowLevelMouseProc](https://learn.microsoft.com/en-us/windows/win32/winmsg/lowlevelmouseproc)
