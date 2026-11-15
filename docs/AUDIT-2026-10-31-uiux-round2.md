# TT_AutoManga UI/UX 审计报告 — 第 2 轮（修复复检）

> 审计对象：TT_AutoManga（本地漫画生产流水线；FastAPI + React）
> 访问方式：`python -m backend.main 5180` → `http://127.0.0.1:5180`（运行中）
> 复检时间：2026-10-31（同日第 2 轮；第 1 轮报告见 git 历史与本文件 v1）
> 复检员：ui-ux-auditor
> 复检范围：第 1 轮全部 19 项发现（UIV-001~007、UIX-001~012）逐条重验 + 3 页 axe 复跑 + 键盘走查 + 移动端复测
> 代码基线：`frontend/dist/index.html` 构建于 2026-10-31 09:17（晚于全部 src 修改，实测加载 bundle `index-u5ZlI9iK.js`，非旧缓存）

---

## 0. 复检结论（30 秒版）

- **总分从 1.6 → 2.84 / 4（视觉 2.63、交互 3.02），等级 high_friction → usable_with_friction。**
- **第 1 轮的 3 个 critical 全部修复并实测通过**：Prompt Lab 白屏（含崩溃场景项目复现验证）、Composer 导出按钮被覆盖、移动端核心动作不可达。
- **7 个 high 全部修复**：Composer 页面水合、生成失败内联报错、分镜删除确认、导航可聚焦+焦点可见+aria-label、空项目导出禁用。
- axe 复跑：**Storyboard 从 5 类 45 节点 → 1 项 moderate；Composer 从 8 节点（含 3 critical）→ 0 违规**。
- 未做（原本月排期项，符合预期）：深色模式、字号 type scale token、语义色阶梯。
- **能否对外：本地/受控用户可以。** 对外发布前建议在 SwarmUI + LLM 可用环境下补测两条成功路径（本轮环境不可用，沿用第 1 轮声明）。

---

## 1. 逐条复检结果

### Critical（3/3 修复）

#### UIX-001 Prompt Lab 白屏崩溃 — ✅ 已修复（实测通过）
- 代码：`PromptLabTab.tsx:471-472` 改为 `panel.prompt?.turbo / panel.prompt?.tags?.join`；新增 `src/components/ErrorBoundary.tsx` 并在 `App.tsx` 挂载。
- 实测：打开崩溃复现项目（魏征斩龙王-重制版，20 卡含 10 个无 `prompt` 字段）→ Prompt Lab **完整渲染**，20 张卡片全部显示「No prompt yet...」兜底（`r2-04-promptlab-crashcase.png`）。连续两次载入均无白屏。
- 附带改善：无项目时 Prompt Lab 亦正常渲染空态。

#### UIX-002 Composer 导出三键被属性面板覆盖 — ✅ 已修复（实测通过）
- 代码：`.composer-toolbar` 改为 `flex-wrap: wrap` + 分组结构。
- 实测（1440×900）：工具栏 `scrollWidth 872 = clientWidth 872`（**overflow: false**，修复前 1091 > 872）；`button[title=Export]` 现位于 x=474,y=173，`elementFromPoint` 命中按钮自身（**可点击**，修复前命中 `composer-properties-header`）；60%/+/− 缩放控件与 Unsaved 全部可见；项目名 + 保存/导出图标换行到第二行展示（`r2-03-composer-toolbar.png`）。

#### UIX-003 移动端核心动作不可达 — ✅ 已修复（实测通过，采用降级方案）
- Storyboard（390×844）：`Generate Storyboard` **x=80 在屏内**（修复前 x=615 屏外且无横向滚动）；`scrollWidth=390` 无横向溢出；分镜卡单列可读（`r2-07-mobile-storyboard.png`）。
- Composer（390×844）：0 宽画布改为**优雅降级引导**——「Visual Composer / The composer needs a wider screen — please open TT_AutoManga in a desktop browser (≥1024px) to edit pages.」（`r2-08-mobile-composer.png`）。正是第 1 轮建议的两个方向之一（明确告知优于静默断裂）。
- 断点体系：新增 `max-width: 768px / 1366px / 1500px`（UIX-012 一并修复）。

### High（7/7 修复）

#### UIX-004 Composer 不水合已存页面 — ✅ 已修复（实测通过）
- 代码：`ComposerTab.tsx:142-144, 254-255` 从 `currentProject.composerPages` 初始化。
- 实测：打开「魏征斩龙王-重制版」（8 pages）→ PAGES 面板显示 **cover + v2-1 ~ v2-7 共 8 页缩略图**，画布正确渲染封面页 artwork（`r2-03-composer-toolbar.png`）。修复前是空白 Manga 4。

#### UIX-005 生成失败 = 原生 alert — ✅ 已修复（实测通过）
- 代码：`StoryboardTab.tsx` 中 3 处 `alert()` 全部移除（grep 0 命中）。
- 实测（LLM 无 key → 401）：**内联红色错误条**（`role=alert`、带 × 关闭按钮）：「Generation failed (HTTP 200): API Error 401: Authentication Fails (governor). **Check the API key in Settings.**」——无原生弹窗、输入文本保留（`r2-06-generate-error.png`）。
- 残留 nit：措辞「failed (HTTP 200)」对非技术用户略困惑（后端 200 包装体内的 API 401），建议简化为「Authentication failed — add your API key in Settings」。

#### UIX-006 分镜删除无确认 — ✅ 已修复（实测通过）
- 代码：`StoryboardTab.tsx:59` `if (!confirm(t.storyboard.confirmDeletePanel)) return;`；trash 按钮补 `aria-label="Delete panel"`。
- 实测：点击 trash → **原生 confirm 弹窗出现**（与第 1 轮「点击即删」对比）；取消后面板数保持 20，数据无损。（弹窗期间 CDP 自动化挂起属测试工具限制，弹窗存在本身即证据。）

#### UIX-007 导航键盘不可达 + 焦点不可见 — ✅ 已修复（实测通过）
- 代码：`Sidebar.tsx` nav-item 改为 `<button>`；`globals.css:216` 新增 `:focus-visible` 全局规则（含注释说明不误伤鼠标用户）。
- 实测：`.nav-item` 为 `BUTTON, tabIndex=0`，`focus()` 成功落焦；键盘焦点环 **solid 3px 可见**；axe 的 `button-name ×20`、`label ×3`、`select-name ×1` 全部消失。
- 残留 nit：`heading-order`（h1→h3 跳级）1 项 moderate 仍在。

#### UIX-008 空项目 Export 零反馈 — ✅ 已修复（代码验证）
- `ComposerTab.tsx:818-826`：Export/Save Draft 均 `disabled={!hasExportableContent}` + `title=nothingToExport` 提示。

#### UIX-009 / UIX-010 / UIX-011 / UIX-012 — ✅ 全部修复（代码 + 实测）
- `prefers-reduced-motion` 全局兜底已加（globals.css:516）；framer-motion 已从依赖移除。
- 新项目落地逻辑：`ShowcaseTab.tsx:104` `setActiveTab(project.panels?.length ? 'composer' : 'storyboard')`——空项目落 Storyboard、有内容落 Composer，语义明确。
- 项目名常驻：页头 h1 旁以徽章显示当前项目名。
- i18n 硬编码（「生成中…」「关闭」）已移除（grep 0 命中）。
- 断点已补（见 UIX-003）。

### 视觉项

| 发现 | 状态 | 证据 |
|---|---|---|
| UIV-001 Composer #3B82F6 冲突 | ✅ 修复 | `#3B82F6` 全库 grep **0 命中**；`composer.css:646,1254` `accent-color: var(--accent-primary)`；实测滑块已变黑色 |
| UIV-003 --text-muted 2.78:1 | ✅ 修复 | token 改 `#767676`，实测 **4.54:1**；3 页 axe color-contrast 全部消失 |
| UIV-004 无 type scale / 标题 1.5 行高 | ⚠ 部分修复 | 标题 `line-height: 1.2` 已改（globals.css:179）；**字号 token 未建立**（10 种字号仍硬编码，`font-size: var(--…)` 0 使用） |
| UIV-006 Settings 重复标题 | ✅ 修复 | 重复 h2/副标题 grep 0 命中 |
| UIV-005 深色模式缺失 | ❌ 未做 | grep 0 命中（原列本月排期，符合预期） |
| UIV-002 token 收口（字号/断点/z-index） | ⚠ 部分 | 断点/焦点已 token 或规则化；字号 token 未建 |

### 复检中新发现（全部 low）

1. **UIX-013 [low][a11y]** 项目名徽章嵌在 h1 内，AX 可访问名连读为「Composer魏征斩龙王-重制版」——语义混杂，建议徽章移出 h1 或加 `aria-hidden` + 单独元素。effort S。
2. **UIX-014 [low][copy]** 生成失败文案「Generation failed (HTTP 200)」自相矛盾（后端 200 包装 401），建议去掉 HTTP 状态细节只留可行动指引。effort S。
3. **UIX-015 [low][feedback]** 成功反馈仍走原生 `alert()` ×3（Composer 导出成功 `ComposerTab.tsx:495`、角色存模板、PromptLab 导入成功）——失败路径已全部内联化，成功路径建议下轮统一为 toast。effort S。
4. **UIV-008 [low][typography]** heading-order（h1→h3）仍在（Storyboard/Settings 各 1）。effort S。

---

## 2. 复检评分卡

### Pass 1 — 视觉体系（第 1 轮 → 第 2 轮）

| 维度 | v1 | v2 | 依据 |
|---|---|---|---|
| V1 AI 味与原创性 | 3.0 | 3.5 | 蓝色外来体系清除后无任何模板味信号残留 |
| V2 组件库策略与使用深度 | 2.0 | 2.5 | 死依赖移除、焦点环补齐、aria-label 补齐；L0 定位保持但质量提升 |
| V3 风格—产品匹配度 | 2.5 | 3.5 | Composer 归一到黑色 accent，creative 气质下的「自建+系统栈」路线完整成立 |
| V4 设计 token 与体系化 | 2.0 | 2.5 | 断点/focus/动效就位；字号 token 缺位挡住 3 分 |
| V5 色彩系统与对比度 | 1.5 | 3.0 | muted 4.54:1 达标、axe 对比度违规清零；语义色阶梯仍单值 |
| V6 排版、间距与信息密度 | 2.0 | 2.5 | 标题行高 1.2 修复；type scale 仍缺、小字密集仍在 |
| V7 视觉资产一致性 | 3.0 | 3.0 | 维持（单一图标体系、加载态统一） |
| V8 深色模式与主题完整性 | 0.5 | 0.5 | 未实现（排期中） |
| **均分** | **2.1** | **2.63** | |

### Pass 2 — 交互体验

| 维度 | v1 | v2 | 依据 |
|---|---|---|---|
| I1 任务可完成性 | 1.0 | 3.2 | 三处链路断裂全部实测修复；成功路径待环境验证 |
| I2 操作丝滑度与感知性能 | 1.8 | 2.8 | 内联反馈替代阻塞弹窗、加载态完善；骨架屏仍无 |
| I3 交互逻辑自洽与状态模型 | 1.0 | 3.2 | 水合/删除语义/落地逻辑全部闭环；崩溃持久化自锁根除 |
| I4 符合直觉与可发现性 | 1.5 | 3.0 | 项目名常驻、落地逻辑明确、空态有引导；图标导航仍靠 tooltip 但已可聚焦+命名 |
| I5 反馈质量 | 1.8 | 3.2 | 失败反馈全线内联+可行动；成功仍 alert（UIX-015） |
| I6 错误预防与恢复 | 1.2 | 3.0 | 删除确认、可关闭错误条、输入保留；beforeunload 仍无 |
| I7 可访问性 | 0.8 | 3.2 | 导航可达、焦点可见、axe critical 清零、对比度达标；仅剩 heading-order |
| I8 响应式与跨设备 | 0.8 | 2.8 | 移动 CTA 修复 + Composer 明确降级；真实移动编辑仍无（已明确告知） |
| I9 内容与文案 | 1.5 | 2.8 | 硬编码清除、错误可行动；「HTTP 200」措辞与 h1 连读为新 nit |
| **均分** | **1.3** | **3.02** | |

**总分 = (21.0 + 27.2) / 17 = 2.84 / 4 → usable_with_friction（可用，残留打磨项）**

---

## 3. 复检状态矩阵

| 页面 | 加载 | 空 | 错误 | 成功 | 移动 |
|---|---|---|---|---|---|
| Storyboard | ✅ | ✅ 引导文案 | ✅ 内联可行动 | ❌ 环境未测 | ✅ CTA 可达 |
| Prompt Lab | ✅ **（崩溃场景实测通过）** | ✅ | ✅ 内联（沿用） | ❌ 未测 | ✅ 渲染 |
| Assets | ✅ | ✅ | ✅ 徽章+内联（沿用 v1 验证） | ❌ 未测 | 未复测 |
| Composer | ✅ | ✅+**已存数据水合 ✅** | ✅ 空态禁用+tooltip | ❌ 未测 | ✅ 降级引导 |
| Showcase | ✅ | — | ✅ 删除确认（沿用） | — | 未复测 |
| Settings | ✅ | — | — | — | ✅（v1） |

## 4. 剩余行动清单（更新）

### 本周（打磨，全部 S）
1. UIX-013：项目名徽章移出 h1（或 aria-hidden）——AX 可访问名纯净。
2. UIX-014：去掉「(HTTP 200)」字样，错误文案只留可行动指引。
3. UIV-008：h1→h3 补 h2 或降 h3 为 h2（清掉最后的 axe moderate）。
4. UIX-015：3 处成功 alert → toast（与失败内联语言统一）。

### 本月（体系，维持原排期）
1. 字号 type scale token + 收敛 10 种字号（UIV-002/004 剩余部分）。
2. 语义色阶梯（hover/active/disabled）+ 灰阶 9 档。
3. 深色模式（UIV-005）。
4. SwarmUI + LLM 可用环境下补测成功路径与导出进度反馈。

### 可以不管
- 移动端完整编辑能力（已明确降级告知，符合工具定位）。
- beforeunload 未保存提醒（Composer 已有显式 Save Draft，优先级低）。

---

## 5. JSON 摘要（复检轮）

```json
{
  "project": "TT_AutoManga",
  "audited_at": "2026-10-31 (round 2 re-audit)",
  "mode": "live_browser",
  "product_temperament": "creative (inferred)",
  "visual_style_profile": ["黑白极简", "编辑器感", "高留白", "工具型", "体系收敛中"],
  "ai_smell_level": "low",
  "component_lib": {
    "libraries": ["@dnd-kit", "zustand", "react-icons"],
    "depth_level": "L0",
    "mixed": false,
    "pseudo_libs": []
  },
  "token_coverage": {
    "has_source_of_truth": true,
    "source": "frontend/src/styles/globals.css :root",
    "tokenized": {"color": "partial", "spacing": true, "typography": "partial(line-height only)", "radius": true, "shadow": true, "motion": true, "breakpoint": true, "focus": true}
  },
  "scores": {
    "visual": {"V1": 3.5, "V2": 2.5, "V3": 3.5, "V4": 2.5, "V5": 3.0, "V6": 2.5, "V7": 3.0, "V8": 0.5, "avg": 2.63},
    "interaction": {"I1": 3.2, "I2": 2.8, "I3": 3.2, "I4": 3.0, "I5": 3.2, "I6": 3.0, "I7": 3.2, "I8": 2.8, "I9": 2.8, "avg": 3.02},
    "total": 2.84
  },
  "design_maturity": "usable_with_friction",
  "ready_for_users": true,
  "ready_for_users_caveat": "本地/受控用户可用；对外发布前建议在 SwarmUI+LLM 环境补测成功路径",
  "blockers": [],
  "fixes_verified_live": [
    {"id": "UIX-001", "severity": "critical", "verify": "崩溃复现项目下 Prompt Lab 完整渲染 20 卡"},
    {"id": "UIX-002", "severity": "critical", "verify": "toolbar overflow=false, Export elementFromPoint 命中自身"},
    {"id": "UIX-003", "severity": "critical", "verify": "390px CTA x=80 在屏内; Composer ≥1024px 降级引导"},
    {"id": "UIX-004", "severity": "high", "verify": "8 已存页面全部水合(cover+v2-1~7)"},
    {"id": "UIX-005", "severity": "high", "verify": "401 → 内联错误条含 'Check the API key in Settings'"},
    {"id": "UIX-006", "severity": "high", "verify": "confirm 弹窗出现, 取消后 20 卡无损"},
    {"id": "UIX-007", "severity": "high", "verify": "nav=button tabIndex=0 可落焦, 焦点环 3px 可见"}
  ],
  "new_findings_round2": [
    {"id": "UIX-013", "severity": "low", "category": "accessibility", "summary": "项目名徽章嵌 h1 致 AX 名连读"},
    {"id": "UIX-014", "severity": "low", "category": "copy", "summary": "'Generation failed (HTTP 200)' 措辞矛盾"},
    {"id": "UIX-015", "severity": "low", "category": "feedback", "summary": "3 处成功反馈仍用原生 alert"},
    {"id": "UIV-008", "severity": "low", "category": "typography", "summary": "heading-order h1→h3 残留"}
  ],
  "state_matrix_gaps": ["生图/LLM 成功态未测(环境限制)", "导出成功进度未测(同)"],
  "a11y_issues": 2,
  "unverified": [
    {"area": "SwarmUI/LLM 成功路径", "reason": "环境未运行"},
    {"area": "平板/200% 缩放/SR 实机/i18n 切换覆盖率", "reason": "本轮未覆盖（沿用 v1 声明）"}
  ]
}
```

## 6. 复检证据索引（`.audit/uiux/r2-*.png`）

| 文件 | 内容 |
|---|---|
| `r2-01-promptlab.png` | Prompt Lab 正常渲染（无项目） |
| `r2-04-promptlab-crashcase.png` | **崩溃场景项目下 Prompt Lab 20 卡全渲染（UIX-001 修复实证）** |
| `r2-03-composer-toolbar.png` | 工具栏换行不裁切 + Export 可点 + 8 页水合 + 黑色滑块（UIX-002/004/UIV-001 实证） |
| `r2-06-generate-error.png` | 401 内联错误条（UIX-005 实证） |
| `r2-07-mobile-storyboard.png` | 390px 单列布局 + CTA 在屏（UIX-003 实证） |
| `r2-08-mobile-composer.png` | Composer ≥1024px 降级引导（UIX-003 实证） |

*复检中一个自动化标签页被删除确认弹窗阻塞后弃用重开，用户数据无损（20 分镜完好）；审计全程未修改产品代码。*
