# TT_AutoManga 审核报告 + 施工任务清单
## 布局资产库 · 角色一致性 · 可控性（MOSS/ComfyUI 生态范式对标）

> **审核时间**：2026-11-15 19:27（本地时间）
> **审核角色**：审核 Agent（只审不改）
> **交付对象**：施工 Agent（可直接执行）
> **基线状态**：129 项后端测试全绿（4.64s）；分支 `feat/agent-pipeline`；工作区含 4 个未提交修改文件（见 P0-4）

**审核方式**：129 项测试实跑（全绿，4.64s）→ 服务器在无 SwarmUI/LLM 环境实启动（端口 5181）并跑通降级全流程 → 后端核心模块逐文件比对（agent.py / assembly.py / prompting.py / assets.py / jobs.py / composer_builtins.py / render 全目录）→ 前端 API 调用面全量枚举（frontend fetch 全扫）→ openapi.json 实测（69 paths / 86 ops）。文中所有 `file:line` 均已核实。

---

## A. 总体结论

**当前完成度**：流水线机械层完成度高且质量扎实——129 测试全绿、降级路径实测可用、安全回归测试 14 条、模板↔前端同步测试存在、AGENTS.md 与实现高度一致（本次逐条核验未发现文档失实）。但三大目标能力几乎空白：

| 目标能力 | 现状 | 缺口 |
|---|---|---|
| 布局资产库 | 27 模板是静态列表，前端纯文字 `<select>` 下拉 | 无缩略图、无筛选、无收藏、7 个模板人类不可见、26 个遗留布局成孤儿系统 |
| 角色一致性 | 手写 prompt blocks + 5 个 shot tag | 无参考图提取、无构图模板库、bible 只写不读 |
| 可控性 | API 层单 panel 粒度操作完善 | job 无取消/重试、prompt 无 dry-run、variant 无管理 API、前端从不调用 preview.png / dry_run |

**最大风险（超出所有单项）**：**人类 UI 与 Agent 双轨生图路径行为分叉**。前端唯一生图入口 `POST /api/assets/swarmui/generate`（backend/api/assets.py:117）**完全没有**注入逻辑、PNG 参数嵌入、asset 元数据、variants、img2img——这些全部只存在于 Agent 路径 `_do_generate`（backend/api/agent.py:314-462）。人类用户按 SKILL.md 配好 style/角色块后，在 UI 里生图**一致性配置完全不生效**，必然遭遇项目自己总结过的"外貌漂移"翻车点。这不是缺新功能，是现有承诺失效。

**MOSS 范式移植判断**：

- **可直接移植**（数据/端点层工作，无架构冲突）：
  - 模板缩略图目录（纯几何渲染，不需生图）
  - 构图预设库（纯 prompt 数据 + 注入钩子）
  - prompt dry-run
  - job 取消/重试（payloads 已存内存 JobItem.payload，缺的只是端点）
  - bible 注入 LLM 环节
- **需适配**（不能照搬）：
  - MossPanelDataset 的 196 缩略图 → 我们从模板几何动态渲染（含 user 模板）
  - PanelComposer 的 layout_json → 现有 `elements + corners` 模型已等价表达非矩形，**不引入新格式**
  - Authoring Director T8 整书规划 → 做成"规划→草稿映射→逐项确认"的端点组合而非黑盒
  - Soda 线性流程 → 我们的步骤粒度已够，缺的是 UI 把 dry_run/preview 这些已有能力"显示出来"
- **明确依赖缺口**：参考图→外貌描述。SwarmUI 无 caption/interrogate 端点保证，`backend/core/openai_client.py` 无 vision 支持（无 image content parts）——**不能免费实现**。两条可行路径见 D-1/D-2，需用户确认多模态 LLM 端点可用性或接受本地 tagger 依赖。
- **重要背景**：设置里已有 MOSS-Image 模型在使用（swarmui presets 含 `moss_image_sft` preset，未提交的 swarmui_client.py 改动做了 SFT 步数/CFG 纠偏）——说明"MOSS 作为 SwarmUI 模型"已在用，这正好印证"保持模型无关、吸收工作流范式"是正确方向。

**建议施工顺序**：P0-4（提交基线）→ P0-1（双轨统一）→ P0-2/P0-3 → C/D/E 专项可并行 → D-1/D-2（参考图提取，依赖外部确认，单独里程碑）。

---

## B. 问题清单

### P0（施工前必须处理）

#### P0-1｜人类 UI 生图路径无一致性注入（双轨分叉）

- **证据**：`backend/api/assets.py:117-158` 直接调 `swarm_client.generate_image`，无 style/characters/locations/shot 注入、无 `_embed_png_parameters`、asset meta 为空；对照 `backend/api/agent.py:344-372`（注入）与 402-431（元数据）。CharacterTab 走的 `/api/characters/templates/generate-image`（backend/api/character_templates.py:106-128）同样无注入。前端 API 调用全量枚举确认这就是人类生图仅有的两个入口。
- **影响**：人类用户的外貌漂移；UI 生成图无可复现元数据（`GET /api/agent/assets/{id}` 对它们查不到 prompt/seed）；同一项目两条路径产出不可比。
- **建议**：**统一走 Agent 端点**——前端生图改调 `POST /api/agent/generate`（已支持 panel_id/project_id/inject_characters/variants），assets.py 旧端点保留但内部代理到 `_do_generate`。单一入口、单一元数据。
- **验收**：UI 生成的 panel 图 asset 元数据含 `injected[]` 与 `prompt_format`；同一项目同一角色经 UI 与 Agent 生图的最终 prompt 逐字节一致（测试断言）；129 测试不回归。
- **依赖**：无，应最先做（后续所有注入类任务的地基）。

#### P0-2｜bible 与 locations "只写不读"

- **证据**：`backend/api/agent.py:654-669` 存 bible；`backend/prompting.py` 全文无 bible；后端生成路径 grep bible 仅命中文档字符串；前端 grep bible/location **零引用**；而 `backend/mcp_server.py:98` 与 AGENTS.md §4 明示 "cross-chapter continuity"。
- **影响**：Agent 按 AGENTS.md 写入 bible 后无任何效果；跨章连续性承诺落空，工具可信度受损。
- **建议**：bible 注入两个 **LLM** 环节（不注入图像 prompt——散文会污染 tag 流）：(a) storyboard 生成时拼入 system prompt（`backend/core/openai_client.py:102-140`）；(b) `/api/prompt/enhance` 增加可选 `project_id` 拼入。locations 已在图像注入链中（agent.py:358-362），保留不动。
- **验收**：带 bible 的项目发 storyboard 请求，发出的 system prompt 含 bible 内容（mock LLM 断言）；`replace=false` 追加 panels 时 bible 保持；GET 回读不变。
- **依赖**：P0-4。

#### P0-3｜降级路径收尾：状态可见性 + LLM 连通性测试

- **证据**：实测降级全通（建项目/写分镜/27 模板/dry-run/preview.png/导出全 OK，plan-pages 对无图面板正确返回空计划）；但 SettingsTab 只测 SwarmUI（frontend/src/components/settings/SettingsTab.tsx:94），`backend/api/settings.py` 无任何 LLM test/ping 端点；StoryboardTab 错误提示已修好（200+error → inline 提示，frontend/src/components/storyboard/StoryboardTab.tsx:171-176）。
- **影响**：用户在 SwarmUI/LLM 未配好时只能"点生成→看报错"循环摸索。
- **建议**：(a) 新增 `POST /api/settings/test-llm`（探测端点连通，脱敏返回错误）；(b) SettingsTab 双连通性指示灯（SwarmUI 已有）；(c) `start-swarmui.bat` 纳入版本控制并在 run.bat 流程中引用。
- **验收**：无外部依赖时 UI 可完成手写分镜→模板浏览→组页→导出全流程（API 层本次已实测，UI 层补一次手动验收）；test-llm 对错误端点返回结构化错误而非 500。
- **依赖**：无。

#### P0-4｜版本控制卫生（施工基线）

- **证据**：`git status`：M backend/core/swarmui_client.py（MOSS SFT 步数/CFG 按模型名纠偏）、M backend/main.py（orphan 清理容错）、M run.bat（启动器加固：端口检测/解释器发现/ASCII 强制）、M skills/manga-maker/SKILL.md（新增 §13 对角切分页配方）；未跟踪：start-swarmui.bat、docs/MODEL_COMPLIANCE_AUDIT.md 等。**SKILL.md §13 引用的 `pagelayout.py` 只存在于 `.workbuddy/tmp/`（仓库外）**。
- **影响**：施工 Agent 会把未提交修复当作不存在而重写/覆盖（历史教训：`git checkout --` 曾静默删过未提交修复）；SKILL.md 指向不存在的参考实现会误导 Agent。
- **建议**：先提交全部未提交修复（可分 2-3 个 commit）；`pagelayout.py` 正式收录为 `backend/render/pagelayout.py`（含 split_h/split_v/bbox/corners 函数 + 测试）或改写 §13 引用为内联代码。
- **验收**：`git status` 干净（审计产物除外）；SKILL.md 引用的每个仓库内路径都真实存在（可加一条文档一致性测试）。
- **依赖**：**最先做，是其余一切的前置**。

### P1（核心改进）

| 编号 | 问题 | 详见 |
|---|---|---|
| P1-1 | 布局资产库（缩略图目录+筛选+收藏） | C 专项 C-1~C-6 |
| P1-2 | job 取消/重试 | E-1/E-2 |
| P1-3 | prompt dry-run | E-3 |
| P1-4 | variant 管理 API | E-4 |
| P1-5 | 构图预设库 | D-3 |
| P1-6 | 参考图→外貌描述 | D-1/D-2，依赖外部确认 |

#### P1-7｜项目级一致性设置人类不可编辑（人类/Agent 路径不对称）

- **证据**：CharacterTab 只有 name/description/appearance 三字段（frontend/src/components/characters/CharacterTab.tsx:22，editForm 初始化）；前端 grep `prompt_block`/`bible`/`location` 零引用；项目 `settings.style/characters[].prompt_block/locations/bible` 唯一写入口是 `PUT /api/agent/projects/{id}/settings`。
- **影响**：人类用户想给某章配 style/地点库只能用 API/MCP——违背"人类和 Agent 读写同一 JSON 且体验对等"的定位。
- **建议**：CharacterTab 增加 prompt_block 字段编辑（全局库的 appearance 已当作 prompt block 注入，prompting.py:28，UI 语义打通即可）；StoryboardTab 增加"项目设定"面板（style/locations/bible 三个 textarea + locations 列表编辑）。
- **验收**：UI 修改 style 后，Agent 路径生成的 injected[] 立即包含新 style（同一 JSON 双路径生效）；反向（Agent 写、UI 读）同样成立。
- **依赖**：P0-4。

#### P1-8｜导出全内存渲染（规模上限）

- **证据**：`backend/render/export_service.py:24-26` `_render_pngs` 一次性把**所有页**的 PIL Image 持在 list 中再进 PDF/ZIP。scale 8 时每页 4800×7200 RGBA ≈ **138MB**，20 页书 ≈ 2.7GB 峰值。
- **影响**：长篇 + 高清导出在 16GB 机器上会崩或触发交换。
- **建议**：改生成器流式——逐页 render → 嵌入 PDF / 写 ZIP 条目 → 释放；PDF 页尺寸本就从 page dict 取（export_service.py:49-50），无需预渲染全部。
- **验收**：30 页 scale 8 导出峰值内存 < 500MB；产物与流式前视觉等价（抽查 3 页像素对比）；现有导出测试全绿。
- **依赖**：无。

#### P1-9｜storyboard 错误语义不一致

- **证据**：UI 路径 `POST /api/storyboard/generate` 失败返回 HTTP 200 + `{"panels":[],"error":...}`（openai_client.py:140）；Agent 路径 `POST /api/agent/storyboard` 返回 502（agent.py:208-213）。前端已适配 200 语义，Agent 适配 502 语义。
- **影响**：低（两端各自已适配），但统一错误契约能减少未来维护歧义。
- **建议**：保持现状不动前端，给 `/api/storyboard/generate` 补注释说明双语义有意；或 UI 路径升为 502 + 前端同步改。**推荐前者（零风险）。**
- **验收**：两路径行为与文档一致；无需 UI 回归。

### P2（次要）

| # | 问题 | 证据 | 建议 |
|---|---|---|---|
| P2-1 | `/api/layouts` 孤儿系统（26 布局、CRUD 齐全、数据模型与 composer 不兼容、前端/Agent 零调用） | backend/api/layouts.py 全文；前端 grep 零命中；router 已挂载 backend/main.py:122 | 见 C-5 |
| P2-2 | i18n 残留硬编码英文 | StoryboardTab.tsx:289 等 | 补 key |
| P2-3 | job 表内存态，重启丢历史 | backend/jobs.py:1-4 | 追加 JSONL 落盘（低优先，幂等重提交可接受） |
| P2-4 | plan-pages `dry_run` 前端未用；preview.png 前端零调用 | ComposerTab.tsx:241 固定 `apply:true`；grep 零命中 | 见 E-6 |
| P2-5 | 批量 enhance 串行 await | backend/api/prompt.py:91-97 | asyncio.gather 并发 |
| P2-6 | `GET /api/settings/` 返回体巨大（含全部 system prompts/presets，实测 ~15KB） | 本次实测 | 可加 `?brief=1`，非必须 |
| P2-7 | layouts/character_templates 两路由无 ID 字符集校验（安全审计 F-001~017 未覆盖它们） | layouts.py:86-92 接受任意 id 存 JSON | 收编时统一走项目 id 同款正则 |

---

## C. 布局资产库专项（已有 / 缺失 / 需改造）

| 项 | 状态 | 说明 |
|---|---|---|
| 27 个模板几何（20 常规+3 webtoon+4 dynamic） | **已有** | backend/composer_builtins.py，后端为 source of truth |
| 非矩形分格（corners）全链路 | **已有** | 数据模型 frontend/src/types/index.ts:171-188、渲染裁剪 backend/render/renderer.py:38,117、画布拖角 Canvas.tsx:156-176、属性面板数字编辑 PropertiesPanel.tsx:295-350、`dynamic:true` 整页 keystone（assembly.py:124-143） |
| 自定义模板保存/复用 | **已有** | `/api/composer/templates` CRUD + assembly `kind:user`（assembly.py:215-220）；UI 入口 ComposerTab.tsx:707-714 |
| 模板同步防漂移测试 | **已有** | backend/tests/test_builtins.py 断言前后端 20 个镜像 id 集合 |
| 模板发现端点（含槽位数） | **已有** | `GET /api/agent/templates`（agent.py:534）——但前端从不调用 |
| **缩略图预览** | **缺失** | 前端是纯文字 `<select>` 双 optgroup（ComposerTab.tsx:634-656） |
| **筛选（格数/类型）/收藏/最近使用** | **缺失** | 全 grep 零命中 |
| **7 个模板人类可见性** | **缺失** | webtoon-3/4-mix/6、dyn-×4 前端 composerStore.ts 硬编码集中没有；同步测试只覆盖 20 个 |
| 选模板后输入栏自动增减提示 | **缺失** | build_page 的 warnings（assembly.py:79-81）前端不展示 |
| layout_json 驱动 | **不需要** | elements+corners 已等价；**禁止引入新格式**（见 G） |
| 遗留 `/api/layouts`（26 布局） | **需改造** | 孤儿系统，见 C-5 |

### 施工任务

#### C-1｜模板缩略图端点

`GET /api/agent/templates/thumbnails?scale=0.2` — 服务端按模板几何渲染 slot 矩形+label 编号+corners 形状的 PNG（复用 render_page 或轻量画 slot 图，600×900@0.2=120×180）。覆盖全部 27 个 + user 模板 + `kind:rows` 示例。按模板内容 hash 缓存。**不依赖 SwarmUI**（纯几何）。

**验收**：27+user 全部出图；dyn-* 的斜切形状肉眼可辨；无 SwarmUI 时可用；响应带 `template_id/thumbnail_url/slot_count/kind` 标签数组。

#### C-2｜前端模板浏览器

`<select>` → 缩略图网格组件（点选即用）。标签筛选（格数 1-16、类型 manga/grid/hero/photo/webtoon/dyn/user/custom）、收藏（localStorage）、最近使用（store 记录）。选中后显示"该模板 N 格，当前已选 M panel"与 warnings。

**验收**：网格在无 SwarmUI 下可用；点选行为与旧下拉等价（应用模板到当前页）；收藏持久化；i18n key 补齐。

#### C-3｜前端模板集对齐 27 个

composerStore.ts 补齐 7 个缺失模板（或改从 `/api/agent/templates` 拉取并保留硬编码兜底）；同步测试扩展到全 27 集合。

**验收**：test_builtins 全绿；UI 下拉/网格出现 webtoon 与 dyn 分组。

#### C-4｜建页 warnings 透出

plan-pages/build_page 返回的 warnings 在 UI 展示（toast 或面板）。

**验收**：panel_ids 多于槽位时 UI 可见提示。

#### C-5｜遗留 `/api/layouts` 处置

把其中 composer 没有的形状（album-mosaic、album-1vertical-3horizontal、2-1-2、splash-2strip/3strip、magazine）转录为 composer_builtins 新模板（几何等价转换，一个转录脚本+测试）；随后 layouts.py 标记 deprecated（响应加 warning header），两个版本后删除。

**验收**：新模板缩略图正确；转录前后 panel 几何 diff 为零（脚本断言）；/api/layouts 响应带 deprecation 提示。

#### C-6｜页空间对角模板一等化

pagelayout.py 收录（P0-4）后，将 SKILL §13 配方做成 2-3 个新 builtin（如 `diag-band-3`），并给 build_page 增加"slot 排序陷阱"的自愈或显式警告（§13 记录的跨行桶换位问题）。

**验收**：新模板 preview 视觉正确、共享斜边 gutter 平行；warnings 不再依赖 Agent 手工补偿。

---

## D. 角色一致性专项（三层）

### 层 1｜参考图 → 外貌描述（依赖受限，需明确标注）

**现状**：`character.image` 字段存在、UI 可上传（CharacterTab.tsx:157-166），但**无任何消费方**；`backend/core/openai_client.py` 无 vision（无 image content parts）；SwarmUI 无 caption 端点保证。全局库 `appearance` 已会注入（prompting.py:28）——缺的是"图→appearance"这一步。

#### D-1｜多模态 LLM 提取（推荐主路径）

openai_client 增加图像 content parts 支持；新增 `POST /api/characters/extract-appearance {image, hint?}` → 固定输出 schema 的英文外貌 prompt_block（发型/瞳色/服装/年龄特征，禁剧情词）。**依赖缺口显式化**：用户配置的 LLM 端点必须支持 vision，否则返回结构化错误并提示"更换多模态模型或使用本地 tagger"。

**验收**：mock 多模态 LLM 的端到端测试（上传图→appearance 写入→该角色 panel 注入断言）；非多模态端点的明确错误文案；api_key 沿用现有 masking 规则。

#### D-2｜本地 tagger（可选并行路径）

wd14-ONNX 照 `backend/inference.py` 模式——pinned URL+SHA256、懒下载进 `data/models/`、可选依赖 `backend/requirements-inference.txt` 扩展、不可用时 503+安装提示。输出 danbooru tags 映射为 appearance。

**验收**：与 upscale 相同的降级契约；CPU 推理单图 < 10s（tile 化）；输出 tag 可直接作 prompt block。

两条路径都产出同一 `appearance` 字段，用户可手改后保存——提取是辅助不是权威。

### 层 2｜构图模板库（零外部依赖，纯数据 + 注入钩子）

**现状**：仅 5 个 shot tag（agent.py:465-471 `_SHOT_TAGS`）；无 1-3 人关系构图（面对面/并排/隔桌/背后视角）。

#### D-3｜构图预设库

新增 `data/compositions.json`（~40 条起步：`{id, name, nameZh, person_count:1-3, tags:"facing_each_other, ...", prose:"两人面对面…"}`）；panel 增加可选 `composition` 字段；注入顺序 style→location→shot→**composition**→characters；storyboard LLM 的 JSON schema 增加可选 `composition` 键（两套 system prompt 同步加说明）；MCP `patch_panel` 天然支持，无需新工具；AGENTS.md/SKILL.md 记载预设清单。

**验收**：composition 注入出现在 `injected[]` 与 asset meta；未知 composition 400；person_count≥2 的预设包含关系 tag（facing_each_other 等），不与"单人优先"的 storyboard 系统提示冲突；129 测试全绿+新增注入单测。

### 层 3｜bible 注入

#### D-4 = P0-2（storyboard/enhance 注入）

#### D-5｜bible 追加语义

当前 `PUT settings` 是整字段覆盖（agent.py:668-669），跨章续写时 Agent 必须自带旧 bible 重写。增加 `bible_append: true` 参数（或 MCP `set_project_settings` 加 append 模式）。

**验收**：append 后原文保留+新章接续；重复 append 幂等去重由调用方负责（文档写明）。

---

## E. 可控性专项

### 现状矩阵（本次核实）

| 能力 | 状态 | 证据 |
|---|---|---|
| 单 panel 重生成 | ✅ 有 | agent.py:441-452 |
| 批量异构参数 | ✅ 有 | agent.py:487-505 |
| 布局 dry-run | ✅ 有 | build_page dry_run（agent.py:713-724）、plan-pages 不带 apply |
| 生成元数据追溯 | ✅ 有 | agent.py:402-431 + PNG tEXt |
| 原地重建单页（换模板保 page id） | ⚠️ 部分 | 只能 delete+create，page_id 变 |
| **prompt dry-run** | ❌ 无 | 注入在 `_do_generate` 内部，无法"只算 prompt 不生图" |
| **job 取消/暂停** | ❌ 无 | jobs.py 无任何取消逻辑 |
| **失败项重试** | ❌ 无 | 快照不含 payload（但内存 JobItem.payload 有，加端点即可） |
| **variant 管理** | ⚠️ 部分 | 无列表端点；asset meta 不记 panel_id；换绑靠手工 PATCH |
| job 持久化 | ❌ 无 | jobs.py:1-4 |
| UI QC 闭环 | ❌ 无 | preview.png / dry_run 前端零调用 |

### 施工任务

#### E-1｜job 取消

`POST /api/agent/jobs/{id}/cancel` — Job 加 `cancelled` flag，`_one` 每个 item 开始前检查（jobs.py:61-79），已 running 的 SwarmUI 请求跑完不中断（协作式）。快照的 item 状态加 `cancelled`。

**验收**：取消后 pending 项不再执行、done 项保留、快照如实反映；重复 cancel 幂等。

#### E-2｜失败项重试

`POST /api/agent/jobs/{id}/retry {indices?}` — 用内存 `JobItem.payload` 重跑 error（可指定子集）；job_snapshot 的 items 回显 `prompt`（脱敏不含 base64）。

**验收**：mock 两失败项重试成功后 job 状态 running→done；重试不影响原成功项；重启后 job 丢失返回 404（现状如实）。

#### E-3｜prompt dry-run

GenerateRequest 加 `dry_run` — 返回 `{final_prompt, injected[], negative_prompt, model, steps, cfg, width, height, seed_policy}`，不调 SwarmUI 不落盘。

**验收**：同一 payload dry-run 的 final_prompt/injected 与真实生成 asset meta **逐字段一致**（等价性测试）——这是它作为 QC 工具的资格证。

#### E-4｜variant 管理

(a) 生成时 asset meta 记录 `panel_id`；(b) `GET /api/agent/projects/{id}/panels/{pid}/variants` 列出该 panel 的全部历史生成（url/seed/时间）；(c) 文档化"换绑 = PATCH panel.image"（已有能力）。

**验收**：4 variants 后列表返回 4 条；换绑后 panel.image 生效；meta 含 panel_id。

#### E-5｜项目设定 UI（= P1-7）

CharacterTab 加 prompt_block；StoryboardTab 加 style/locations/bible 面板。

#### E-6｜QC 闭环 UI

页面列表缩略改用 `preview.png`（后端渲染，和导出像素级一致——比 CSS 色块真实）；plan-pages 先 `dry_run` 展示"规划结果面板（页-模板-槽位映射）"再一键 apply。

**验收**：无 SwarmUI 时 QC 面板仍可用（空槽渲染正常）；dry_run→apply 两步体验成立。

#### E-7｜单页原位重建

`POST /projects/{id}/pages/{page_id}/rebuild {template, panel_ids?}` — 保留 page id 与后加的手工元素（按 zIndex>模板元素的保留策略），只重排 slots/bubbles。

**验收**：重建后 page id 不变、手工加的 page-image/SFX 元素存活、旧 bubbles 清除重建。

#### E-8｜storyboard 两步化（T8 适配，可降 P2）

`/api/agent/storyboard` 加 `mode:"outline"|"expand"`——先出场景大纲（每场景一句话+人物），人工/Agent 确认后 expand 成 panels。默认保持单步兼容。

**验收**：outline 输出可作 expand 输入；默认单步行为不变；129 测试不回归。

---

## F. 回归清单（10 项核心能力）

| # | 能力 | 判定 | 保护性验收标准 |
|---|---|---|---|
| 1 | 故事板生成（LLM/detail_level/手动编辑） | **需改**（P0-2 bible 注入会改 system prompt） | detail_level 1-5 场景数行为不变（有测试）；手动编辑 API 契约不变；bible 注入可关闭 |
| 2 | SwarmUI 集成（per-request 覆盖/variants/固定种子/img2img/mask） | **保持**；未提交的 MOSS SFT 纠偏需提交+补测试 | config_overrides 测试全绿；E-3 dry-run 为纯只读路径不改生成行为 |
| 3 | 透明 overlay + fallback matting | **保持** | alpha_fallback 不动；e2e 的 remove_background 断言不回归 |
| 4 | 27 模板 + rows + user/custom | **需改**（C-3/C-5/C-6 是"增"不是"改"） | test_builtins 的 20 镜像集 id 不变；`list_template_ids()` 只增不减；kind:user/custom/rows 契约不变 |
| 5 | 自动气泡（说话人/双人反向尾巴/近景细长） | **保持** | assembly.py 核心逻辑（split_speaker/_make_bubble）不动；C 专项只换模板来源不改槽位填充；现有 assembly 测试全绿 |
| 6 | CJK 竖排紧凑平衡栏 + 竖排标点 | **保持** | vtext.py 禁改；test_vtext 全绿 |
| 7 | SFX 描边/旁白框/梯形边框 | **保持** | renderer 的 stroke/corners 路径不动 |
| 8 | PDF+ZIP 导出/页码/8× 渲染 | **需改**（P1-8 流式化） | 输出产物视觉等价（3 页像素抽查）；page_numbers 首页不编号逻辑不变；A85 禁用配置不动 |
| 9 | 129 测试 + 安全加固 | **保护线** | 每施工批次结束必须全绿；新端点沿用 id 正则/masking/traversal 防护模式并各补至少 1 条安全测试；P2-7 收编 layouts/character_templates 时补齐 |
| 10 | MCP 28 工具 / REST / CLI / Skill 一致 | **需改**（新增端点五处同步） | 每新增 REST 能力同步 mcp_tools.py + mcp_server.py + agent_cli.py + SKILL.md + AGENTS.md；test_mcp_tools 全绿；工具计数断言更新 |

**两条路径统一（P0-1）的特别保护**：统一后 `/api/assets/swarmui/generate` 的旧响应字段（`image`/`asset_id`/`path`/`success`）必须保持——前端 store 依赖它们，前端切换前旧端点不能变签名。

---

## G. 明确不要做什么

1. **不重写 SwarmUI 集成**。swarmui_client.py 只允许纠偏类小改（如已做的模型名步数纠偏模式）；超时/会话/接口契约不动。
2. **不把 Agent-first 改回手工工作流**。所有 MOSS 范式落成"API + 数据文件"，前端只是消费者之一；每个新能力必须先有 REST/MCP 路径，UI 后挂。
3. **不引入 MOSS-Image 作为硬依赖**。模型栈保持 SwarmUI + 任意模型；模型名纠偏保持"未显式给足参数才干预"的提示性语义（现有实现已符合），不得强制覆盖用户显式参数。
4. **不删除 27 个现有模板**。前端对齐（C-3）与遗留收编（C-5）都是纯增量；`/api/layouts` 的下线走 deprecate 流程且先转录有价值的形状。
5. **不引入 layout_json 新格式**替代现有 elements+corners 模型——两者已等价，转换层足够，双格式只会制造第二套孤儿系统（layouts.py 的教训）。
6. **不在图像 prompt 里直接注入 bible 散文**（会污染 danbooru tag 流）；bible 只进 LLM 环节（storyboard/enhance）。prose 模型可选注入，默认关。
7. **不把参考图提取硬绑特定视觉模型**——保持"多模态 LLM（用户已配端点）+ 本地 tagger（可选依赖）"双路径，且依赖不可用时必须结构化报错而非静默降级。
8. **不为统一双轨而让 UI 长时间阻塞**——UI 单图走同步 `/generate`（现状可接受），批量永远走 job；不要给前端加"整书一键到底"按钮，保持步骤粒度。
9. **不动 vtext.py / assembly.py 气泡核心 / alpha_fallback**——它们是经过实战返工的稳定层（魏征项目教训在案），新能力在它们外围做。

---

## 附：给施工 Agent 的执行顺序

P0-4 → P0-1 → {P0-2, P0-3, C-1..C-6, D-3, E-1..E-7 可并行} → {D-1/D-2 需先确认多模态端点可用性}。

每个批次完成后跑 `pytest backend/tests -q` 必须 129+新增全绿，并按批次惯例送对抗性复审。

---

*审核方法备注：本报告基于静态代码审读 + 动态实跑（临时服务器端口 5181，验证后已停止并删除探针项目）。所有行号对应当日工作区状态，施工前若有大量提交合入需重新定位。*
