# TT_AutoManga UX 审计报告

> 审计对象：TT_AutoManga（本地漫画生产流水线，FastAPI + React）
> 访问方式：本地启动 `py -3.10 -m backend.main 5180` → `http://127.0.0.1:5180`
> 审计时间：2026-10-27 22:08–23:30 GMT+8
> 审计员：ux-auditor

---

## 0. 审查范围

**mode：`live_browser`**（真实启动服务 + Chrome 143 headless 驱动，Playwright 脚本逐步骤操作）

### 已覆盖

| 项目 | 内容 |
|---|---|
| 视口 | 1440×900（桌面）、390×844（移动 iPhone 视口）、320×844（窄屏）、720×450（等效 200% 缩放） |
| 浏览器 | Chrome 143（Blink），桌面 UA / 移动 UA+触摸 |
| 页面 | Storyboard / Characters / Prompt Lab / Assets / Composer / Showcase / Settings 全部 7 个 tab |
| 关键路径 | ① 空库进入 → 新建项目 → 加分镜 → 生图 ② 打开已有作品 → 阅读 → 导出 ③ 分镜文本 → 生成 → 编辑 → 进 Composer 排版 |
| 状态 | 空数据、加载中（Slow 3G）、错误（LLM 401 / SwarmUI 离线）、成功（导出 PDF 完成）、超长文本、重复点击、刷新、深链、切 tab |
| 可访问性 | axe-core 4.x 注入扫描（3 个页面）、键盘-only 走查 14 次 Tab、对比度实测、`prefers-reduced-motion`、200% 缩放 |
| 文案 | 英文界面 + 切到中文后的 7 个页面完整比对 |

### 未覆盖 / 无法验证

| 区域 | 原因 |
|---|---|
| 真实生图成功画面 | SwarmUI(7801) 未运行，无法走完"分镜→出图"成功态 |
| LLM 生成成功态 | `data/settings.json` 中 `api.api_key` 为空，DeepSeek 返回 401 |
| 屏幕阅读器实机（NVDA/JAWS） | 环境无 SR，仅依据 axe + a11y tree 推断 |
| Safari / Firefox | 仅 Chrome |
| 平板与横屏 | 未测 |
| Lighthouse 分数 | 本地 SPA 无生产构建产物指标意义，改用 axe + 实测耗时替代 |
| 真实用户 / 埋点 / 工单 | 未提供 |

---

## 1. 执行摘要

- **体验等级：high_friction（1.5 / 4）**——桌面端熟练用户能把整条链路跑通，但每一个关键节点都有"点了没反应"或"状态丢失"的坑；首次用户和新用户大概率卡在第 2 步。
- **能否对外：不能。** 移动端主操作不可达、Composer 核心按钮被裁切、三处静默失败、删除无确认、刷新丢项目，任何一条都足以让真实用户判定"这软件坏了"。
- **最伤用户的三件事：**
  1. **点了没反应**：分镜生成失败弹两个原生 `alert`（英文技术错误）；Assets 里点 Generate 在 SwarmUI 断开时**零反馈**（无请求、无提示、无 toast）；Composer 导出 20 秒只有按钮变灰。
  2. **工作会丢**：Composer 刷新后回到空白 Manga 4 模板，无未保存警告；分镜卡片删除无确认无撤销（裁剪区图标按钮，误触即丢）。
  3. **核心控件够不着**：移动端 `Generate Storyboard` 位于 x=615（视口宽 390），屏幕外且无横向滚动；Composer 的 `Export` / `Save Draft` / `Save to Showcase` 在 1440 宽下被工具栏裁掉。

---

## 2. 首屏 5 秒印象

1. **不知道项目在哪**（`01-desktop-home.png`）。首屏是"粘贴小说文本"的空文本框，但本地已有 11 部作品。没有任何"继续上次的项目"、项目名、或"打开作品"的入口。想继续昨天的活，必须先猜出左侧第 6 个网格图标是项目管理。
2. **主操作灰着，没说为什么**（`01-desktop-home.png`）。`Generate Storyboard` 是灰色 disabled，页面无任何文字说明"需先粘贴文本"。用户第一反应是"按钮坏了"。
3. **左栏 7 个纯图标**（`01-desktop-home.png`）。无文字标签，只有 hover 才出 tooltip；`Showcase`（作品管理）、`Composer`（排版）、`Assets`（素材）三个概念对中文用户尤其难猜。
4. **视觉层级清楚，留白偏大**（`10-tab-6-settings.png`）。标题/副标题/卡片层级明确，字号字重统一；但设置页表单只占左侧 600px，右侧 700px 全空。
5. **无干扰元素**。没有轮播、弹窗、cookie 墙——这点干净，不需要改。

---

## 3. 评分卡

| 维度 | 分数 | 证据 | 主要问题 |
|---|---|---|---|
| 任务可完成性 | 2.2 | 桌面全链路可走通（31 步）；移动端 `Generate Storyboard` 不可达 | 核心按钮被裁切/屏外，静默失败打断链路 |
| 操作丝滑度 | 1.8 | 阅读器 2515ms、导出 20480ms、缩略图 15px、无骨架屏 | 长任务无进度、页面缩略图不可用 |
| 交互逻辑自洽 | 1.5 | 刷新回空白模板；view/edit 模式数据不同步；无深链 | 状态模型不闭环，用户无法预测 |
| 符合直觉 | 1.6 | "Showcase"=项目管理；全站无当前项目名 | 术语与心智模型错配 |
| 反馈质量 | 1.0 | 2×`alert`、3 处静默失败、0 toast、0 重试 | 失败不可感知、不可行动 |
| 视觉美观与一致性 | 2.5 | 排版规整；但 h1/h3 同名、中英混排、对比度 2.78:1 | 一致性有洞，审美本身不差 |
| 错误预防与恢复 | 1.0 | 分镜删除无确认无 undo；刷新无警告；错误无重试 | 数据丢失路径通畅 |
| 可访问性 | 1.0 | 导航 7 项 `<div onClick>` 全不可聚焦；axe 10 处 violation | 键盘用户无法切换页面 |
| 响应式与跨设备 | 0.8 | 390px Composer 画布不可见；200% 缩放画布压成 70px | 移动端核心功能不可用 |
| 内容与文案 | 1.4 | 中文界面 40%+ 未翻译；错误文案要求"Check console" | 文案不可行动、术语不统一 |
| **总分** | **1.5 / 4** | 14.8/10 维度均分 | 等级：**high_friction** |

---

## 4. 发现列表

### U-001 [critical] [responsive] 移动端主操作按钮位于视口外且不可达
- status: `observed` | evidence_type: `dom` + `screenshot`
- location: `/` → Storyboard tab → `.precision-row > button.btn-primary`（`80-mobile390-storyboard.png`、`80-mobile320-storyboard.png`）
- repro_steps:
  1. 视口设为 390×844，打开首页。
  2. 观察 Detail Level 滑块右侧。
  3. 尝试用手指找到"生成分镜"按钮。
- observed: 按钮 `getBoundingClientRect()` = `x:615, right:715, w:100`，而 `innerWidth=390`。`scrollWidth == clientWidth == 390`，无横向滚动。滑块右侧标签被裁成字面量 `"Ab"`（原为 `Abstract`），`~5-6 panels` 提示完全消失。320px 下同样坐标为 615。
- expected: 内容在 320–390px 内纵向重排，主操作按钮完整可见可点。
- user_impact: 移动端用户完成"文本→分镜"这一首要任务时，找不到执行按钮，任务在第 1 步终止；且没有任何提示说明"请横屏/请用桌面"。
- minimal_fix: 给 `.precision-row` 加 `flex-wrap: wrap`，按钮 `width:100%` 单独占一行。
- long_term_fix: 为 <768px 建立独立布局断点，侧栏改为底部 tab bar，把主操作固定在底部安全区（sticky action bar）。
- effort: M
- confidence: high
- blocks_core_flow: true

### U-002 [critical] [feedback] 分镜生成失败用连续两个原生 alert 报英文技术错误
- status: `observed` | evidence_type: `video`（dialog 事件捕获）+ `code`
- location: Storyboard → `Generate Storyboard` → `POST /api/storyboard/generate`（`50-storyboard-filled.png`、`53-after-alert-dismissed.png`）
- repro_steps:
  1. 粘贴任意中文小说文本。
  2. 点 `Generate Storyboard`。
  3. 观察 524ms 后弹出内容。
- observed: 后端返回 HTTP 200 + `{"panels":[],"error":"API Error 401: Authentication Fails (governor)"}`。前端 `StoryboardTab.tsx:155` 执行 `alert('Error: ' + data.error)`，弹出原生对话框 **"Error: API Error 401: Authentication Fails (governor)"**；紧接着又弹第二个 **"No panels returned. Check console for details."**。点击期间按钮全程 `disabled:false`、无 spinner、无 loading 文案，`body.innerText` 不含任何 generating 字样。
- expected: 就地内联错误卡片，中文说明"API Key 未配置/无效"，提供「去设置」和「重试」两个动作；一次只报一个错，保留已填文本。
- user_impact: 中文用户看到 "governor" 完全无法理解要做什么；"Check console for details" 要求非技术用户开 DevTools。两个 alert 叠弹会打断用户操作，且 alert 不可复制、不可回溯。
- minimal_fix: 用内联 banner 替换 alert，文案改为「未配置 API Key，无法生成分镜」+「前往设置」按钮；`data.panels.length === 0` 与 `data.error` 合并为一次提示。
- long_term_fix: 建立统一错误映射层（HTTP 401/429/500 → 中文可行动文案 + 建议动作），所有 API 错误走同一个 toast/banner 组件。
- effort: S
- confidence: high
- blocks_core_flow: true

### U-003 [critical] [feedback] SwarmUI 断开时点 Generate 完全无响应（零请求零提示）
- status: `observed` | evidence_type: `video`（网络日志 + 20 秒持续观察）+ `code`
- location: Assets tab → 分镜卡片 → `Generate`（`A0-assets-6s.png`、`A2-generate-8s.png`）
- repro_steps:
  1. 在 Storyboard 加 2 个分镜。
  2. 切到 Assets，等右上角显示 `SwarmUI: Disconnected`。
  3. 点任一卡片的 `Generate`（黑色主按钮）。
  4. 观察 20 秒。
- observed: 点击后**网络面板无任何新请求**（只有先前的 `/api/assets/swarmui/test`）。页面文字、按钮状态、卡片内容 20 秒零变化，无 toast、无 `[role=alert]`、无对话框。按钮在 `Disconnected` 状态下仍保持 `btn btn-primary` 黑色可点外观、`disabled:false`。
- expected: 断开时 Generate 应 disabled + 内联说明「生图服务未连接」+「重试连接」；或点击后就地报错并给出启动 SwarmUI 的指引。
- user_impact: 这是产品最高价值动作（出图）。用户点下去像点了张图片，会反复点击、刷新、怀疑软件坏掉，最终放弃整条链路。
- minimal_fix: `swarmUIConnected === false` 时给 Generate 加 `disabled` 与 `title`，并在区块顶部渲染一条可点「重新连接」的警告条。
- long_term_fix: 建立统一的"服务可用性"门控：依赖服务不可用时，所有相关主操作改为带原因的禁用态，并提供一键恢复入口。
- effort: S
- confidence: high
- blocks_core_flow: true

### U-004 [critical] [task_completion] Composer 工具栏溢出，导出/保存三个按钮在 1440 宽下被裁掉
- status: `observed` | evidence_type: `dom` + `computed_style` + `screenshot`
- location: Composer → `.composer-toolbar`（`40-composer-loaded.png`）
- repro_steps:
  1. Showcase →「三体·末日战役」→ 眼睛图标 → `Edit in Composer`。
  2. 看顶部工具栏右端。
- observed: `.composer-toolbar` 的 `scrollWidth=1053`、`clientWidth=872`，溢出 181px。`Save to Showcase`(x=1231)、`Save Draft (local)`(x=1263)、`Export`(x=1295) 三个按钮被压成 30×30 纯图标并落到 `PROPERTIES` 面板下方，视觉上完全不可见；截图在 x≈860 处只剩一个被切断的按钮边缘和缩放的 `−`。
- expected: 工具栏按可用宽度折叠为「核心 3 个按钮 + 更多菜单」，或工具栏可横向滚动；`导出` 这类终点动作必须常驻可见。
- user_impact: 排版完成后的唯一出路（导出/保存）找不到，用户会以为"排完就没了"。这是整条流水线的终点。
- minimal_fix: 给 `.composer-toolbar` 加 `overflow-x:auto` 并让右侧 `PROPERTIES` 面板可折叠；把 `Export` 提到工具栏最右固定位。
- long_term_fix: 工具栏改为优先级分组（Primary / Secondary / Overflow `⋯`），宽度 <1200px 时自动收进 more 菜单。
- effort: S
- confidence: high
- blocks_core_flow: true

### U-005 [high] [error_recovery] Composer 刷新后丢失当前项目，回到空白 Manga 4，无任何警告
- status: `observed` | evidence_type: `video` + `screenshot`
- location: Composer → 浏览器刷新（`40-composer-loaded.png` vs `42-after-reload-composer.png`）
- repro_steps:
  1. Showcase →「三体·末日战役」(33 页) → `Edit in Composer`，等待左侧出现 33 个页面。
  2. 按 F5。
- observed: 刷新后仍在 Composer tab，但内容变成 1 页空白 `Manga 4` 模板（`Blank` 下拉、`Page 1`、四格空框）。界面不显示项目名，所以用户无法判断"我打开的是哪个项目"，只会看到刚排的 33 页全没了。无 `beforeunload` 警告。
- expected: 刷新后恢复上次编辑的项目与页码；或在离开前警告「当前页面未保存，确定离开？」。
- user_impact: 任何误触刷新、崩溃、笔记本断电都等于丢掉整场排版工作。这是本审计中最直接的数据丢失路径。
- minimal_fix: 把 `composerProjectId` + 当前页索引写入 `localStorage`，挂载时自动恢复。
- long_term_fix: Composer 引入草稿持久化（本地 IndexedDB 自动快照 + 服务器保存），并加 `beforeunload` 保护。
- effort: M
- confidence: high
- blocks_core_flow: true

### U-006 [high] [error_recovery] 分镜卡片删除无确认、无撤销、无 toast
- status: `observed` | evidence_type: `code` + `dom`
- location: Storyboard → `.panel-card .panel-header > button.btn-ghost`（`94-panels-added.png`）
- repro_steps:
  1. Storyboard 加若干分镜。
  2. 点分镜卡片右上角垃圾桶图标。
- observed: `StoryboardTab.tsx:63` → `onClick={() => onDelete(panel.id)}` → `projectStore.ts:148` 直接 `filter` 移除。无 `confirm`、无 undo、无提示。按钮为 16px 纯图标，无 `title`、无 `aria-label`（可访问名称为空）。审计中一次误触即让 Panel 1 消失。
- expected: 危险操作要么二次确认，要么提供 5 秒「已删除·撤销」toast。
- user_impact: 分镜表是整条流水线最贵的人工产物（每格都要写 scene/dialogue）。误触即永久丢失，且与旁边的 `Edit` 按钮相距仅数十像素。
- minimal_fix: 加 undo toast（把删除项暂存于 store，5 秒内可恢复）。
- long_term_fix: 统一危险操作规范：非破坏性批量删除走 undo toast，破坏性（删项目）走确认对话框。
- effort: S
- confidence: high
- blocks_core_flow: false

### U-007 [high] [accessibility] 侧边栏 7 个导航项是 div，键盘完全无法切换页面
- status: `observed` | evidence_type: `dom` + `a11y_tree`
- location: `Sidebar.tsx:38` → `.sidebar-nav > .nav-item`（`20-focus-4.png`）
- repro_steps:
  1. 打开首页，不碰鼠标。
  2. 连续按 Tab 14 次。
- observed: 焦点序列只有 3 个元素循环：`TEXTAREA.novel-input` → `INPUT.slider` → `BUTTON`（Add Panel）→ `BODY` → 回到开头。7 个导航项**一次都没有获得焦点**——它们是 `<div onClick>`，无 `tabindex`、无 `role="button"`、无 `aria-label`。`.nav-tooltip` 仅 hover 显示。
- expected: 导航为 `<button>` 或 `<a>`，可 Tab 聚焦、Enter 激活、有可访问名称。
- user_impact: 纯键盘用户与屏幕阅读器用户**无法离开 Storyboard 页**，产品对其完全不可用。
- minimal_fix: `<div className="nav-item" onClick>` → `<button type="button" className="nav-item" aria-current={active}>`，补 `aria-label={t.tabs[tab.id]}`。
- long_term_fix: 引入 eslint-plugin-jsx-a11y，CI 阻断 `click-events-have-key-events` / `no-static-element-interactions`。
- effort: S
- confidence: high
- blocks_core_flow: true

### U-008 [high] [responsive] Composer 在移动端与 200% 缩放下布局崩溃
- status: `observed` | evidence_type: `screenshot` + `dom`
- location: Composer（`81-mobile390-composer.png`、`71-zoom200-composer.png`）
- repro_steps:
  1. 视口 390×844 打开 Composer。
  2. 另测 720×450（等效 200% 缩放）打开同一页。
- observed: 390px 下三栏（PAGES 179px + 画布 + PROPERTIES）挤成一团：**画布完全不可见**，右栏文字被逐字切断成 `PROPERTIE` / `FRAME BORD` / `SNAP TO EDG` / `Snap frame so their edg page edge`，顶部工具栏整体消失。200% 缩放下画布被压成 ~70px 宽的窄条，工具栏只剩 `Select` 和半个 `T`。两种情况下 `scrollWidth == clientWidth`，即不横向滚动、内容被单向裁切。
- expected: 按 WCAG 1.4.10，200% 缩放时内容应重排而非被裁；移动端应提供「只读预览 + 桌面端编辑」的明确降级。
- user_impact: 移动端与低视力缩放用户无法完成排版，且被裁的文字会误导（看不全规则说明就调参数）。
- minimal_fix: <900px 时把 PAGES 与 PROPERTIES 收进抽屉，画布占满宽度；工具栏允许横向滚动。
- long_term_fix: 为 Composer 单独设计窄屏交互（底部工具条 + 可收起面板 + 单页视图），而不是让三栏硬挤。
- effort: L
- confidence: high
- blocks_core_flow: true

### U-009 [high] [smoothness] 页面缩略图被压成 15px 高的细条，33 页无法辨认
- status: `observed` | evidence_type: `dom` + `screenshot`
- location: Composer → `.composer-page-list > .composer-page-thumb`（`40-composer-loaded.png`）
- repro_steps:
  1. 打开「三体·末日战役」进 Composer。
  2. 看左栏 33 个页面缩略图。
- observed: `.composer-page-thumb` 实测 `rect=[104,184,163,15]`，内部 `.composer-page-thumb-inner` 仅 11px 高。页面名 `page1…page33` 字号被压到不可读。每个缩略图内只有几条灰色占位 div，无真实页面内容。
- expected: 缩略图保持 3:4 比例（≥100px 高），或按可用高度均分并支持滚动；至少让用户能靠视觉区分「封面页 / 对白页 / 大格页」。
- user_impact: 33 页的项目里，用户无法通过缩略图定位或复查某一页，只能一页页点开；`Page 1` 之外的页等于盲选。
- minimal_fix: 给缩略图设 `aspect-ratio: 3/4; min-height: 100px`，容器 `overflow-y:auto`。
- long_term_fix: 缩略图改为离屏 canvas 真实渲染（同 `renderPageToImage`），带懒加载。
- effort: M
- confidence: high
- blocks_core_flow: false

### U-010 [high] [copy] 切换到中文后大量文案仍为英文，同屏中英混杂
- status: `observed` | evidence_type: `dom` + `screenshot`
- location: Settings → `Language / 语言` → 中文（`B2-zh-tab6.png`、`B2-zh-tab4.png`）
- repro_steps:
  1. Settings → 滚到底 → 语言选「中文」→ `Save Settings`。
  2. 逐个 tab 查看。
- observed:
  - Settings：`Settings`、`Configure API endpoints and application preferences`、`Reset to Defaults`、`Save Settings`、`OpenAI Compatible API`、`API Endpoint`、`Temperature`、`Max Tokens`、`Save Current as Preset`、`Delete` 全为英文，与旁边的 `留空使用本地默认模型`、`启用思考模式` 混排。
  - Composer：`Page 1`、`Add Frame`、`FRAME BORDER`、`SNAP TO EDGE`、`AUTO GAP`、`Apply`、`Default` 英文，而同屏 `保存模板`、`未保存`、`拟声词` 是中文。
  - Storyboard：`Storyboard Panels (0)`、`~5-6 panels` 未翻译。
  - Showcase：`12 comics`、`New Comic`、`0 pages` 未翻译；h1 为 `作品` 而区块标题为 `作品陈列`。
  - Characters：`Select a character to view details` 未翻译。
- expected: 选择中文后所有用户可见文案为中文；专有名词（API Key/Temperature）可保留英文但需一致。
- user_impact: 目标用户是中文创作者，切到中文后仍在设置页面对整屏英文，最关键的 API 配置项反而没翻译，等于语言功能半失效。
- minimal_fix: 补齐 `i18n/index.ts` 中 `zh` 分支缺失的 key（Settings 整段 + Composer 工具栏 + Showcase 计数）。
- long_term_fix: 加 i18n 覆盖率测试（遍历 zh/en key 集合做 diff），CI 阻断缺 key。
- effort: M
- confidence: high
- blocks_core_flow: false

### U-011 [high] [smoothness] Showcase 加载中显示"0 comics"假空态，无骨架屏
- status: `observed` | evidence_type: `video`（Slow 3G）+ `screenshot`
- location: Showcase，网络限速 2000ms 延迟 / 40KBps（`90-slow3g-showcase-loading.png`）
- repro_steps:
  1. DevTools 网络限速 Slow 3G（latency 2000ms，40KB/s）。
  2. 打开首页 → 点 Showcase。
- observed: 加载期间页面显示 `Showcase` / **`0 comics`** / `Page numbers` / `New Comic`，`skeletons=0`、`cards=0`。8 秒后才变 `11 comics` 并出现卡片。
- expected: 加载中显示骨架卡片（6–8 个灰块），项目计数显示 `—` 或隐藏，而不是断言"0 部作品"。
- user_impact: 慢网用户看到"0 comics"会立即判定**作品全丢了**——这是最伤信任的一种假状态，比白屏更糟。
- minimal_fix: 引入 `isLoading` 状态：加载时渲染骨架卡片，计数区显示骨架宽度条。
- long_term_fix: 全站统一三态组件 `AsyncBoundary(loading | empty | error | data)`，禁止在 loading 期渲染空态文案。
- effort: S
- confidence: high
- blocks_core_flow: false

### U-012 [medium] [intuitiveness] 项目管理被命名为 "Showcase"，且全站不显示当前项目
- status: `observed` | evidence_type: `code` + `dom`
- location: `Sidebar.tsx:22`（FiGrid 图标）+ Showcase tab
- repro_steps:
  1. 首屏看左栏第 6 个图标（网格）。
  2. hover 得 tooltip `Showcase`。
  3. 点开后发现这是「11 comics / New Comic / 每张卡片：查看·编辑·导出·删除」——项目管理页。
- observed: 该页 h1 是 `Showcase`，副标题 `Manage projects and export your manga`，内部标题又是 `Showcase`。而它实际承担的是"作品库 + 阅读器 + 导出"三重职责。与此同时，Storyboard/Assets/Composer 三个编辑页**都不显示当前在编辑哪个项目**。
- expected: 命名为 `作品库 / Comics` 一类的直观词；编辑页顶部常驻当前项目名，可点击切换。
- user_impact: 用户改完分镜想找"我那个项目"，会在 Storyboard 里找遍而不会去点一个叫"展示柜"的图标；进入 Composer 后又不知道自己在改哪一部，只能靠封面图猜。
- minimal_fix: tab 名称改为 `Comics`/`作品库`；在 `.content-header` 加当前项目名 + 面包屑。
- long_term_fix: 引入明确的"项目上下文"——任何编辑页都绑定 `currentProjectId` 并在全局头部展示，切换项目走顶部下拉。
- effort: M
- confidence: high
- blocks_core_flow: false

### U-013 [medium] [logic] 无 URL 路由：深链失效、刷新回默认 tab、无法分享定位
- status: `observed` | evidence_type: `dom` + `code`
- location: `App.tsx`（switch on `activeTab`，无 router）
- repro_steps:
  1. 直接访问 `/composer`。
  2. 直接访问 `/#composer`。
- observed: 两者均返回 HTTP 200，但落地页是 `Showcase`（上次 tab），`h1=Showcase`。URL 始终是 `http://127.0.0.1:5180/`，切 tab 不改变 URL。
- expected: `/composer?project=<id>` 可直接打开对应项目对应页；刷新保留位置。
- user_impact: 无法把"第 12 页那格气泡压到脸上了"直接发给同事定位；多标签页并行编辑会互相覆盖 store。
- minimal_fix: 用 `?tab=composer&project=id` 的 query 参数同步 `activeTab`，启动时读取。
- long_term_fix: 接入 react-router，为每个 tab + 项目 + 页码建立路径。
- effort: M
- confidence: high
- blocks_core_flow: false

### U-014 [medium] [smoothness] 阅读器打开耗时 2.5 秒，翻页导航落在视口外
- status: `observed` | evidence_type: `dom` + `screenshot`
- location: Showcase → 眼睛图标 → `.comic-reader`（`30-reader.png`）
- repro_steps:
  1. Showcase 点第一个作品的眼睛图标。
  2. 计时并观察首屏。
- observed: 从点击到图片出现 **2515ms**。渲染方式是 `comicPages` 全部 `renderPageToImage()` 后把 **base64 data URL** 塞进 `<img>`（`src` 长度 >10KB/页）。600×900 的图在 900px 高视口里从 y=217 铺到 y=1117，`Previous / 1 / 33 / Next` 与 `Back / Edit in Composer` 全部落在视口下方，需要滚动才能翻页。
- expected: 图片按 `max-height: calc(100vh - header)` 缩放；翻页控件固定在视口内（左右悬浮或底部 sticky）；按需渲染当前页而非全部。
- user_impact: 看漫画时每翻一页都要滚动找按钮；打开一本书要等 2.5 秒且无进度。33 页项目首次进入会明显卡顿。
- minimal_fix: `.comic-reader-page img { max-height: calc(100vh - 220px); width: auto; }`，`.comic-reader-nav` 改 `position: sticky; bottom: 0`。
- long_term_fix: 阅读器改用后端 `/api/agent/render` 按页出图（URL 而非 base64），并加预加载相邻页。
- effort: M
- confidence: high
- blocks_core_flow: false

### U-015 [medium] [accessibility] 表单控件缺 label，图标按钮缺可访问名称
- status: `observed` | evidence_type: `axe` + `dom`
- location: Settings / Storyboard（axe `label` ×9、`select-name` ×6、`button-name` ×1）
- repro_steps:
  1. axe-core 扫描 Settings。
  2. 检查 `.icon-btn` 与 `.slider`。
- observed:
  - Storyboard：`<input class="slider" type="range">` 无 label / aria-label（Detail Level 滑块）。
  - Settings：`input[type=checkbox]`（Enable Thinking、Remove Background 等）无 label；`input[type=number]`（Temperature 0.6）无 label；6 个 `<select class="input select">` 无 accessible name；`.icon-btn`（API Key 眼睛图标按钮）**无任何文本**。合计 axe 报 critical ×16。
  - Storyboard 分镜卡片的删除按钮同样无 `title`/`aria-label`。
- expected: 每个控件有 `<label for>` 或 `aria-label`；纯图标按钮必须有可访问名称。
- user_impact: 屏幕阅读器用户听到"滑块"、"按钮"而无从判断用途；语音控制用户无法用"点击删除"定位。
- minimal_fix: 为上述控件补 `aria-label`（避免 DOM 重构）；`.icon-btn` 补 `aria-label="显示/隐藏 API Key"`。
- long_term_fix: 抽出带内置 label 的 `FormField` 包装组件，从源头避免遗漏。
- effort: S
- confidence: high
- blocks_core_flow: false

### U-016 [medium] [accessibility] 新建项目弹窗无 role/aria-modal，焦点不陷阱，Esc 不关闭
- status: `observed` | evidence_type: `dom` + `axe`
- location: Showcase → `New Comic` → `.modal-content`（`60-newcomic-modal.png`）
- repro_steps:
  1. Showcase → `New Comic`。
  2. 连续 Tab 6 次。
  3. 按 Esc。
- observed: `.modal-content` 的 `role`、`aria-modal`、`aria-labelledby` 全为 `null`；输入框只靠 `placeholder="Project name..."`。焦点序列：`Cancel → Create → BODY（逃出弹窗）→ 背景 INPUT → 背景 New Comic → 背景图标按钮`。按 Esc **不关闭**；只有点遮罩或 Cancel 才关（遮罩关闭 ✓）。
- expected: `role="dialog" aria-modal="true"`，焦点循环留在弹窗内，Esc 关闭并把焦点还给触发按钮。
- user_impact: 键盘用户 Tab 两下就"掉"到背景页面，会误以为弹窗已关；屏幕阅读器不会播报这是对话框。
- minimal_fix: 加 `role="dialog" aria-modal="true"`，`useEffect` 里挂 keydown Esc + 首尾焦点循环。
- long_term_fix: 引入 Headless UI / Radix Dialog 一类成熟可访问弹窗原语，全站替换自研 modal。
- effort: S
- confidence: high
- blocks_core_flow: false

### U-017 [medium] [accessibility] 多处文字对比度 2.78:1，低于 4.5:1 要求
- status: `observed` | evidence_type: `axe` + `computed_style`
- location: `.empty-state p`、`.precision-labels > span`、`.text-muted`（项目卡片日期）、`.text-xs.text-muted`（Settings 帮助文本）
- repro_steps:
  1. axe 扫描 Storyboard / Showcase / Settings。
  2. 实测 `color` 与逐层背景色计算对比度。
- observed:
  | 元素 | 前景 | 背景 | 实测比 | 需要 |
  |---|---|---|---|---|
  | `.empty-state p`（空态引导） | `rgb(155,155,155)` | `#fff` | **2.78:1** | 4.5 |
  | `.precision-labels span`（`Abstract`/`Detailed`） | `rgb(155,155,155)` | `#fff` | **2.78:1** | 4.5 |
  | `~5-6 panels` 提示 | `rgb(155,155,155)` | `#fff` | **2.78:1** | 4.5 |
  | 项目卡片 `33 pages • 2026/10/27` | `text-muted` | `#fff` | 未达标（axe serious） | 4.5 |
  | Settings 帮助文本 `Leave empty to use…` | `text-xs text-muted` | `#fff` | 未达标（axe serious） | 4.5 |
  | `.content-header p`（已达标） | `rgb(107,107,107)` | `#fff` | 5.33:1 | 4.5 |
- expected: 正文与提示文字 ≥ 4.5:1。把 `--text-muted` 从 `#9b9b9b` 提到 `#6b6b6b`（5.33:1）即可全部达标。
- user_impact: 空状态引导、项目元信息、设置页帮助文本恰好是"最需要读"的说明性内容，弱视用户和投影/亮光环境下的用户读不到。
- minimal_fix: 修改 `--text-muted` token 为 `#6b6b6b`（或 `#767676`）。
- long_term_fix: 建立色彩 token 与对比度 CI 校验（axe 门槛：critical/serious 为 0）。
- effort: S
- confidence: high
- blocks_core_flow: false

### U-018 [medium] [visual_consistency] 标题层级重复且跳级：h1 与内容区 h3 同名
- status: `observed` | evidence_type: `dom` + `axe`
- location: `App.tsx`（`.content-header h1`）+ 各 tab 内部 `<h3>`
- repro_steps:
  1. 依次打开 Showcase、Settings、Characters。
- observed: 页面出现两个同名标题：header `h1=Showcase` + 内容区 `h3=Showcase`（Settings、Characters 同理：`Settings`/`Settings`、`Characters`/`Character Design (6)`）。DOM 顺序是 `h1 → h3`，跳过 `h2`（axe `heading-order` moderate，3 个页面各 1 处）。
- expected: 页面只保留一个主标题；区块用 `h2`，卡片用 `h3`。
- user_impact: 屏幕阅读器按标题跳读时会连续听到两个相同标题，无法判断区块边界；视觉上顶栏大标题与内容区标题字号接近，层级扁平。
- minimal_fix: 内容区重复标题改为 `h2` 并去掉与 h1 重复的文案（Showcase 区块标题可直接删）。
- long_term_fix: 在布局层统一"页面标题由 header 唯一提供"，tab 内部只允许 h2 以下。
- effort: S
- confidence: high
- blocks_core_flow: false

### U-019 [medium] [copy] 空状态引导指向错误动作，未提示"打开已有项目"
- status: `observed` | evidence_type: `dom`
- location: Assets 空状态（`10-tab-3-assets.png`）、Prompt Lab 空状态（`10-tab-2-prompt.png`）
- repro_steps:
  1. 已有 11 个项目的库，直接打开 Assets。
- observed: Assets 显示 `No panels to manage` / `Go to Storyboard tab to create panels first.`；而实际用户该做的是「去作品库打开一个已有项目」。同一状态下 Prompt Lab 的 `Select a panel...`、`Generate`、`Copy`、`Save` 全部灰色 disabled 且无任何说明。
- expected: 空状态区分两种成因：「还没有项目」→ 引导新建/打开；「有项目但未加载」→ 引导去作品库打开。禁用按钮旁说明原因。
- user_impact: 老用户有 11 部作品，却被告知"先去创建分镜"，会以为项目被清了；新用户面对一片灰按钮不知道缺什么条件。
- minimal_fix: 空态文案按 `projects.length > 0` 分支；disabled 按钮加 `title` 说明前置条件。
- long_term_fix: 空状态组件化，强制传入「成因 + 下一步动作 + 为什么不能用」三要素。
- effort: S
- confidence: high
- blocks_core_flow: false

### U-020 [medium] [logic] 阅读模式的打开动作不加载 panels，导致其它 tab 显示 0 分镜
- status: `observed` | evidence_type: `code`
- location: `ShowcaseTab.tsx:82-105` `handleLoadProject`
- repro_steps:
  1. Showcase 点「三体·末日战役」的眼睛图标（`action='view'`）。
  2. 切到 Storyboard / Assets。
- observed: `action='view'` 分支只 `setCurrentProject` + `setComposerProjectId`，**不调用 `loadProjectWithImages`**；只有 `action='edit'` 才加载 panels。因此看完漫画切到 Storyboard，看到的是空的 `Storyboard Panels (0)`，而不是刚看的 77 个分镜。
- expected: 同一项目在"看"和"改"之间切换时，编辑区数据一致。
- user_impact: 用户看完作品想改一格，切到 Storyboard 发现是空的，会误判"分镜没保存"并重复生成，浪费时间与算力。
- minimal_fix: `action='view'` 分支也调用 `loadProjectWithImages(project.id)`。
- long_term_fix: 把"当前项目"作为唯一真源，任何入口打开项目都走同一个 `openProject(id)` action。
- effort: S
- confidence: high
- blocks_core_flow: false

### U-021 [medium] [feedback] 导出 20 秒无进度无成功提示；删除用英文原生 confirm
- status: `observed` | evidence_type: `video` + `code`
- location: Showcase 卡片 → `Export PDF` / `Delete`（`61-exporting.png`、`62-export-done.png`）
- repro_steps:
  1. Showcase 点「三体·末日战役」的下载图标。
  2. 计时，观察按钮与页面反馈。
  3. 点垃圾桶图标。
- observed: 导出期间按钮仅 `disabled`（图标不变、无 spinner、无文字、无百分比），实测 **20480ms**；完成后无 toast、无"已导出"确认，只有浏览器下载栏。中途刷新或切 tab 无提示，失败分支只 `console.error`（`ShowcaseTab.tsx:149`），用户永不可见。删除走原生 `confirm('Are you sure you want to delete this project?')`（英文）。
- expected: 导出用带阶段的进度（渲染第 n/33 页）+ 完成 toast「已导出 PDF·打开文件夹」；失败给可重试的错误条。删除确认改中文、说明后果。
- user_impact: 20 秒里用户无法区分"在跑"和"卡死"，会重复点击或关闭页面；导出失败时用户会认为文件已生成，去文件夹里找不到。
- minimal_fix: 导出按钮进入 `loading` 态并显示 `导出中…`，完成后 toast；删除确认文案中文化并写明"将删除 N 页内容"。
- long_term_fix: 长任务统一接入任务队列 UI（进度 + 可取消 + 失败重试），替换所有 `disabled` 占位。
- effort: M
- confidence: high
- blocks_core_flow: false

### U-022 [low] [visual_consistency] 超长项目名把卡片撑高，破坏网格对齐
- status: `observed` | evidence_type: `dom` + `screenshot`
- location: Showcase → `.project-card .project-info`（`93-longname-card.png`）
- repro_steps:
  1. `New Comic` 输入 100+ 字项目名 → Create。
- observed: 标题区 `rect = 209×168px`（其它卡片约 20px），卡片高度随之翻倍，同排卡片顶对齐但底部参差；标题未截断。
- expected: 标题 1 行 + `text-overflow: ellipsis`，hover 显示全名。
- user_impact: 单个长名项目会让整行网格失衡，作品多时列表节奏断裂。属打磨项。
- minimal_fix: `.project-info p { display:-webkit-box; -webkit-line-clamp:2; overflow:hidden; }`
- long_term_fix: 在创建时限制名称长度并在输入框内提示。
- effort: S
- confidence: high
- blocks_core_flow: false

### U-023 [low] [accessibility] 未适配 prefers-reduced-motion
- status: `observed` | evidence_type: `computed_style`
- location: `.content-body.animate-fadeIn`
- repro_steps:
  1. 以 `reducedMotion: 'reduce'` 启动浏览器。
  2. 读取 `.content-body` 计算样式。
- observed: `animationName: fadeIn`、`animationDuration: 0.3s` 仍生效；页面内仅 1 个带动画元素，全站无 `@media (prefers-reduced-motion: reduce)` 规则。
- expected: 减弱动效偏好下动画时长归零。
- user_impact: 前庭功能敏感用户每次切 tab 都会看到淡入；影响面小但易修。
- minimal_fix: 全局加 `@media (prefers-reduced-motion: reduce) { * { animation-duration: .01ms !important; transition-duration: .01ms !important; } }`
- long_term_fix: 动效统一走 token，默认尊重系统偏好。
- effort: S
- confidence: high
- blocks_core_flow: false

### U-024 [low] [intuitiveness] 语言开关埋在 Settings 最底部，默认英文
- status: `observed` | evidence_type: `dom` + `code`
- location: `SettingsTab.tsx:691`「Default Settings → Language / 语言」
- repro_steps:
  1. 打开 Settings（scrollHeight 2156 / clientHeight 790）。
  2. 向下滚动到最后一屏寻找语言选项。
- observed: 语言下拉位于设置页 `Default Settings` 区块最底部，需滚动约 1400px 才能看到；`data/settings.json` 中 `language: "en"`。
- expected: 中文用户首次进入即为中文（或按 `navigator.language` 判定）；语言开关放页首或顶栏。
- user_impact: 中文用户要先把英文界面读完才能找到切换语言的入口。
- minimal_fix: 首次启动按 `navigator.language` 设默认语言；语言选择移到 Settings 顶部第一块。
- long_term_fix: 顶栏常驻语言切换。
- effort: S
- confidence: high
- blocks_core_flow: false

### U-025 [low] [intuitiveness] 同名项目在作品库中无法区分
- status: `observed` | evidence_type: `dom` + `screenshot`
- location: Showcase 网格（`10-tab-5-showcase.png`）
- repro_steps:
  1. 打开 Showcase。
- observed: 列表中出现两组同名卡片：`魏征斩龙王·C-prose`（2 pages / 1 pages）、`魏征斩龙王·B-danbooru`（1 / 1）、`魏征斩龙王·A-danbooru`（1 / 1）。除页数与日期外无区分信息；后三张无封面，仅显示灰块 + grid 图标。
- expected: 显示创建时间到分钟、或允许重命名、或同名自动加序号；无封面时用首帧缩略图或项目首字母占位。
- user_impact: 用户无法判断该点哪一个，容易打开旧版继续改、覆盖新版。
- minimal_fix: 卡片副行加 `创建于 HH:mm`；无封面时渲染 `renderPageToImage(page[0])`。
- long_term_fix: 项目创建时校验重名并提示。
- effort: S
- confidence: high
- blocks_core_flow: false

---

## 5. 关键路径逐步记录

### 路径 A：打开已有作品 → 阅读 → 导出（桌面 1440×900）

| 步骤 | 用户操作 | 看到什么 | 等待 | 截图 | 问题 |
|---|---|---|---|---|---|
| 1 | 打开 `http://127.0.0.1:5180` | Storyboard 空态，`Generate Storyboard` 灰色 | 0.9s | `01-desktop-home.png` | U-019 |
| 2 | 猜测并点击左栏第 6 个网格图标 | 卡片列表 `11 comics` | 1.2s | `10-tab-5-showcase.png` | U-012 U-025 |
| 3 | 点第一张卡片眼睛图标 | 600×900 大图，翻页控件在屏外 | **2515ms** | `30-reader.png` | U-014 |
| 4 | 找 `Next` 按钮 | 需向下滚动才出现 | — | — | U-014 |
| 5 | 点 `All Comics` 返回 | 回到网格 | 0.8s | — | — |
| 6 | 点下载图标导出 PDF | 按钮变灰，无其它变化 | **20480ms** | `61/62` | U-021 |
| 7 | 等结束时找成功提示 | 无 toast，仅浏览器下载 | — | — | U-021 |

### 路径 B：分镜文本 → 生成 → 排版（桌面，LLM 无 key / SwarmUI 离线）

| 步骤 | 用户操作 | 看到什么 | 等待 | 截图 | 问题 |
|---|---|---|---|---|---|
| 1 | 在文本域粘贴 90 字小说 | 按钮由灰变黑（唯一状态提示） | 0.4s | `50-storyboard-filled.png` | — |
| 2 | 点 `Generate Storyboard` | 无 spinner、无 loading 文案，按钮仍可点 | 524ms | `51-storyboard-generating.png` | U-002 |
| 3 | 收到第一个 alert | `Error: API Error 401: Authentication Fails (governor)` | — | — | U-002 |
| 4 | 关闭后再收第二个 alert | `No panels returned. Check console for details.` | — | — | U-002 |
| 5 | 重复点击（模拟重试） | **又发出一次请求**（无防重复） | — | — | U-002 |
| 6 | 改用 `Add Panel` ×2 | 出现 Panel 1/2 空卡 | 0.8s | `94-panels-added.png` | — |
| 7 | 切到 Assets | `SwarmUI: Disconnected`（红点） | 3.5s | `A0-assets-6s.png` | — |
| 8 | 点卡片 `Generate` | **零变化，零请求，零提示** | 20s 观察 | `A2-generate-8s.png` | U-003 |
| 9 | 切到 Composer 想手动排版 | 空白 `Manga 4` 模板 + 1 页 | 1.5s | `10-tab-4-composer.png` | — |
| 10 | 找导出按钮 | 工具栏右端被裁，`Export` 不可见 | — | `40-composer-loaded.png` | U-004 |
| 11 | 刷新页面 | 回到空白 `Manga 4`，无警告 | 1.5s | `42-after-reload-composer.png` | U-005 |

### 路径 C：打开已有项目 → Composer 排版 → 刷新（33 页项目）

| 步骤 | 用户操作 | 看到什么 | 等待 | 截图 | 问题 |
|---|---|---|---|---|---|
| 1 | Showcase →「三体·末日战役」→ `Edit in Composer` | 左栏 33 个 15px 细条缩略图 | 6s | `40-composer-loaded.png` | U-009 |
| 2 | 想点第 2 页 | 细条太小，误点风险高 | 2.5s | `41-composer-page2.png` | U-009 |
| 3 | 想找当前项目名 | 页面无任何项目标识 | — | — | U-012 |
| 4 | 按 F5 | 变回 1 页空白 `Manga 4` | 1.5s | `42-after-reload-composer.png` | U-005 |
| 5 | 切到 Storyboard 确认 | `Storyboard Panels (0)`（因 view 模式未加载） | 0.8s | — | U-020 |

---

## 6. 状态覆盖矩阵

| 核心页面 | 加载中 | 空数据 | 错误 | 成功 | 超长文本 | 无权限 |
|---|---|---|---|---|---|---|
| Storyboard | ❌ 无 loading 态 | ✅ 有空态+引导（文案次优 U-019） | ❌ 原生 alert（U-002） | 未测（无 key） | ✅ 文本域可滚动 | 不适用 |
| Characters | ❌ 无 | ✅ 显示 6 个角色 | ❌ 无错误态 | ✅ 列表可用 | 未测 | 不适用 |
| Prompt Lab | ❌ 无 | ⚠️ 全灰按钮无说明（U-019） | ❌ 无 | 未测 | 未测 | 不适用 |
| Assets | ❌ 无（`Checking...` 3.5s 无指示） | ✅ `No panels to manage` | ❌ 静默无响应（U-003） | 未测（SwarmUI 离线） | 未测 | 不适用 |
| Composer | ❌ 无 | ✅ 自动建空白页（但无说明） | ⚠️ 仅按钮 disabled | ✅ 33 页加载成功 | 未测 | 不适用 |
| Showcase | ❌ 假空态"0 comics"（U-011） | ⚠️ 慢网下误显空态 | ⚠️ 导出失败仅 console | ✅ 11 张卡片 | ⚠️ 撑高卡片（U-022） | 不适用 |
| Settings | ❌ 无 | 不适用 | ❌ 无字段校验错误 | ✅ 保存生效 | 未测 | 不适用 |

**结论：7 个页面里 0 个有真正的加载态，错误态覆盖率 0/7（错误只以 alert 或静默形式出现）。**

---

## 7. 一致性问题清单

| 类别 | 不一致点 | 证据 |
|---|---|---|
| 按钮 | 主按钮语义混乱：Storyboard 的 `Generate Storyboard` 禁用时是灰色（`btn-primary` 被覆盖），Assets 的 `Generate` 在服务断开时**仍是黑色**。同一"主操作"两种可用性表达 | `01-desktop-home.png` vs `A2-generate-8s.png` |
| 按钮 | 破坏性操作两种确认策略：删项目有 `confirm`，删分镜**没有**（U-006） | `dialog-probe.json` / `StoryboardTab.tsx:63` |
| 标题 | h1 与内容区 h3 同名（Showcase / Settings / Characters 三处），且 DOM 跳级 h1→h3 | axe `heading-order` ×3 |
| 间距 | Settings 卡片宽度 600px 固定在左侧，右侧 700px 空；而 Showcase 卡片网格铺满全宽。同一 app 两种内容宽度策略 | `10-tab-6-settings.png` vs `10-tab-5-showcase.png` |
| 字号 | 提示类文字统一 12px，但 `.text-secondary`（12px, #6b6b6b, 5.33:1）与 `.text-muted`（12px, #9b9b9b, **2.78:1**）两种灰度混用于同一层级信息 | U-017 |
| 圆角/边框 | 项目卡片 `.project-card` 有覆写样式（`padding:0; overflow:hidden`），与 `.card` 基础样式不一致，导致 hover 阴影裁切 | `ShowcaseTab.tsx:317-330` |
| 色彩 | 状态点用 `#f00` 类纯红（`SwarmUI: Disconnected`），与全站中性灰/黑主色系脱节，且该行文字用 muted 灰，红点+灰字对比弱 | `A0-assets-6s.png` |
| 图标 | 侧栏 7 个图标 20px 线框（Feather），卡片操作图标 14px 线框，Composer 工具条图标 16px——同一产品三套尺寸 | `Sidebar.tsx` / `ShowcaseTab.tsx:249` |
| 文案 | 中文模式下术语三套：`Showcase` / `作品` / `作品陈列`；`Composer` / `编辑器`；`Assets` / `素材` | `B2-zh-tab5.png` |
| 文案 | 语言混合：Settings 页中文用户看到 `Reset to Defaults`+`留空使用本地默认模型` 同屏 | `B2-zh-tab6.png` |
| 空状态 | Storyboard 空态有图标+标题+引导三段式，Assets 也是；但 Prompt Lab 的 `All Prompts` 区下方**完全空白**，无任何空态 | `10-tab-2-prompt.png` |

---

## 8. 可访问性报告

### 键盘路径结果

- **Storyboard 页可聚焦元素总数：3**（`textarea.novel-input`、`input.slider`、`Add Panel`），14 次 Tab 后循环回起点。
- **侧边栏 7 个导航项：0 次获得焦点**（`<div onClick>`，无 tabindex/role）。键盘用户被永久困在 Storyboard。
- 焦点可见性：`outline-style: none`，`box-shadow: none` → 依赖浏览器默认环，实测聚焦 `textarea` 时无自定义焦点样式，弱于周围边框。
- 弹窗焦点：`New Comic` 弹窗 Tab 2 次后逃逸到背景（U-016）；Esc 不关闭。

### axe-core 扫描（Chrome 143，默认规则集）

| 页面 | violations | 明细 |
|---|---|---|
| Storyboard | 3 | `label`(critical)×1、`color-contrast`(serious)×4、`heading-order`(moderate)×1 |
| Showcase | 2 | `color-contrast`(serious)×5、`heading-order`(moderate)×1 |
| Settings | 5 | `label`(critical)×9、`select-name`(critical)×6、`button-name`(critical)×1、`color-contrast`(serious)×3、`heading-order`(moderate)×1 |
| **合计** | **10 类 / 31 个节点** | critical 16 节点、serious 12 节点 |

### 对比度不达标清单

| 元素 | 前景 | 背景 | 实测 | 要求 |
|---|---|---|---|---|
| `.empty-state p`（空态引导） | `rgb(155,155,155)` | `#ffffff` | **2.78:1** | 4.5:1 |
| `.precision-labels span`（Abstract/Detailed） | `rgb(155,155,155)` | `#ffffff` | **2.78:1** | 4.5:1 |
| `~5-6 panels` 提示 | `rgb(155,155,155)` | `#ffffff` | **2.78:1** | 4.5:1 |
| 项目卡片元信息 `33 pages • 2026/10/27` | `.text-muted` | `#ffffff` | axe serious（<4.5） | 4.5:1 |
| Settings 帮助文本 `Leave empty to use…` | `.text-xs.text-muted` | `#ffffff` | axe serious（<4.5） | 4.5:1 |
| 达标参照 `.content-header p` | `rgb(107,107,107)` | `#ffffff` | 5.33:1 ✅ | 4.5:1 |

### 动效与减弱动效

- `prefers-reduced-motion: reduce` 下 `.content-body` 仍执行 `fadeIn 0.3s`，全站无对应的 media query（U-023）。页面内仅 1 个动画元素，影响面小。

### 缩放与窄屏

| 场景 | 结果 |
|---|---|
| 200% 缩放（720×450 CSS px） | Storyboard 可用；Composer 画布压成 ~70px，工具栏只剩 `Select`，右栏文字可读但布局崩（U-008） |
| 390×844 | Storyboard 主按钮屏外（U-001）；Composer 画布不可见（U-008） |
| 320×844 | 同上，`Generate Storyboard` 仍在 x=615 |
| 横向滚动 | 三种场景 `scrollWidth == clientWidth`，均**无横向滚动**——因为溢出内容被裁切而非可滚动，比出现滚动条更糟 |

### 图片与可访问名称

- 阅读器 `<img alt="Page 1">` ✅ 有 alt。
- 侧栏导航、`.icon-btn`、分镜删除按钮、Showcase 卡片 4 个图标按钮：仅靠 `title`（分镜删除按钮连 title 都没有）。

---

## 9. 优先修复行动清单

> 排序依据：危险等级 × 影响路径 × 修复成本

### 今天必须修（阻塞核心任务或造成误操作）

1. **让 Composer 的导出/保存可见** — U-004 · critical · 影响路径：排版→交付 · effort **S** · 负责：前端 · 验证：1440/1280 宽截图对比，三个按钮均在视口内可点
2. **让移动端主操作可达** — U-001 · critical · 影响路径：文本→分镜 · effort **M** · 负责：前端 · 验证：390/320 宽截图，`Generate Storyboard` 完整可见且点击成功
3. **消除静默失败（分镜生成 + Assets 生成）** — U-002、U-003 · critical · 影响路径：分镜→出图 · effort **S** · 负责：前端 · 验证：断 key / 关 SwarmUI 两种场景下，页面必须出现中文错误条与「重试/去设置」按钮；网络面板确认不再无请求空转
4. **分镜删除加撤销** — U-006 · high · 影响路径：所有编辑 · effort **S** · 负责：前端 · 验证：删除后 5 秒内点「撤销」，分镜恢复
5. **Composer 刷新恢复项目** — U-005 · high · 影响路径：排版 · effort **M** · 负责：前端 · 验证：打开 33 页项目 → F5 → 仍是该项目同一页

### 本周必须修（明显摩擦与关键状态缺失）

1. **补全加载态，去掉"0 comics"假空态** — U-011 · high · effort S · 负责：前端 · 验证：Slow 3G 下截图应显示骨架卡片
2. **页面缩略图恢复正常比例** — U-009 · high · effort M · 负责：前端 · 验证：33 页项目缩略图 ≥100px 高、可辨认
3. **侧栏导航改语义化 button** — U-007 · high · effort S · 负责：前端 · 验证：键盘 Tab 能遍历 7 个 tab 并 Enter 切换；axe `listitem`/`button-name` 通过
4. **补齐表单 label 与图标按钮名称** — U-015 · medium · effort S · 负责：前端 · 验证：axe `label`/`select-name`/`button-name` 归零
5. **对比度 token 调整** — U-017 · medium · effort S · 负责：设计 · 验证：axe `color-contrast` 归零，实测 ≥4.5:1
6. **导出加进度与完成反馈** — U-021 · medium · effort M · 负责：前端+后端 · 验证：导出 33 页时显示页码进度，完成后出现 toast
7. **补齐中文翻译** — U-010 · high · effort M · 负责：内容 · 验证：中文模式下 Settings/Composer/Showcase 截图无英文残留

### 本月排期（一致性与打磨）

1. **Composer 窄屏方案（移动 + 200% 缩放）** — U-008 · high · effort L · 负责：设计+前端 · 验证：390px 与 720×450 下可完成"加框→放图→加气泡"三步
2. **项目上下文与命名重构（Showcase→作品库，全站显示当前项目）** — U-012 · medium · effort M · 负责：设计+前端 · 验证：任意编辑页头部可见项目名；新用户 5 秒内能找到已有作品
3. **引入 URL 路由与深链** — U-013 · medium · effort M · 负责：前端 · 验证：`/composer?project=<id>` 直达对应页；刷新保持位置
4. **弹窗可访问性改造** — U-016 · medium · effort S · 负责：前端 · 验证：Tab 循环不逃逸、Esc 关闭、焦点归位
5. **标题层级与重复标题清理** — U-018 · medium · effort S · 负责：前端 · 验证：axe `heading-order` 归零
6. **阅读器视口适配** — U-014 · medium · effort M · 负责：前端 · 验证：打开耗时至 <800ms，翻页控件无需滚动即可见
7. **空状态文案分流 + 阅读模式数据同步** — U-019、U-020 · medium · effort S · 负责：前端 · 验证：有项目/无项目两种空态文案不同；view 后切 Storyboard 能看到分镜

### 可以不管（记录即可）

1. **U-022 超长项目名撑高卡片** —— 真实作品名很少超 40 字，加 `line-clamp` 即可，不急。
2. **U-023 prefers-reduced-motion** —— 全站仅 1 个 0.3s 淡入，影响面极小，顺手加一行全局规则即可。
3. **U-024 语言开关位置 / 默认英文** —— 单用户本地工具，切一次就存下来了；但若要做中文用户分发，需提前到默认值。
4. **U-025 同名项目无法区分** —— 属于用户自建数据的命名习惯问题，建议在创建时提醒而非强制改造现有列表。

### 如果只能修 3 件

1. **U-003**（Assets 生成静默无响应）—— 这是产品最核心的动作，点了没反应等于产品死掉。
2. **U-005**（Composer 刷新丢项目）—— 用户会因此永久丢失一场排版工作。
3. **U-004**（Composer 工具栏裁切）—— 排完版找不到导出，等于整条流水线走不通。

---

## 10. JSON 摘要

```json
{
  "project": "TT_AutoManga",
  "audited_at": "2026-10-27T23:30:00+08:00",
  "mode": "live_browser",
  "score": 1.5,
  "experience_level": "high_friction",
  "ready_for_users": false,
  "critical_paths_tested": [
    "storyboard->generate->edit (LLM 401 path)",
    "showcase->open->read->export (success path, 20s)",
    "showcase->edit-in-composer->reload (data-loss path)",
    "assets->generate (service-down path)",
    "settings->language->zh (i18n path)",
    "keyboard-only navigation",
    "mobile 390/320 + 200% zoom"
  ],
  "blockers": [
    { "id": "U-001", "severity": "critical", "route": "/ (Storyboard)", "summary": "移动端 Generate Storyboard 位于 x=615，视口宽 390，不可达" },
    { "id": "U-002", "severity": "critical", "route": "/ (Storyboard)", "summary": "生成失败连续弹两个原生 alert，英文技术错误不可行动" },
    { "id": "U-003", "severity": "critical", "route": "/ (Assets)", "summary": "SwarmUI 断开时点 Generate 零请求零反馈，按钮仍显示可点" },
    { "id": "U-004", "severity": "critical", "route": "/ (Composer)", "summary": "工具栏 overflow 181px，Export/Save Draft/Save to Showcase 被裁" },
    { "id": "U-005", "severity": "high", "route": "/ (Composer)", "summary": "刷新回空白 Manga 4 模板，无未保存警告" },
    { "id": "U-006", "severity": "high", "route": "/ (Storyboard)", "summary": "分镜删除无确认无撤销" },
    { "id": "U-007", "severity": "high", "route": "/ (all)", "summary": "侧栏 7 项是 div onClick，键盘无法切换页面" },
    { "id": "U-008", "severity": "high", "route": "/ (Composer)", "summary": "390px 与 200% 缩放下画布被裁至不可用" },
    { "id": "U-009", "severity": "high", "route": "/ (Composer)", "summary": "页面缩略图高 15px，33 页无法辨认" },
    { "id": "U-010", "severity": "high", "route": "/ (Settings/Composer/Showcase)", "summary": "中文模式大量未翻译，同屏中英混杂" },
    { "id": "U-011", "severity": "high", "route": "/ (Showcase)", "summary": "加载中显示 '0 comics' 假空态，无骨架屏" }
  ],
  "top_actions": [
    { "id": "U-003", "priority": "today", "severity": "critical", "effort": "S", "owner": "前端", "verify": "关闭 SwarmUI 后点 Generate，出现中文错误条+重试按钮" },
    { "id": "U-005", "priority": "today", "severity": "high", "effort": "M", "owner": "前端", "verify": "打开 33 页项目后 F5，仍为同项目同页" },
    { "id": "U-004", "priority": "today", "severity": "critical", "effort": "S", "owner": "前端", "verify": "1440/1280 宽截图，三个按钮均在视口内" },
    { "id": "U-001", "priority": "today", "severity": "critical", "effort": "M", "owner": "前端", "verify": "390/320 宽截图，主按钮完整可见可点" },
    { "id": "U-002", "priority": "today", "severity": "critical", "effort": "S", "owner": "前端", "verify": "空 key 下生成，出现内联中文错误+去设置按钮，无 alert" },
    { "id": "U-006", "priority": "today", "severity": "high", "effort": "S", "owner": "前端", "verify": "删除分镜后 5 秒内可撤销" },
    { "id": "U-011", "priority": "this_week", "severity": "high", "effort": "S", "owner": "前端", "verify": "Slow 3G 截图出现骨架卡片，不出现 '0 comics'" },
    { "id": "U-009", "priority": "this_week", "severity": "high", "effort": "M", "owner": "前端", "verify": "33 页缩略图 ≥100px 高且可辨认" },
    { "id": "U-007", "priority": "this_week", "severity": "high", "effort": "S", "owner": "前端", "verify": "键盘 Tab 遍历 7 个 tab 并 Enter 切换" },
    { "id": "U-015", "priority": "this_week", "severity": "medium", "effort": "S", "owner": "前端", "verify": "axe label/select-name/button-name 归零" },
    { "id": "U-017", "priority": "this_week", "severity": "medium", "effort": "S", "owner": "设计", "verify": "axe color-contrast 归零" },
    { "id": "U-021", "priority": "this_week", "severity": "medium", "effort": "M", "owner": "前端+后端", "verify": "导出显示页进度，完成出现 toast" },
    { "id": "U-010", "priority": "this_week", "severity": "high", "effort": "M", "owner": "内容", "verify": "中文模式截图无英文残留" },
    { "id": "U-008", "priority": "this_month", "severity": "high", "effort": "L", "owner": "设计+前端", "verify": "390px 与 720×450 下可完成加框/放图/加气泡" },
    { "id": "U-012", "priority": "this_month", "severity": "medium", "effort": "M", "owner": "设计+前端", "verify": "编辑页头部可见项目名" },
    { "id": "U-013", "priority": "this_month", "severity": "medium", "effort": "M", "owner": "前端", "verify": "/composer?project=<id> 可直达" }
  ],
  "state_matrix_gaps": [
    "Storyboard: loading, error(silent alert), success(untested)",
    "Characters: loading, error, success",
    "Prompt Lab: loading, error, success, empty-explanation",
    "Assets: loading, error(silent), success(untested)",
    "Composer: loading, error, success-feedback",
    "Showcase: loading(fake empty), error(console-only)",
    "Settings: loading, validation-error"
  ],
  "a11y_issues": 31,
  "unverified": [
    { "area": "生图成功态", "reason": "SwarmUI(7801) 未运行，无法验证出图后的卡片/进度/失败重试" },
    { "area": "LLM 生成成功态", "reason": "settings.api.api_key 为空，DeepSeek 返回 401" },
    { "area": "屏幕阅读器实机播报", "reason": "环境无 NVDA/JAWS，仅 axe + DOM 推断" },
    { "area": "Safari / Firefox / 平板 / 横屏", "reason": "仅测 Chrome 桌面与移动 UA" },
    { "area": "Lighthouse 分数（LCP/CLS/INP）", "reason": "本地 dev 静态资源无生产构建，指标不具代表性，改以实测耗时替代" }
  ]
}
```

---

## 11. 需要调用者补充的信息

1. **一段真实使用录屏**（5–10 分钟：从粘贴小说到导出 PDF）——用于校准"熟练用户实际几步完成"，本报告的 31 步是含失败重试的路径。
2. **设计稿 / token 清单** —— 现有 `--text-muted` 只存在于 CSS 变量层，无法确认 `#9b9b9b` 是有意选择还是遗漏；有 Figma/token 表可直接判定 U-017 是 bug 还是设计取舍。
3. **目标用户画像** —— 是"只有作者本人"的本地工具，还是要分发给外部创作者？这决定 U-001/U-008（移动端）是 critical 还是 info。
4. **是否计划接入多用户/云端** —— 影响 U-013（深链）、U-005（草稿恢复）的优先级。
5. **产品语义词表** —— `Showcase` / `Composer` / `Assets` 是否有既定官方中文名，避免我们自创译名造成二次不一致。
6. **SwarmUI 正常运行时的一段录屏** —— 用于补齐"出图成功态"与"生图耗时"两块空白。
