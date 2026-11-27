---
name: "工作专注时间"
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
    fontSize: "46px"
    fontWeight: 550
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
  focus-stage: "24px"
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
    padding: "12px 20px"
  chip-selected:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.blue}"
    rounded: "{rounded.chip}"
    padding: "7px 12px"
  panel:
    backgroundColor: "{colors.panel}"
    rounded: "{rounded.panel}"
    padding: "25px 28px"
  progress-ring:
    width: "248px"
---

# Design System: 工作专注时间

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

## Typography

全站使用 frontmatter 的系统字体栈，无网络字体。Windows 优先使用 Segoe UI 与 Microsoft YaHei UI 的可用字形。今日总时长采用 display；页面标题采用 headline；区块标题采用 title；正文采用 body；辅助说明通常为 label。时长、计时器、表格数字使用 `tabular-nums`，单位降级为较小字号。

当前片段计时器为 43px、400 字重，与今日总时长区分。窄屏已有字号收缩，不能把桌面 display 无条件套用到所有断点。

## Layout

桌面页头最大宽度 1248px，在顶部吸附，品牌、主导航和状态并排。主工作区最大宽度 1160px，左右内边距 40px，底部保留 40px。主要区块以 20px 间距组织；面板内边距见 token。代码中间距并非统一倍数制，提取的 scale 仅是重复使用的值。

当前首页顺序为页面标题与日期切换、今日进度环与当前片段、当天四时段节奏、当日时间轴与可展开的记录详情。统计摘要（跨日范围）与片段说明默认折叠；年度图合并在分析页顶部摘要中，输入事件位于活动页。此顺序描述当前页面，不要求所有新页面复制首页构图。

1100px 以下页头换为两行，导航始终在顶部；内容断点为 1000px、700px、440px：分析与设置逐步改单列，统计指标收为两列；最窄断点才将进度环和当前片段上下排列。年度图与事件表允许局部横向滚动。窄屏导航保持横向文字与图标，360px 以下隐藏导航图标以保留全部文字入口。筛选工具栏吸顶位置避让顶部页头。

## Elevation & Depth

内容面板主要靠实底与间距分层，不默认加阴影。共享 elevation 用于导航、筛选弹层、通知与提示；对话框使用更深的独立阴影。完整阴影值见 sidecar。悬浮导航模糊为 24px 并提高饱和度，集合工具栏为 20px，弹层背景为 7px。

减少透明度偏好启用时，悬浮导航与工具栏改为实底，关闭背景模糊；不支持 backdrop-filter 时也提供实底回退。减少动效偏好关闭 animation 与 transition。通常控件过渡为 180ms，弹层进入为 200ms，进度环为 650ms。

## Shapes

面板、输入框、按钮、工具栏、对话框使用 frontmatter 的各自圆角，避免所有表面同形。悬浮导航为更饱满的圆角容器；图标按钮与进度环使用圆形。年度活动单元是 2px 小圆角，保持数据密度。

## Components

- **按钮：** primary、soft、quiet、outline 共用紧凑形态。hover 轻微降低亮度，按下位移 1px；禁用态降低透明度并更改指针。深色主按钮使用深色前景。
- **输入与筛选：** 日期输入为描边实底；集合搜索为无边框输入，放入 sticky 玻璃工具栏。筛选菜单使用文字与勾号标识选中态；事件搜索只针对已加载记录并保留加载更多。
- **导航：** 顶部提供今天、分析、活动、会话和设置。选中态使用绿色浅底和 `aria-current`。历史记录通过“今天”页的日期选择器访问，分析页选日只改变当前筛选范围。全局导航保持精简，搜索留在需要它的记录与活动区。
- **面板与披露：** 主内容使用实底 panel；次要摘要用 details/summary 展开，展开箭头旋转。不要将必要状态放入折叠区。
- **进度与图表：** 今日进度环是首页主要视觉焦点；柱状图、时间轴与年度单元可选择，鼠标和键盘焦点均有可见反馈。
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

柱形图以容器实际宽高作为 viewBox 并等比绘制，文字保持原比例。柱条 tooltip 使用面板色，仅保留时段/日期与数值；键盘支持左右切换柱条。曲线横轴使用整点或午夜刻度，读数保留真实分组区间。当天分时段、任意范围每日时长和小时分布使用同一柱形图组件。柱顶时长统一保留一位小数并显示单位，浮层保留精确读数。空间紧张时，图内横向滚动，纵轴固定。分析页半年热力图和趋势曲线可以用四舍五入的整数辅助扫读，浮层仍显示精确数据。

共享帮助按钮采用 16px 灰色圆框问号、24px 点击区域。图表浮层数值为 13px，日期为 10px，内边距 8px × 10px，按内容确定宽度；普通说明提示为 11px。设置说明集中在帮助提示中，避免正文重复展示。
