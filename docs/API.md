# 本机 HTTP 与 MCP 接口

桌面版在 Tauri 内调用同一 Rust 业务层。设置中可独立开启本机浏览器访问和 MCP，均关闭时无 TCP 监听。启用后只绑定 `127.0.0.1`。请求需要匹配监听端口的 Host，可选 Origin 须为对应本机来源。仅启用 MCP 时，只有 `POST /mcp` 和 MCP 图片 URL 可访问，两者均需要 Bearer 授权。关闭 MCP 会撤销授权值，重新开启时生成新值。

## HTTP 接口

使用服务实际端口的 `http://127.0.0.1:<端口>`。服务校验 Host 和 Origin。写入使用 JSON，截图时间轴的图片上传也接受受支持的图片 MIME。专注报表与输入活动查询使用北京时间 `YYYY-MM-DD`，最多 366 天，结束日期不得在未来。

时间戳是 UTC Unix 秒，报表按北京时间归属日期。
状态枚举为 `active` / `away` / `locked` / `paused` / `offline` / `unknown`。
读取原始数据时，按响应中的游标继续请求，直至游标为 `null`。

### 专注记录与服务

| 接口 | 用途 |
| --- | --- |
| `GET /api/status` | 服务标识、实时状态、采样新鲜度、错误、当前设置。`state_since` 是状态片段起点，`session_started_at` 和 `session_seconds` 是本次专注的起点及累计活跃秒数 |
| `GET /api/input-summary?start=...&end=...` | 所选日期范围的键盘按下、鼠标点击、滚轮事件次数，分别由 `keyboard`、`clicks`、`wheel` 返回 |
| `GET /api/report?start=2026-01-01&end=2026-09-29` | 总计、日均、最长时段、每日热力图数据、24 小时分布。日均字段 `average_seconds` 和 `active_day_average_seconds` 返回相同结果。`hours` 是 24 小时累计秒数，`hour_average_seconds` 是对应小时按有专注时长的天计算的日均秒数。可加 `inputs=1` 获取输入次数 |
| `GET /api/day?date=2026-09-29` | 当日各状态时间段与输入次数；采集空白明确为 `offline` |
| `GET /api/export?start=...&end=...` | 每日 CSV 汇总 |
| `GET /api/events?start=...&end=...&view=activity&category=all` | 活动页面的 `items`，按时间倒序最多 100 条，可按 `keyboard` 或 `mouse` 筛选 |
| `GET /api/events?start=...&end=...&type=input_events&after=0` | 原始事件分页，每页最多 100 条。以 `next_after` 继续，null 代表完整结束。可用 `order=desc` 按行 ID 倒序，换页时保留相同 order |
| `GET /api/events?...&type=observations` | 同样分页查看原始状态观测 |
| `POST /api/settings` | `{"idle_minutes":5,"daily_goal_minutes":240}`，允许仅传一项 |
| `POST /api/pause` / `POST /api/resume` | `{}`，暂停状态跨重启保留 |
| `POST /api/stop` | 旧版 Python 服务接口。提交 `{}` 请求落盘退出，停止后核对进程和监听端口 |

Windows 主窗口通过 Tauri 内部调用 `POST /api/desktop/language`，请求体传入 `{"language":"zh-CN"}` 或 `{"language":"en"}`。语言随本机数据目录保存。本机 Web 服务的浏览器语言由浏览器单独保存。

| Windows 主窗口内部接口 | 作用 |
| --- | --- |
| `GET /api/desktop/browser` / `POST /api/desktop/browser` | 读取本机网页地址，或提交 `{"enabled":true}` 启用网页访问 |
| `GET /api/desktop/startup` / `POST /api/desktop/startup` | 读取登录自启状态，或提交 `{"enabled":true}` 启用自启 |
| `GET /api/desktop/close-behavior` / `POST /api/desktop/close-behavior` | 读取或更新关闭主窗时的行为 |
| `POST /api/desktop/frame` | 提交 `{"dark":true}` 应用深色标题栏 |
| `GET /api/desktop/data` | 查询当前实例的数据目录 |
| `POST /api/desktop/data/open` / `POST /api/desktop/data/backup` | 在资源管理器中打开数据目录，或通过文件夹选择窗口备份 |

### 截图时间轴与设置

| 接口 | 用途 |
| --- | --- |
| `GET /api/draft/timeline?before=...` | 读取时间倒序截图和备注，记录含持久递增的 `sequence`，同时返回 Windows 桌面桥接状态。用 `next_before` 继续翻页，`limit` 默认 30，最多 100。可同时传 `start`、`end`（含首尾的北京时间 `YYYY-MM-DD`）筛选日期，`q` 匹配备注或任一图片文字标注的字面子串（忽略 ASCII 大小写），`has_note=true` 或 `has_note=false` 筛选有无非空白备注。可传 `unread=true` 或 `unread=false` 筛选未读或已读，省略时不限。`tag` 筛选标签名子串，`tag_id` 匹配指定标签。记录返回 `unread`、`note_revision` 和 `tags`，标签对象含 `id`、`name` 和 `color` |
| `GET /api/draft/tags` / `POST /api/draft/tags` | 列出标签及常用配色 `palette`，或提交 `name` 创建、带 `id` 更新名称或颜色。`color` 使用 `#RRGGBB`。新建时省略颜色会优先分配未使用的颜色，修改时省略会保留已存颜色 |
| `POST /api/draft/tags/delete` / `POST /api/draft/timeline/tags` | 按 `id` 删除标签，或用记录 `id` 和 `tag_ids` 保存记录的完整标签集合。传空列表清除关联，可同时提供 `new_tag_name` 创建并关联标签 |
| `POST /api/draft/timeline/create` | 接收 `{"note":"…"}`，新建时间轴记录。可传 `tag_ids` 和 `new_tag_name`，有 `upload_id` 时与草稿图片一起保存。至少提供图片或非空白备注。同一临时编号与相同内容重试时返回原记录 |
| `POST /api/draft/import` | 导入本机 `{"path":"…"}` 或原始图片字节。二进制请求可在查询中提供 `filename`，兼容旧 `name` 和 `X-Focus-Note`。指定 `id` 时为已有文字记录附图。用路径新建时，JSON 可附带 `note`、`tag_ids`、`new_tag_name` |
| `POST /api/draft/uploads?filename=…` | 以 PNG、JPEG、GIF 或 BMP MIME 和原始图片字节上传至草稿区，单张最多 24 MiB。返回 `upload_id`，在新建记录时提交。临时编号有效期 15 分钟，不能作为图片地址使用。进程重启后，浏览器可从本地草稿重新上传 |
| `GET /api/draft/images/<id>` | 读取受管图片 |
| `GET /api/draft/hotkey` / `POST /api/draft/hotkey` | 查询截图快捷键状态，或提交 `{"hotkey":"Ctrl+Alt+S"}` 即时重新注册 |
| `POST /api/draft/timeline/note` | 接收 `{"id":"…","note":"…"}`，保存节点备注，上限 20,000 个字符。新建、图片备注及 MCP 写入使用相同上限 |
| `GET /api/draft/timeline/editor?id=…&v=…` | 读取该版本的标注对象和底图 MIME。编辑器用 `GET /api/draft/images/<id>?editor=…` 读取对应底图 |
| `POST /api/draft/timeline/image?id=…&v=…` | 接收 `image/png` 替换图片，或以 JSON 提交 Base64 `png` 和 `marks` 保存可编辑涂鸦。节点 ID、时间和备注保持原值。带 `v` 时校验版本，初始版本为 `0`，并发编辑返回 `409` |
| `POST /api/draft/timeline/delete` | 接收 `{"id":"…"}`，删除节点及受管图片 |
| `POST /api/draft/timeline/copy` / `POST /api/draft/timeline/export` | 接收 `{"ids":["…"]}`，按请求顺序复制图文或导出离线 HTML |
| `GET /api/draft/timeline/legacy-text` | 下载未关联的旧草稿文字 |
| `GET /api/draft/key-indicator` / `POST /api/draft/key-indicator` | 查询或保存 Windows 锁定键提示设置，提交 `{"preview":true}` 显示预览 |
| `GET /api/draft/mcp` / `POST /api/draft/mcp` | 查询本机 MCP 配置，提交 `{"enabled":true}` 或 `{"enabled":false}` 管理服务，带 `tool` 时切换指定工具。启用后响应包含授权值 |
| `POST /mcp` | 已启用时接受带 Bearer 授权值的 Streamable HTTP 请求，见下方工具说明 |

HTTP 请求格式不支持时返回 `415`，请求体超出容量时返回 `413`，响应提供 `error`。

## 截图时间轴 MCP

在「设置 → MCP」启用后，客户端使用 Streamable HTTP 连接同一端口的 `/mcp`。设置页可预览 Codex 的 `config.toml` 配置，授权值以掩码显示。启用后使用「复制配置」，即可将包含当前授权值的完整配置贴入 Codex。连接通过 `127.0.0.1`，默认关闭。关闭会撤销当前授权值，再次启用时生成新值。启用后可在「MCP 工具」查看工具说明并单独开关工具，工具偏好跨服务重启保留。

只读工具「读取截图时间轴」`list_screenshot_timeline` 返回倒序记录。日期范围、是否有备注、备注或涂鸦文字的关键词、编号和标签可单独使用，也可组合取交集。按原样传回 `next_before` 可翻页，翻页时继续传入相同筛选条件。

| 参数 | 用法 |
| --- | --- |
| `sequence` | 正整数，匹配界面显示的 `#编号` |
| `start`、`end` | 成对提供。使用 `YYYY-MM-DD` 时按北京时间含首尾日期，或使用带时区偏移的 RFC 3339 时间戳精确筛选 |
| `unread` | 布尔值。按已读或未读筛选，省略时不限 |
| `has_note` | 布尔值。`true` 仅返回有非空白备注的记录，`false` 仅返回无备注或纯空白备注的记录。省略时不限 |
| `keyword` | 搜索备注或任一文字涂鸦中包含的文字，忽略首尾空白和英文大小写，最多 2000 字符。留空时跳过此条件 |
| `tag` | 匹配任一标签名包含的文字，忽略首尾空白和英文大小写。留空时包含所有记录 |
| `before`、`limit` | 分页游标和每页条数。默认 20 条，最多 50 条 |
| `include_images` | 默认为 `false`，每条有图记录返回本机图片 URL。设为 `true` 时返回 MCP 图片内容，单页最多 5 条。图片超过内联限制时仍可使用 URL |
| `count_only` | 只返回 `{"count": N}`，沿用所有筛选条件并统计完整集合。忽略单页 `limit`，不要同时传 `before`、`notes_only=true` 或 `include_images=true` |
| `notes_only` | 每条只返回 `sequence`、`created_at`、`note`，可用 `next_before` 翻页。整理备注时可与 `has_note=true` 同用 |

MCP 初始化会说明当前启用工具能处理的时间轴任务。普通列表每条包含编号、北京时间、完整备注、版本 `note_revision`、标签名称、未读状态和图片信息。图片与记录通过结构化结果中的 `content_index` 关联。所有工具声明 `outputSchema`。集成客户端可优先读取 `structuredContent`，服务仍按 MCP 兼容性约定在 `content` 中提供一份 JSON 文本。

首次开启 MCP 时默认启用全部工具，包括写入工具。可在「设置 → MCP → MCP 工具」独立关闭任一工具。各开关独立保存。关闭 MCP 后再开启仍保留工具选择。使用同一授权值的客户端可调用已启用的工具：

| 工具 | 参数与行为 |
| --- | --- |
| `update_screenshot_timeline_node` | 省略 `sequence` 新建，带编号时更新提供的字段。支持 `note`、`tag_ids`、`unread`、`image`。图片可为包含 `mimeType`、`data` 的 PNG、JPEG、GIF、BMP 内联 Base64 或 `null`（移除），解码后最多 8 MiB |
| `manage_screenshot_tags` | 省略 `name` 和 `color` 时列出标签，可组合 `id` 与 `keyword` 筛选。提供名称且无编号时新建，带编号时可修改名称或 `#RRGGBB` 格式的 `color`。只传空名称与编号时删除标签及关联 |

节点新建时可提供带时区的 RFC 3339 `created_at` 和最长 128 字符的 `idempotency_key`，至少提供图片或非空备注。同一逻辑请求重试时使用相同键与内容。更新时可提供 `expected_note_revision` 检查备注版本。只有带编号并同时提交 `note=""`、`tag_ids=[]` 和 `image=null` 才删除整个节点。单项清空会保留节点。新建和更新返回记录编号、时间、版本、备注、标签、图片信息及未读状态，删除返回编号和 `deleted`。

原三个节点写入名称保留为旧客户端调用入口，工具列表只公布统一入口。过去显式关闭任一旧写入工具时，统一入口初始关闭，用户可单独开启。统一入口显式关闭也会禁用三个旧入口。
