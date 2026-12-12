# Focus Time

项目是轻量的 Windows 本机专注时间记录和截图笔记工具。`desktop/` 包含 Rust 业务层、Tauri 2 Windows 应用及原生截图组件，`web/` 是桌面端和本机网页共用的原生 HTML、CSS 和 JavaScript。旧数据由 Windows 客户端导入。

## 开发约定

- 从 WSL `code` Profile 进入 `~/data/focus-time/dev`，先核实分支、工作树和运行来源。独立任务检出放在同级 `tasks/`，任务 PR 按授权通过 `origin` 合入 `dev`。Windows 正式发布与安装按各自授权执行。
- 开发验证使用临时库。普通预览用独立端口、独立 `--data-dir` 与 `--no-focus-collector`。Windows 原生验证按受影响功能执行，页面联调用 Chrome DevTools MCP。按用户要求合入 `dev` 后，完成验收并关闭本次工作对应的预览，确认端口释放。
- 先记录原始事件与状态观测，再派生专注时段。鼠标移动不采集也不计为活跃。设置变更适用于后续观测，历史重算使用独立输出。真实库、原始导出和运行产物保存在本机。

## 按任务阅读

- 启动、源码职责和常用测试见[开发与验收](docs/DEVELOPMENT.md)。Windows 客户端发布或数据维护见[正式运行与维护](docs/OPERATIONS.md)。
- 改采集、时段或报表前读[计时与数据](docs/DATA.md)。改接口、MCP 或其调用方前读 [HTTP 与 MCP](docs/API.md)。
- 改产品范围前读[产品范围](PRODUCT.md)。改界面前读[当前设计](DESIGN.md)和受影响的[使用流程](docs/USAGE.md)。回顾原始设计需求时读[设计交接](DESIGN_BRIEF.md)。
