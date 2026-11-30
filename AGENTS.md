# Focus Time

项目是个人 Windows 本机专注时间记录工具。Python 标准库负责后台采集、SQLite 与 HTTP，`web/` 使用原生 HTML、CSS 和 JavaScript。

- 开发从 WSL `code` Profile 进入。本机短入口为 `~/data/focus-time`，实际工作区在 Windows。开发改动通过 GitHub 私有 `origin` 的 PR 合入 `dev`，正式服务更新到已验收的 `dev` 提交。较大的功能或并行工作使用任务分支，需要验证页面或独立写入时用独立检出和预览数据。正式的 Windows `8765` 服务仅按明确的运行更新范围加载。
- 启动、数据口径、接口和验收命令见 [README.md](README.md)。改产品范围前读 [PRODUCT.md](PRODUCT.md)，改界面前读 [DESIGN.md](DESIGN.md)，需要回顾原始设计需求时读 [DESIGN_BRIEF.md](DESIGN_BRIEF.md)。
- 采集原始事件与状态观测，再派生专注时段。鼠标移动不采集、也不计为活跃。设置变更适用于后续观测，重算历史使用独立输出。真实数据库、原始导出和运行产物保存在本机。
- 开发验证用临时数据库。改动采集逻辑时补做相关的 Windows 原生检查，页面联调用 Chrome DevTools MCP。仅在验证目标需要时启用真实采集，普通预览使用 `--no-focus-collector`。
- 按用户要求合入 `dev` 后，完成验收并关闭本次工作对应的预览服务。收尾方法见 [README 的 Windows 验收说明](README.md#wsl-开发与-windows-验收)。
