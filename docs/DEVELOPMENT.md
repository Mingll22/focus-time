# 开发与验收

## 工作区和 Git

日常从 WSL 进入实际的 `dev/` 检出。路径名表示用途，开始工作时用 Git 核对当前分支与提交。有并行任务、未提交改动或正在使用的预览时，把独立检出放在同一项目容器下的 `tasks/`。

```bash
cd -- "$HOME/data/focus-time/dev"
git status --short --branch
git worktree list
code -C "$PWD"
```

从确认的 `dev` 基线建任务分支，完成本地验证后向私有 `origin` 提交以 `dev` 为目标的 PR。经授权合入后完成验收并关闭本任务预览。发布与正式运行加载见[正式运行与维护](OPERATIONS.md)。

## Windows 桌面开发

需要 Rust MSVC x64 工具链、Visual Studio C++ Build Tools、Windows SDK 和 WebView2。Tauri CLI 版本锁在 `desktop/build-windows.ps1`，Rust 依赖锁在 `desktop/Cargo.lock`。静态网页无需安装前端运行时依赖。

| 位置 | 职责 |
| --- | --- |
| `desktop/core/` | SQLite、采集派生、报告、时间轴、数据管理及 MCP 工具 |
| `desktop/src-tauri/src/app/` | Tauri 请求、托盘应用生命周期、可选 HTTP 和 MCP |
| `desktop/src-tauri/src/windows/` | Windows 输入、会话状态、截图、锁定键提示、剪贴板和自启 |
| `web/` | 共用的统计、时间轴、设置与截图编辑器 |

从检出根目录验证业务层和共用页面。在 Windows PowerShell 编译 x64 候选。

```powershell
cargo test --locked --manifest-path desktop/Cargo.toml -p focus-time-core
node --test "tests/test_web*.js"
Set-Location desktop
.\build-windows.ps1
```

本机 Release 构建输出到 `desktop/target/x86_64-pc-windows-msvc/release/`，安装包在其 `bundle/nsis/` 下。隔离预览为每个候选选择单独数据目录、图像目录、端口和热键。启动前用 `Get-NetTCPConnection` 检查候选端口，启动后从设置读回实际注册的快捷键。

```powershell
$focusPreview = Join-Path $env:TEMP ('focus-time-preview-' + [guid]::NewGuid())
.\target\x86_64-pc-windows-msvc\release\focus-time.exe --data-dir $focusPreview --port 18765 --hotkey Ctrl+Alt+Shift+F8
```

可加 `--no-focus-collector` 验收已有数据，可加 `--background` 验收直接启动托盘。默认无 TCP 监听。启用浏览器或 MCP 时只检查候选端口。采样增长、锁屏和休眠、自启、剪贴板、安装升级卸载及性能须在 Windows 交互会话验收。结束时从候选托盘退出并复查候选端口。

## WinUI 3 对照客户端

`desktop/host/` 提供两款 Windows 桌面客户端共用的采集线程、请求入口和回环 HTTP/MCP 服务。`desktop/winui/bridge/` 将其编译为进程内 Rust DLL。`desktop/winui/App/` 提供 XAML 主窗口、统计绘制、时间轴和设置。截图、置顶和剪贴板复用 `focus/windows_*.cs` 中的旧版原生控件，由专用 STA 线程负责。截图确认后释放桌面快照，后台工作负责 PNG 编码、时间轴提交和剪贴板格式组装。主窗口关闭时释放各页面和定时器，托盘仍可重新打开窗口。

构建需要 Rust MSVC x64、Windows SDK、.NET 10 SDK 及 Unicode NSIS。Windows App SDK 与 NuGet 依赖见 `desktop/winui/App/FocusTime.WinUI.csproj` 和 `packages.lock.json`。从仓库根目录用 Windows PowerShell 运行：

```powershell
.\desktop\winui\build-windows.ps1 -MakeNsis 'C:\path\to\makensis.exe'
```

构建输出位于 `.runtime/winui-package/`。安装器为当前用户安装并携带 app-local .NET Desktop、Windows App SDK 和 Rust DLL。候选端口默认为 `18766`，截图快捷键为 `Ctrl+Alt+Shift+F9`。隔离验收可传 `--data-dir <空目录>`、`--port <空闲端口>`、`--hotkey <未占用组合键>`、`--no-focus-collector` 和 `--background`。对照同一份离线副本时，首次启动使用 `--import-legacy <备份中的 focus.sqlite3>`。

截图逐状态比较使用 `0c37615dfb232887d054fa65159c016775c05b12` 的 Windows 原生实现。桌面和性能比较使用 v0.1.0 的 Release 安装程序。在同一显示器和缩放下用合成数据记录实际截图、热键、时间轴和资源读数。候选运行、签名及升级卸载见[正式运行与维护](OPERATIONS.md#winui-3-对照安装与回退)。

## Python 版源码与对照

| 位置 | 职责 |
| --- | --- |
| `focus/server.py` | `python -m focus.server` 的入口，装配采集、存储和 Windows 桌面桥接，提供本机 HTTP 与静态资源 |
| `focus/windows_supervisor.py` | Windows 后台启动入口，监控服务进程并在异常退出后重启 |
| `focus/events.py`、`focus/native.py` | Windows 键鼠原始事件与会话锁定状态 |
| `focus/tracker.py` | 主库、状态观测、时间段推导和统计 |
| `focus/drafts.py`、`focus/mcp.py` | 截图及备注、标签、标注和搜索的持久化逻辑，以及调用这些能力的 MCP 工具 |
| `focus/windows_draft.py`、`focus/windows_*.cs` | 通过 Windows PowerShell 的 `Add-Type` 加载桌面组件，处理热键、截图、标注、剪贴板与锁定键提示 |
| `focus/manage.py` | `python -m focus.manage` 的入口，导出、备份和重算主库 |
| `web/` | 原生 HTML、CSS 与 JavaScript。页面从所在检出的 `web/` 服务，`web/vendor/` 随仓库分发 markdown-it 及其许可证 |
| `Start.ps1`、`Stop.ps1` | Windows 默认端口服务的运维入口，启动脚本在自身检出加载 Python 模块 |
| `tests/` | Python `unittest` 测试及 Node.js 前端逻辑测试 |

运行时使用 Python 3.10+ 标准库。Windows 桌面功能需要当前登录会话与系统自带的 Windows PowerShell 5.1。网页直接提供源文件，无需 npm 安装或构建。Node.js 22+ 用于下方带引号的测试文件通配符。当前 PR 验证在本地执行，仓库没有 GitHub Actions 工作流。

## 测试

从待验收检出的根目录运行。Python 测试使用临时库。锁屏、休眠等自动测试输入是可控观测，实际 Windows 事件另按改动范围验证。

```bash
python3 -B -m unittest discover -s tests -v
node --test "tests/test_web*.js"
```

从同一检出根目录在 Windows PowerShell 运行 `python -B -m unittest discover -s tests -v`，或从 WSL 用 `py.exe -3 -B -m unittest discover -s tests -v` 调用 Windows Python。Node.js 命令也适用于 PowerShell。

- `test_tracker.py`、`test_events.py` 覆盖采集数据、计时规则、导出和重算。
- `test_api.py`、`test_drafts.py`、`test_mcp.py` 覆盖本机接口、截图存储和 MCP 行为。
- Web 测试覆盖图表、数据加载、时间轴分页与截图编辑。页面交互使用 Chrome DevTools MCP 验收。

## 隔离预览

从待验收检出根目录启动。示例用空闲的 `8766` 和一次性数据目录。仅在验收目标需要时启用真实采集。

WSL 可直接验证 HTTP：

```bash
focus_preview=$(mktemp -d)
python3 -B -m focus.server --port 8766 --data "$focus_preview/focus.sqlite3" --no-focus-collector
```

在 Windows PowerShell 启动预览后访问 [预览网页](http://127.0.0.1:8766/)，可覆盖原生截图桥接与剪贴板。默认关闭预览的全局快捷键，避免与正式实例竞争。

```powershell
$focusPreview = Join-Path $env:TEMP ('focus-time-preview-' + [guid]::NewGuid())
python -B -m focus.server --port 8766 --data (Join-Path $focusPreview 'focus.sqlite3') --no-focus-collector --no-screenshot-hotkey
```

涉及快捷键注册时，确认候选服务将注册未被占用的组合键。用可丢弃的图片验收截图保存和取消、剪贴板复制、WPS 混排、资源管理器文件粘贴及原版 Codex CLI 粘贴。涉及真实采集时，检查两次 `/api/status` 的 `last_sample` 是否前进以及 `error` 是否为空。锁屏、休眠、注销和登录自启需要对应的 Windows 事件。

### 停止预览

验收完成后核对本次预览的进程、端口和数据路径。前台可按 Ctrl+C，也可从同一系统的另一终端发送：

```bash
curl --fail --request POST --header 'Content-Type: application/json' --data '{}' http://127.0.0.1:8766/api/stop
```

Windows PowerShell 可用 `Invoke-RestMethod http://127.0.0.1:8766/api/stop -Method Post -ContentType application/json -Body '{}'`。确认进程退出、端口释放后，删除本次验收创建且无后续用途的数据目录。

## 页面读取与响应

活动页分别读取所选范围的三个键鼠计数和最新 100 条事件。事件类型在 SQL 中筛选，按时间倒序读取，表内搜索在当前结果中进行。时长报表默认只计算时间段。分析页选日只读取所选范围和上期范围，半年热力图按当前半年单独加载。各区块独立显示结果，相同 URL 的在途报表请求共享。换范围取消过期前端请求并丢弃旧结果，已经开始的 SQLite 查询可能继续执行。

页面只保留各区块当前成功的数据与对应 URL，不创建持久缓存。每 15 秒只刷新包含今天的范围，历史范围在手动重试或重新加载页面时刷新；已有请求未完成时不叠加轮询。失败明确显示，换范围不会把旧数据标为新日期。键鼠聚合使用独立的只读 WAL 连接，不持有采集与状态接口的共享锁。

## 实现参考

- [ActivityWatch 采集器架构](https://docs.activitywatch.net/en/latest/watchers.html)
- [WTSINFOEX_LEVEL1_W 会话状态](https://learn.microsoft.com/en-us/windows/win32/api/wtsapi32/ns-wtsapi32-wtsinfoex_level1_w)
- [LowLevelKeyboardProc](https://learn.microsoft.com/en-us/windows/win32/winmsg/lowlevelkeyboardproc)
- [LowLevelMouseProc](https://learn.microsoft.com/en-us/windows/win32/winmsg/lowlevelmouseproc)
