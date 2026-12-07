# 正式运行与维护

## Windows 桌面安装和发布

Windows 客户端负责日常采集、截图和统计，通过桌面或开始菜单快捷方式启动。客户端转入后台后继续采集，可在「设置 → 应用与窗口」开启开机自启动。同一个 Windows 会话通常只保留一个日常采集实例。

Windows x64 桌面安装程序从 [GitHub Releases](https://github.com/Mingll22/focus-time/releases) 下载，当前用户安装。应用和安装程序的 Authenticode 状态以该 Release 的发布说明及 `Get-AuthenticodeSignature` 为准。WebView2 缺失时由安装程序运行 Microsoft Evergreen bootstrapper。

应用默认使用 `%LOCALAPPDATA%\com.mingll.focus-time`。更新前从托盘退出并准备完整备份。卸载时保留应用数据可在重装后继续使用。同一用户下安装可以复用目录中的数据库、截图和设置。

桌面版登录自启由设置开关控制，通过当前用户 Run 项以 `--background` 启动。正常退出从托盘操作。Windows 应用重启由 WER 处理，适用于至少运行 60 秒后发生的未处理异常或无响应，且可以需要用户同意。任务管理器终止、正常退出和系统更新不适用本应用的恢复注册。[Windows RegisterApplicationRestart](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-registerapplicationrestart)

### 桌面版备份、导出和重算

从实际安装目录在 PowerShell 执行。选择新输出位置。完整备份前从托盘退出，备份包含主库、截图子库、受管图片和应用数据设置。

```powershell
$focusData = Join-Path $env:LOCALAPPDATA 'com.mingll.focus-time'
$focusSource = Join-Path $focusData 'focus.sqlite3'
$focusOutput = Join-Path $env:USERPROFILE ('focus-time-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
Start-Process .\focus-time.exe -Wait -ArgumentList ('--backup --source "{0}" --output "{1}"' -f $focusSource, $focusOutput)
Start-Process .\focus-time.exe -Wait -ArgumentList ('--export-events --source "{0}" --output "{1}.jsonl.gz"' -f $focusSource, $focusOutput)
Start-Process .\focus-time.exe -Wait -ArgumentList ('--replay --source "{0}" --output "{1}.sqlite3" --idle-minutes 10' -f $focusSource, $focusOutput)
```

重算输出独立数据库，原始观测和键鼠事件保留。恢复完整备份前关闭桌面进程，将当前数据目录移走留作回退，再把备份中的数据库及相邻截图目录恢复到原路径。从旧版切换时正常停止 Python 服务，移除旧版登录启动项并核对采集已停止。按[迁移旧数据](USAGE.md#迁移旧数据)导入到 Windows 客户端。旧版源数据保留在原位置，供后续回退。

### GitHub 发布

任务 PR 先合入 `dev`。同步 `desktop/Cargo.toml`、`desktop/Cargo.lock` 和 `desktop/src-tauri/tauri.conf.json` 中的应用版本。核对发布范围与已验收提交，再用发布 PR 推广到 `main`。从实际合入 `main` 的提交按[开发与验收](DEVELOPMENT.md#windows-桌面开发)构建。使用对应版本标签发布 Windows x64 NSIS 安装程序，核对标签的提交、Release 状态、安装文件及下载权限。电脑上的客户端使用已发布安装包升级，安装后核对实际进程和采样状态。

## 旧版 Python 的源码和数据位置

项目容器在本机的 WSL 入口是 `~/data/focus-time`。Windows 的实际 F 盘路径可在 WSL 用 `wslpath -w "$(realpath "$HOME/data/focus-time")"` 查询。

| 位置 | 用途 |
| --- | --- |
| `main/` | 旧 Windows 服务的源码检出，可用于旧版回退。启动后使用 `127.0.0.1:8765` |
| `dev/` | 日常开发检出及 `dev` 的集成入口 |
| `tasks/` | 需要独立工作时使用的任务检出 |
| `data/` | 旧版主库 `focus.sqlite3`、截图目录 `focus-sqlite3-draft/` 与 `service.log` |

旧版数据随旧版采集服务的运行更新。迁移后，Windows 客户端在其应用数据目录继续采集。开发验证使用[隔离预览](DEVELOPMENT.md#隔离预览)。

## 手动启动与停止

在 Windows PowerShell 进入项目容器下的 `main/`，按需运行：

```powershell
.\Start.ps1 -DataPath ..\data\focus.sqlite3
.\Stop.ps1
```

`Start.ps1` 从其所在检出运行 Windows 守护进程，由它启动唯一的采集服务。采集服务使用传入的正式数据库，关闭终端后仍可采集。重复启动会检查 `8765` 的现有服务。端口被其他应用占用时，先识别实际监听者。`Stop.ps1` 向该端口请求正常退出。通过 [服务状态](http://127.0.0.1:8765/api/status) 查看采样与错误。

当本机执行策略限制脚本时，可从同一个 `main/` 前台启动，按 Ctrl+C 停止：

```powershell
python -m focus.server --data ..\data\focus.sqlite3
```

在 WSL 手动调用 Windows 启动脚本时：

```bash
cd -- "$HOME/data/focus-time/main"
focus_checkout=$(pwd -P)
powershell.exe -NoProfile -NonInteractive -File "$(wslpath -w "$focus_checkout/Start.ps1")" \
  -DataPath "$(wslpath -w "$focus_checkout/../data/focus.sqlite3")"
```

## 旧版 Python 登录自启

Windows 客户端接管采集时，旧版在 Windows 用户启动目录（`Win+R` → `shell:startup`）里的 `Focus Time.lnk` 应移出。回退到旧版并确有自启需求时，才恢复该快捷方式。它使用 `pythonw.exe`，工作目录是 `main/` 的 Windows 绝对路径，参数为 `-m focus.windows_supervisor --data "<旧版数据库绝对路径>"`。

登录后后台运行，无终端或自动打开的网页。采集属于当前交互式登录会话，未登录时不采集。不同用户、电脑或远程桌面会话各自独立。采集程序在自己的交互式登录会话中运行。

采集服务异常退出后，守护进程等待 5 秒再启动。连续短时失败最多自动重启 3 次，运行满 60 秒后重置次数。正常执行 `Stop.ps1` 后，采集服务和守护进程都退出。退出码与重启结果记录在 `data/service.log`。

快捷方式保存在 Windows 用户配置内。项目或 Python 移动后要更新快捷方式。需要取消自启时，从用户启动目录移除该快捷方式。

## 旧版回退与验证

1. 核对旧版源码、数据库和截图目录的配套关系，确认回退获准。
2. 从托盘退出 Windows 客户端并保留本次采集形成的数据库。用对应的旧版源码和旧库启动 Python 服务。
3. 核对 `8765` 监听进程、启动参数、网页资源及[服务状态](http://127.0.0.1:8765/api/status)。确认 `last_sample` 持续前进、`error` 为空。
4. 源码回退与数据恢复分别核对影响。两个客户端采集后的数据库各自保留。

## 导出、备份和重算

以下命令在 Windows PowerShell 的 `main/` 根目录运行。示例使用新目录保存输出：

```powershell
$focusDataPath = '..\data\focus.sqlite3'
$focusOutput = Join-Path '..\data\backups' (Get-Date -Format 'yyyyMMdd-HHmmss')
python -m focus.manage export --source $focusDataPath --output (Join-Path $focusOutput 'events.jsonl.gz')
python -m focus.manage backup --source $focusDataPath --output (Join-Path $focusOutput 'focus.sqlite3')
python -m focus.manage replay --source $focusDataPath --output (Join-Path $focusOutput 'replayed-original.sqlite3')
python -m focus.manage replay --source $focusDataPath --idle-minutes 10 --output (Join-Path $focusOutput 'replayed-10min.sqlite3')
```

- `export` 流式导出同一数据库快照。首行为 `focus-events-v2` 格式清单，包含实际列名和按键标识信息。末行为 `complete` 和各表条数。
- `backup` 使用 SQLite 一致性备份。若需要以同一份输入对比多个阈值，先备份一次，两条 `replay` 都用这份备份作为 `--source`。
- `replay` 从 `--source` 生成一致性副本，按已保存的状态观测重算区间，保留事件表。有 `--idle-minutes` 时覆盖离开阈值。用独立端口打开结果库，传入 `--no-focus-collector --no-screenshot-hotkey`，并将 `--data` 指向重算输出。
- 三条命令会创建不存在的输出目录，目标文件应使用新路径。导出和主库备份都只覆盖主库里的数据。

截图、备注、标签、标注、偏好与 MCP 设置保存在相邻的 `focus-sqlite3-draft/`。需要完整备份时，先正常停止旧版服务，确认进程退出，再备份主库并将整份截图目录复制到同一备份位置。备份应保留原有数据库文件名与相邻目录关系。核对备份后按原配置恢复服务。数据库和原始导出含本机敏感数据，按[数据与隐私](DATA.md#数据与隐私)保管。

首次启动新版时会将旧的 `focus.sqlite3.draft/` 整体重命名为 `focus-sqlite3-draft/`。若新旧目录同时存在，截图存储会报告冲突，需要先核对两份数据的来源。已粘贴到其他应用的旧绝对路径可从时间轴重新复制。若要回退到使用旧目录名的程序版本，先停止服务，确认旧目录名未被占用，再将整份目录改回旧名。
