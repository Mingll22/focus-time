# 正式运行与维护

## Windows 桌面安装和发布

Windows 客户端负责日常采集、截图和统计，通过桌面或开始菜单快捷方式启动。客户端转入后台后继续采集，可在「设置 → 应用与窗口」开启开机自启动。同一个 Windows 会话通常只保留一个日常采集实例。

Windows x64 桌面安装程序从 [GitHub Releases](https://github.com/Mingll22/focus-time/releases) 下载，当前用户安装。应用和安装程序的 Authenticode 状态以该 Release 的发布说明及 `Get-AuthenticodeSignature` 为准。WebView2 缺失时由安装程序运行 Microsoft Evergreen bootstrapper。

当前用户的正式程序安装在 `%LOCALAPPDATA%\Focus Time`，个人数据默认保存在 `%LOCALAPPDATA%\com.mingll.focus-time`。开发检出、`.runtime` 和构建目录只用于开发与预览。更新前从托盘退出并准备完整备份。卸载时保留应用数据可在重装后继续使用。同一用户下安装可以复用目录中的数据库、截图和设置。

桌面版登录自启由设置开关控制，通过当前用户 Run 项以 `--background` 启动。正常退出从托盘操作。Windows 应用重启由 WER 处理，适用于至少运行 60 秒后发生的未处理异常或无响应，且可以需要用户同意。任务管理器终止、正常退出和系统更新不适用本应用的恢复注册。[Windows RegisterApplicationRestart](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-registerapplicationrestart)

### 安装、升级和迁移

桌面安装时选用上述当前用户目录。维护人员在 PowerShell 中可用仓库的安装脚本。先从对应 Release 下载 x64 安装包与 `SHA256SUMS`，核对版本、文件名与来源。升级前从托盘退出客户端和预览，等截图组件退出，完成下节的备份后再安装。

```powershell
$setup = Read-Host '安装包完整路径'
$sha256 = Read-Host '该安装包在 SHA256SUMS 中的 64 位校验值'
.\desktop\install-windows.ps1 -Installer $setup -Sha256 $sha256
```

脚本固定安装目录，校验安装包、安装版本、卸载和下次更新的目录以及登录启动项。加 `-WhatIf` 可只做安装前检查。安装后按原使用方式启动。

如果旧版安装在临时目录，先记录登录自启、运行状态和快捷方式，保留同版本安装包，退出后完成备份。用 Windows「已安装的应用」卸载旧版，保留应用数据。安装程序可能记住旧路径，请用上述脚本安装同一版本。卸载会移除登录启动项，重装后在设置中恢复原开关。迁移失败时保留旧目录和备份，使用同版本安装包恢复，程序路径变化无需回写数据库。

验收时核对桌面及开始菜单快捷方式、卸载登记和已启用的登录命令。主程序和 `focus-time-capture.exe` 应从同一正式目录运行，原数据目录只由一个主实例采集。按原设置检查采样、截图记录和已开启的本机服务，确认后再清理旧检出。

### 导出、备份和重算

从实际安装目录在 PowerShell 执行。选择新输出位置。完整备份前从托盘退出，备份包含主库、截图子库、受管图片和应用数据设置。

```powershell
$focusData = Join-Path $env:LOCALAPPDATA 'com.mingll.focus-time'
$focusSource = Join-Path $focusData 'focus.sqlite3'
$focusOutput = Join-Path $env:USERPROFILE ('focus-time-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
Start-Process .\focus-time.exe -Wait -ArgumentList ('--backup --source "{0}" --output "{1}"' -f $focusSource, $focusOutput)
Start-Process .\focus-time.exe -Wait -ArgumentList ('--export-events --source "{0}" --output "{1}.jsonl.gz"' -f $focusSource, $focusOutput)
Start-Process .\focus-time.exe -Wait -ArgumentList ('--replay --source "{0}" --output "{1}.sqlite3" --idle-minutes 10' -f $focusSource, $focusOutput)
```

事件导出使用 SQLite 一致性快照，首行是 `focus-events-v2` 格式清单，末行 `complete` 包含各表条数。重算输出独立数据库，原始观测和键鼠事件保留。导出和重算作用于主库，完整备份还包含截图子库、图片和偏好。

恢复完整备份前从托盘退出，保留当前数据目录，再把备份中的数据库及相邻截图目录恢复到应用的数据目录。数据库和原始导出含本机敏感数据，参见[数据与隐私](DATA.md#数据与隐私)。

### GitHub 发布

任务 PR 先合入 `dev`。同步 `desktop/Cargo.toml`、`desktop/Cargo.lock` 和 `desktop/src-tauri/tauri.conf.json` 中的应用版本。核对发布范围与已验收提交，再用发布 PR 推广到 `main`。从实际合入 `main` 的提交按[开发与验收](DEVELOPMENT.md#windows-桌面开发)构建。使用对应版本标签发布 Windows x64 NSIS 安装程序，核对标签的提交、Release 状态、安装文件及下载权限。电脑上的客户端使用已发布安装包升级，安装后核对实际进程和采样状态。

## 迁移旧数据

从旧版迁移前，使用已安装版本的退出入口停止采集，确认旧登录启动项已停用。将同一次备份的主库和截图目录保存在一起，再用 Windows 客户端导入。保留旧文件作为迁移来源。操作见[迁移旧数据](USAGE.md#迁移旧数据)。
