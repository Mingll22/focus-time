# Focus Time

Windows 本机专注时间记录工具。后台采集当前登录会话的键盘、鼠标按钮、滚轮和锁屏状态，网页提供今日进度、历史统计、输入活动与截图时间轴。数据保存在本机，服务仅监听回环地址。

## 快速上手

已设置 Windows 登录自启时，直接打开 [Focus Time](http://127.0.0.1:8765/)。

单独克隆使用时，安装 Python 3.10+，在 Windows PowerShell 中进入检出根目录：

```powershell
.\Start.ps1
```

打开 [http://127.0.0.1:8765/](http://127.0.0.1:8765/)。脚本默认使用检出内的 `data/focus.sqlite3`。关闭网页或终端后，后台仍会采集。在同一检出运行 `.\Stop.ps1` 可停止默认端口服务。网页无需构建或安装 npm 依赖。

本机 `dev/`、`main/` 和正式 `data/` 并列的环境，请使用[正式运行与维护](docs/OPERATIONS.md#手动启动与停止)中的启动命令。开发或评审请使用[隔离预览](docs/DEVELOPMENT.md#隔离预览)。

## 文档

| 入口 | 内容 |
| --- | --- |
| [使用指南](docs/USAGE.md) | 专注报表、Windows 快捷键、截图编辑、时间轴与标签 |
| [计时与数据](docs/DATA.md) | 专注时长、平均值、采集规则、数据位置与隐私 |
| [HTTP 与 MCP](docs/API.md) | 本机接口、分页筛选、MCP 工具与授权 |
| [开发与验收](docs/DEVELOPMENT.md) | 工作区、模块职责、依赖、测试及隔离预览 |
| [正式运行与维护](docs/OPERATIONS.md) | Windows 启停与登录自启、发布、备份和重算 |
| [AGENTS.md](AGENTS.md) | 开发约定及专题文档入口 |
| [产品范围](PRODUCT.md) · [当前设计](DESIGN.md) · [原始设计需求](DESIGN_BRIEF.md) | 产品与界面的维护依据 |
