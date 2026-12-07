---
name: "Focus Time"
description: "浅灰白与森林绿，今日进度优先的本机时间记录界面"
colors:
  bg: "#f5f6f4"
  panel: "#fff"
  ink: "#202924"
  muted: "#647069"
  line: "#e4e9e5"
  blue: "#267157"
  blue-soft: "#e9f2ed"
  green: "#216e52"
  green-soft: "#edf5f0"
  ring-track: "#dae7dd"
  orange: "#a96528"
  red: "#bc4053"
  input: "#fff"
  muted-bg: "#f1f4f1"
  future: "#f8faf8"
  glass: "#ffffffc9"
  glass-edge: "#ffffffeb"
  dark-bg: "#19211e"
  dark-panel: "#222d27"
  dark-ink: "#e7ede8"
  dark-muted: "#a5b5ab"
  dark-line: "#37473c"
  dark-blue: "#a0d9b8"
  dark-on-accent: "#193323"
  dark-blue-soft: "#304c3b"
  dark-green: "#8dcca7"
  dark-green-soft: "#2a4234"
  dark-ring-track: "#3a5141"
  dark-orange: "#d6b58b"
  dark-red: "#eda1aa"
  dark-input: "#222d27"
  dark-muted-bg: "#2b3930"
  dark-future: "#202b24"
  dark-glass: "#28362dcc"
  dark-glass-edge: "#71877540"
typography:
  display:
    fontFamily: "-apple-system, BlinkMacSystemFont, \"Segoe UI\", \"Microsoft YaHei UI\", sans-serif"
    fontSize: "36px"
    fontWeight: 600
    letterSpacing: "-.03em"
  headline:
    fontFamily: "-apple-system, BlinkMacSystemFont, \"Segoe UI\", \"Microsoft YaHei UI\", sans-serif"
    fontSize: "30px"
    fontWeight: 650
    lineHeight: 1.25
    letterSpacing: "-.03em"
  title:
    fontFamily: "-apple-system, BlinkMacSystemFont, \"Segoe UI\", \"Microsoft YaHei UI\", sans-serif"
    fontSize: "17px"
    fontWeight: 650
    letterSpacing: "-.02em"
  body:
    fontFamily: "-apple-system, BlinkMacSystemFont, \"Segoe UI\", \"Microsoft YaHei UI\", sans-serif"
    fontSize: "14px"
    lineHeight: 1.6
  label:
    fontFamily: "-apple-system, BlinkMacSystemFont, \"Segoe UI\", \"Microsoft YaHei UI\", sans-serif"
    fontSize: "12px"
rounded:
  field: "8px"
  chip: "9px"
  button: "11px"
  toolbar: "14px"
  panel: "16px"
  dialog: "20px"
  floating-nav: "20px"
spacing:
  "4": "4px"
  "8": "8px"
  "12": "12px"
  "16": "16px"
  "20": "20px"
  "24": "24px"
  "28": "28px"
  "32": "32px"
  "40": "40px"
  "48": "48px"
components:
  button-primary:
    backgroundColor: "{colors.blue}"
    textColor: "{colors.panel}"
    rounded: "{rounded.button}"
    padding: "9px 17px"
  button-soft:
    backgroundColor: "{colors.blue-soft}"
    textColor: "{colors.blue}"
    rounded: "{rounded.button}"
    padding: "9px 17px"
  button-quiet:
    backgroundColor: "transparent"
    textColor: "{colors.muted}"
    rounded: "{rounded.button}"
    padding: "9px 10px"
  button-outline:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.blue}"
    rounded: "{rounded.button}"
    padding: "9px 17px"
  input-date:
    backgroundColor: "{colors.input}"
    textColor: "{colors.ink}"
    rounded: "{rounded.field}"
    padding: "10px"
  navigation:
    backgroundColor: "{colors.glass}"
    rounded: "{rounded.floating-nav}"
    padding: "10px 18px"
  chip-selected:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.blue}"
    rounded: "{rounded.chip}"
    padding: "7px 12px"
  panel:
    backgroundColor: "{colors.panel}"
    rounded: "{rounded.panel}"
    padding: "20px 24px"
  progress-ring:
    width: "194px"
---

# Design System: Focus Time

## Overview

**Creative North Star: "清透的专注桌面"**

浅灰白背景与森林绿强调构成清爽、克制的中文工具界面。以留白、文字层级和真实状态建立重点；透明材质集中用于悬浮导航、搜索工具栏及弹层背景，回应用户确认的 Apple 风格参考。

本文从 web/styles.css、web/index.html 与 web/app.js 提取当前实现，Direction contract 见 DESIGN_BRIEF.md。前置 token 为实际代码值；深色 token 使用 dark- 前缀记录同名 CSS 变量的覆盖值。本文记录设计约束，不代表全站无缺陷或商业认证。

**Key Characteristics:**

- 森林绿强调动作、进度与选中态。
- 系统中文字体与等宽数字支持快速阅读。
- 内容面板稳定实底，悬浮工具使用局部玻璃质感。
- 次要说明和片段详情渐进展开。

## Colors

主色是低饱和森林绿。`blue` 是沿用的代码变量名，实际用于绿色动作与选中态；`green` 用于专注进度与状态。`blue-soft` 承托次要按钮与选择状态。暂停使用 `orange`，断开和错误使用 `red`，颜色始终配合文字。

中性色由 `bg`、`panel`、`ink`、`muted`、`line` 分别承担页面、实底面板、正文、辅助信息与分隔线。`glass` 与 `glass-edge` 仅表达悬浮层材质。深色主题保留角色，日历选中态使用 `dark-on-accent` 作为绿色底上的深色文字；浅色使用白色回退。

年度活动图与时间轴拥有实际统计色阶，不使用 sidecar 为色板预览合成的 tonalRamp 代替业务色阶。

默认「柔和」配色用浅灰绿区分页面、面板与次级背景，并提供对应深色配色。「清亮」沿用原配色。配色与主题模式分开选择，切换时共用原有语义色及布局。

## Typography

全站使用 frontmatter 的系统字体栈，无网络字体。Windows 优先使用 Segoe UI 与 Microsoft YaHei UI 的可用字形。网页页标题为 26px，Windows 主窗页标题为 22px。区块标题采用对应端的标题字号。时长、计时器和表格数字使用 `tabular-nums`，单位使用较小字号。

高窗口的今日总时长与片段计时器均为 46px。前者使用 600 字重，计时器使用 400 字重。小窗口按可用空间调整字号。

## Layout

桌面悬浮页头与内容面板同宽，最大可见宽度 1248px。主工作区左右各保留 24px，小屏收为 12px。各导航页共用页头和工作区留白，内容区至少延伸到视口底部的共同间距，长内容按需延伸页面。Windows 主窗使用紧凑的内容间距。设置外框、分析末段面板和活动事件区随可用工作区延伸，项目和表格按内容排列。悬浮导航保留原有尺寸，置于吸顶的实底区域内。Windows 主窗使用 WebView2 的原生悬浮滚动条，滚动条出现时页面宽度保持一致。

所有页面使用导航下方的共用页头。网页页头最小高度为 42px，Windows 主窗为 34px。有无日期控件时内容起点保持一致。今天以日历和前后日按钮查看单日。分析和输入活动的快捷按钮直接应用范围，日期字段打开日历以手选起止日期。首页节奏区的范围选择只影响节奏图和统计摘要。

宽、高均至少为 1000px 时，首页依次纵向展示大尺度的专注进度、当天节奏和时间轴。宽度足够而高度较低时，专注进度与节奏并排，时间轴保留整行。历史日期先展示单日指标，再展示节奏和记录。跨日统计摘要及时间片段按需展开。

手机端品牌、导航和采集按钮保持同一行。窄屏导航保留文字。采集控制使用单个图标按钮，按状态显示暂停、继续或重连。桌面在按钮右边显示状态文字。日期范围快捷选项保留在页面标题区，窄屏时换行。进度环和计时信息保持并排，动作放在其下。半年热力图在网页使用 24px 格高，在 Windows 主窗使用 18px 格高。标题、切换控件与图表沿用面板内边线。窄屏可在图内横向滚动。事件表允许局部横向滚动，纵向随页面延伸。筛选工具栏吸顶位置避让顶部页头。两张分析图可分别切换曲线图或柱形图。小时分布独占整行，使用 0–60 分钟纵轴显示各小时日均专注时长。24 个数据点随容器宽度分配，窄屏减少标签密度。设置通过左侧分类导航切换，窄屏分类位于内容顶部。分类导航与内容共用一个工作区外框。页面每次显示一个设置分类，选中分类由导航标明，内容区显示各字段和操作。偏好在有效操作后自动生效，导出页的起止日期和「导出 CSV」在同一行，按钮右对齐。

## Elevation & Depth

焦点提示沿用控件的圆角轮廓，使用细绿线和浅绿外缘。组合输入框由外层显示焦点。内容面板主要靠实底与间距分层，不默认加阴影。共享 elevation 用于导航、筛选弹层、通知与提示；对话框使用更深的独立阴影。完整阴影值见 sidecar。网页的悬浮导航模糊为 24px 并提高饱和度，Windows 主窗口的导航使用实底。集合工具栏模糊为 20px，Windows 活动页的筛选工具栏使用实底和细边框。弹层背景模糊为 7px。

减少透明度偏好启用时，悬浮导航与工具栏改为实底，关闭背景模糊；不支持 backdrop-filter 时也提供实底回退。减少动效偏好关闭 animation 与 transition。通常控件过渡为 180ms，弹层进入为 200ms，进度环为 650ms。

## Shapes

面板、输入框、按钮、工具栏、对话框使用 frontmatter 的各自圆角，避免所有表面同形。悬浮导航为更饱满的圆角容器；图标按钮与进度环使用圆形。年度活动单元是 2px 小圆角，保持数据密度。

## Components

- **按钮：** primary、soft、quiet、outline 共用紧凑形态。hover 轻微降低亮度，按下位移 1px；禁用态降低透明度并更改指针。深色主按钮使用深色前景。
- **输入与筛选：** 日期范围入口按开始日期、分隔符、结束日期三段居中。快捷选项立即应用，点击日期入口可打开日历编辑并确认。集合搜索为无边框输入，放入 sticky 玻璃工具栏。事件类型在查询时筛选，文字搜索针对显示的最近 100 条。
- **导航：** 顶部提供今天、分析、活动、截图和设置。Windows 主窗由系统标题栏显示名称和图标，应用导航靠左，采集状态和操作靠右。选中态使用绿色浅底和 `aria-current`。历史记录通过“今天”页的日期选择器访问，分析页选日只改变当前筛选范围。全局导航保持精简，窄屏隐藏项目名称文字，保留标志和导航。搜索留在需要它的记录与活动区。
- **截图选区：** 初始显示鼠标所在屏幕的全屏预览。选区内保留原图，选区外使用暗色遮罩。单击或拉框松手后才显示八个浅色填充、深绿色描边的缩放手柄和工具栏。工具栏使用分组图标和延迟悬浮提示。颜色随标注工具展开，文字工具显示字号，其余标注工具显示线宽。矩形、椭圆、直线和箭头绘制后自动选中。拖动轮廓或已选中矩形、椭圆的内部可以移动图形。「选择图形」也支持直接点选矩形或椭圆的内部。选中时分别显示八点、四点或两个端点的浅色手柄。直线在绘制及调整端点时吸附到接近的水平或垂直方向。控制点仅在编辑时显示。撤销旁的垃圾桶在选中标注时启用，也可按 Delete 删除。撤销恢复对象原来的位置和叠放顺序。图内文字输入使用透明背景，保留文字下方的原图。输入时显示随文字增长的外框，Enter 换行，点击框外放置，双击继续编辑。落字沿用输入时的颜色、字形和位置。选中文字显示外框和四个角点，拖动文字可移动，拖动角点固定对角等比缩放。备注面板按工具栏宽度展开，整块一起避让屏幕边缘。点击勾或按 Enter 完成，保存图内标注、底图及独立备注。已保存的标注可在时间轴中继续编辑。有备注时，自动复制使用与时间轴相同的图文格式。点击 × 取消，Esc 优先放弃正在编辑的图内文字。确认并成功复制后，选区所在屏幕中央短暂显示深灰圆角提示，勾图标下方显示「已添加到剪贴板」。置顶按钮打开临时图片窗口。窗口使用紧凑深色标题栏及 Windows 窗口控件，多张可同时打开并独立操作。置顶不存入时间轴或剪贴板，关闭窗口即释放图片。
- **设置：** 各分类使用共用的分组和设置行。分组标题使用较大的字号与较重的字重，字段标签使用次级文字色。悬停、键盘聚焦或点按分组标题文字时显示用途说明。横线分隔功能组。内容使用面板的可用宽度，桌面统一标签和控制列，窄内容区将标签与控件上下排列。
- **截图快捷键：** 「设置 → 键盘」使用共用的设置行，与锁定键提示同页。右侧按钮显示键盘图标和已注册的组合键，尚未注册时显示「无」。点击按钮后按下有效组合键即提交注册，行下保留应用反馈。
- **MCP 设置：** 使用共用的设置行、开关与反馈。预览显示 Codex 的 `config.toml` 配置并遮住授权值。启用后可通过配置区右上角的复制图标复制完整配置。总开关、复制按钮与工具开关使用同一条中心线。配置下方逐行列出工具名称、调用标识、描述和独立开关。桌面分列，窄屏将描述移到每行名称下方。
- **截图时间轴：** 桌面使用固定外框及 1:3 分栏，较窄时为列表工具栏保留宽度。两侧工具栏下沿使用连续的细分隔线和轻阴影，竖向分栏线保持清晰，列表与详情独立滚动。左侧以「新建记录」为首个时间轴节点，其余节点按日期分组，以固定高度显示缩略图、时间、数据库记录编号和下方的备注摘要。摘要下方固定一行显示彩色标签，宽度足够时最多两枚，较窄时显示一枚，其余用 `+N` 表示。标签背景使用已保存颜色，文字随背景使用黑色或白色。标签管理在同一窗口显示取色面板，提供常用色块、三个颜色滑杆和 HEX 输入。编号位于时间右侧，同栏时间的起始位置对齐。未读标记与时间和编号同一行，靠卡片右侧对齐。缩略图铺满卡片内高，图片等比缩放、水平及垂直居中，保留完整画面。批量选择入口与竖线对齐。批量选择时，点击其他卡片先查看详情，点击当前卡片可勾选或取消。当前卡片使用浅色底，已勾选的卡片显示绿色边框和阴影，等大的圆点原位显示勾选，竖线穿过圆心并贯穿列表的滚动区域。日期标题以短横线接到竖轴，上下留白等距，日期右侧显示星期或「今天」。接近列表底部时自动接续更早记录，保留当前阅读位置。加载失败可在列表末尾重试。搜索、筛选和自动刷新位于列表右上角。搜索图标在同一行向左扩展为一个带输入的控件，匹配备注内容。筛选菜单中的「日期范围」打开共用日历，可单独清除。备注筛选在同一菜单提供「不限备注」「有备注」「无备注」。日期范围、有无备注、阅读状态和搜索可叠加，在分页前查询全部记录。自动刷新在前台更新，切到后台时暂停。新建记录的保存位于右上角，草稿在当前浏览器中持续保留，窄屏详情可通过左上角返回列表。有图片或非空白备注时才能新建。已有记录的备注在输入停顿或离开输入框后自动保存，保存成功后更新节点摘要，非空备注新增或改变后标为未读。单条或批量复制成功后清除未读标记。给已有文字记录添加图片后自动保存并更新缩略图，保存失败时保留图片预览和重试入口。图片的放大和涂鸦入口位于右上角。标注工具位于下方，图形选择与控制点和 Windows 截图交互一致。「文字」工具在图片内打开随内容扩展的透明输入框，Enter 换行，点击框外放置，双击继续编辑。文字可移动和四角等比缩放，外框与角点只在编辑时显示。选择对象后可修改其颜色、调整适用的线宽或字号，也可删除所选对象。关闭及保存位于标注窗口右上角。保存后重新进入涂鸦仍可编辑各标注，时间轴显示合成图。阅读和编辑的备注区最少预留四行，随内容增长到详情底部的固定留白，再在备注区内滚动。拖动分隔条只改变图片高度，备注仍按内容决定高度。切换记录恢复默认的图片高度。窄屏默认显示完整时间轴。打开节点时，详情从底部滑入并覆盖时间轴，关闭后回到列表原来的位置。
- **面板与披露：** 主内容使用实底 panel；次要摘要用 details/summary 展开，展开箭头旋转。不要将必要状态放入折叠区。
- **进度与图表：** 今日进度环显示已读取的今日专注时长。旁边的标题、计时和时间各占一行，状态变化在相同位置更新。柱状图、时间轴与年度单元可选择，鼠标和键盘焦点均有可见反馈。
- **弹层与反馈：** 原生 dialog 承载日期与片段详情；片段详情随数据重绘更新，关闭后回到原入口或主内容。通知使用 polite live region；失败保留错误信息。
- **焦点：** 通用 focus-visible 使用主强调色 3px 轮廓及 4px 偏移；SVG 图表有专门焦点描边。顶部保留“跳到内容”。这些是实现事实，不替代辅助技术与跨浏览器验收。

## Do's and Don'ts

### Do:

- Do 复用现有颜色变量、按钮变体与页面标题层级。
- Do 保留状态文字、单位、数据更新时间和失败反馈。
- Do 保留键盘焦点、跳到内容、弹层关闭后的焦点恢复。

### Don't:

- Don't 把玻璃材质扩展到全部内容面板。
- Don't 把键鼠次数或估算专注时长包装成生产力评分。
- Don't 注入假历史数据，或用零值替代读取失败。
- Don't 为此界面加载外部字体、图片化界面或框架运行时。

图表以容器实际宽高绘制，文字保持原比例。首页柱图空间紧张时可横向滚动，纵轴固定。柱条浮层保留精确读数，方向键可切换柱条。分析页半年热力图用四舍五入的整数辅助扫读。多日趋势图在数据点显示一位小数的小时数，日期和数值按图宽同步抽取。两张图均可用指针或方向键查看精确值，切换图表形式时沿用相同坐标。

图表浮层数值为 13px，日期为 10px，内边距 8px × 10px，按内容确定宽度。普通提示为 11px。
