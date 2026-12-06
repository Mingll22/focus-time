# Focus Time

Focus Time 是 Windows 本机的专注时间记录工具。托盘进程记录专注时段和键鼠活动，也支持截图、标注与时间轴。统计窗口可最小化到任务栏并快速恢复，后台继续采集。

## 安装 Windows 桌面版

1. 使用有仓库访问权限的 GitHub 账号打开 [Releases](https://github.com/Mingll22/focus-time/releases)。下载 Windows x64 的 `Focus.Time_*_x64-setup.exe`。
2. 运行安装程序。每用户安装通常无需管理员权限。若电脑缺少 WebView2，安装程序会联网下载 Microsoft Evergreen WebView2。
3. 在开始菜单打开 **Focus Time**。在托盘打开统计窗口、截图或退出。在设置中可分别开启登录自启、浏览器访问和 MCP。浏览器访问与 MCP 默认关闭。
4. 已使用 Python 版的用户先准备完整备份，再按[迁移旧数据](docs/USAGE.md#迁移旧数据)导入。新版数据保存在 `%LOCALAPPDATA%\com.mingll.focus-time`。

Windows 首版的安装程序和应用 EXE 使用未签名的 Authenticode 状态。下载后可在 PowerShell 用 `Get-AuthenticodeSignature` 查看签名。安装、备份、卸载和回退见[正式运行与维护](docs/OPERATIONS.md)。

## 项目文档

- [使用指南](docs/USAGE.md)
- [计时与数据](docs/DATA.md)
- [HTTP 与 MCP 接口](docs/API.md)
- [开发与验收](docs/DEVELOPMENT.md)
- [产品范围](PRODUCT.md)
- [当前设计](DESIGN.md)

项目自有源码采用 [MIT](LICENSE)。随包依赖的许可见安装目录中的第三方许可文件，WebView2 由 Microsoft 分发。
