# TT_AutoManga 施工计划：角色一致性闭环（D-1/D-2）+ 成品化打磨

> **编制时间**：2026-11-15 21:21（本地时间）
> **编制角色**：审核/计划 Agent（本计划基于实勘，不臆测）
> **交付对象**：施工 Agent
> **基线**：上一轮审核施工已验证落地——16 commits（ad7e2cb → aad4dc6）、228 后端测试全绿、工作区干净、前端构建干净（2026-11-15 21:0x 实测复核）
> **上一轮计划**：`docs/AUDIT-2026-11-15-moss-paradigm-gaps.md`（全部任务已落地，唯一挂账 = D-1/D-2，即本计划 M1）
> **用户决策输入**：① 支持 vision（多模态 LLM 路径）；② 本地 WD14 有现成资源——kohya_ss 安装于 `D:\AI\kohya_ss-26.0.0\kohya_ss-26.0.0`；③ 目标 = 成品而非 demo

---

## A. 总体结论与关键勘察结论

### A-1｜kohya_ss 实勘结论（纠正一个预期）

用户预期"配置端点就行"。实勘结论：**kohya 的 tagger 端点不能直接当同步打标 API 用**，但**它下载好的模型文件可以直接复用**——后者才是"现成的"的正确打开方式。

| 勘察项 | 事实 | 证据 |
|---|---|---|
| kohya tagger API 形态 | `POST /api/tagger/wd14` 是**批处理任务启动器**：build 命令行 → ProcessManager spawn sd-scripts 脚本 → WS 日志流 → 落盘 .txt 标注文件。无"单图进→tags 出"同步端点 | `D:\AI\kohya_ss-26.0.0\kohya_ss-26.0.0\backend\api\tagger.py:28-45` |
| kohya 服务器形态 | FastAPI :8000 + Vite 前端，需自带 venv 常驻 | `backend/server.py:4-9` |
| 推理实现 | onnxruntime InferenceSession，输入 448×448，RGBA 白底合成，hf_hub_download 取 model.onnx + selected_tags.csv | `sd-scripts/finetune/tag_images_by_wd14_tagger.py:24,46,138,147,171-218` |
| **本地已有完整模型** | `wd14_tagger_model/SmilingWolf_wd-convnext-tagger-v3/model.onnx`（395MB）+ selected_tags.csv ✅；`SmilingWolf_wd-v1-4-convnextv2-tagger-v2/model.onnx`（388MB）+ csv ✅；`SmilingWolf_wd-vit-tagger-v3/` 仅有 .cache（**不完整**） | 目录实勘（2026-11-15） |
| 默认参数 | general/character threshold 默认 0.35；默认 repo `SmilingWolf/wd-v1-4-moat-tagger-v2` | `backend/core/tagger_builder.py:78-81` |

**方案裁定**：适配 kohya 的批处理 API = 管进程 + 轮询 WS + 读临时 txt + 依赖 kohya venv 常驻，成本远高于自建 onnx 推理（约 100 行，且 TT_AutoManga 已有完全同款的 `backend/inference.py` Real-ESRGAN 模式）。因此：

> **M1-T1 采用内置 wd14-onnx 引擎（照 inference.py 模式），模型解析顺序：TT_AutoManga 自有目录 → 用户配置的外部模型目录（复用 kohya 已下载文件，只读引用、不移动）→ pinned 下载。kohya 本身不成为任何运行时依赖。**

### A-2｜vision LLM 路径现状（不能假设，探测说话）

- 当前配置：`api.deepseek.com/v1` + `deepseek-v4-flash`，**`data/settings.json` 中 api_key 为空** → 本次无法实测 vision 能力。
- 上轮审计已确认 `backend/core/openai_client.py` 无 image content parts 支持（:40 `chat_completion(messages, temperature, system_prompt)` 仅文本）。
- **裁定**：vision 是 M1 的增强路径而非前提。WD14 是保底路径（零外部依赖、零成本），即使 vision 探测不可用，M1 全部目标仍达成。probe 能力（M1-T3）负责把"能不能"变成 UI 上可见的状态灯，而不是文档里的一句话。

### A-3｜"成品 vs demo"的差距定义（本计划 M2 的依据）

成品感的缺口不在功能数量，在四个环节：
1. **一致性闭环断裂**：外貌是手写的、没有提取、没有验证——配了角色块也没人检查生成图是否真的像（M1-T5 漂移 QC 补上这一环）。
2. **首次运行无人引导**：SwarmUI/LLM/tagger 三项外部依赖的状态散在 Settings 各处，新用户卡在"不知道下一步"（M2-T1）。
3. **没有给人类的文档**：AGENTS.md/SKILL.md 是给 Agent 的；人类用户没有任何手册（M2-T2）。
4. **安装体验靠口口相传**：依赖、字体、可选组件无体检工具（M2-T4）。

---

## B. 里程碑 M1：角色一致性闭环（D-1/D-2 完成 + 漂移 QC）

> M1 六个任务的依赖链：T1（引擎）→ T2（端点）→ T3（vision 可并行）→ T4（UI）→ T5（QC）。T6 贯穿。

### M1-T1｜WD14 本地 tagger 引擎

**新建 `backend/tagger.py`，完全照 `backend/inference.py` 模式**（pinned manifest + 懒下载 + 可选依赖 + 503 带安装提示）。

- 模型 manifest（id / 文件 / pinned URL+commit+sha256）：
  - `wd-convnext-v3`（默认）：`SmilingWolf/wd-convnext-tagger-v3` — model.onnx + selected_tags.csv
  - `wd-convnextv2-v2`：`SmilingWolf/wd-v1-4-convnextv2-tagger-v2` — model.onnx + selected_tags.csv
  - 施工时从 HuggingFace 取 pinned revision URL 并计算本地已有文件的 sha256 写入 manifest（本地文件就是校验基准）
- 模型解析顺序：
  1. `data/models/wd14/<model_id>/`（TT_AutoManga 自有，懒下载）
  2. `settings.tagger.model_dirs` 配置的外部目录（**默认预填 kohya 路径** `D:\AI\kohya_ss-26.0.0\kohya_ss-26.0.0\wd14_tagger_model`，扫描 `SmilingWolf_*` 子目录按 id 匹配；**只读引用**）
  3. 都没有 → pinned 下载（httpx 直连，**不引入 huggingface_hub**）
- 预处理复刻 sd-scripts：RGBA→白底合成、448×448 resize、归一化；onnxruntime 推理（CPU；providers 与 inference.py 同策略）
- 输出结构：`{general: [{tag, score}], character: [{tag, score}], rating: {...}}`；thresholds 默认 0.35 可传；**rating 类 tag 默认剔除出 prompt block**（开关保留）
- 依赖：onnxruntime 复用现有 `backend/requirements-inference.txt`，**零新增依赖**
- 端点：
  - `GET /api/agent/tagger/models` → 各 id 状态（`ready(来源: 内置|外部目录)` / `downloadable`）+ 依赖可用性（503 语义照 upscale）
  - `POST /api/agent/tagger/tag {image}` → 原始 tags（供 QC 与手动使用；image 接受 asset URL / data URL）
- **验收**：单图 CPU 推理 <10s（convnext 395MB 放宽）；kohya 目录文件直接可用且用户文件零改动；无 onnxruntime 时 503+`pip install -r backend/requirements-inference.txt` 提示；228 测试全绿 + 新增 mock-session 单测与真模型冒烟测试（无模型环境自动 skip）。

### M1-T2｜外貌提取端点（双 provider，草稿确认制）

`POST /api/characters/{character_id}/extract-appearance {image, provider: "wd14"|"llm"|"auto", general_threshold?}`

- **wd14 路径**：tags → 组装 danbooru 串（rating 剔除、score 排序、截断 top ~30）→ appearance 草稿
- **llm 路径**：vision chat（M1-T3）→ 固定 schema 英文外貌散文（发型/瞳色/服饰/体态/年龄感；禁剧情词、禁情绪词）→ appearance 草稿（prose 模型配 prose 场景，与 prompt_format 对称）
- **auto**：走 `settings.tagger.default_provider`（默认 `wd14`——不依赖任何外部服务）
- **草稿确认制（可检查性）**：默认**只返回草稿不落库**（`apply:true` 才写入 `character.appearance`），响应含 `provider_used / raw tags / appearance_draft`，用户可改后保存
- 五处同步：REST + MCP 2 个新工具（`tagger_models`、`extract_appearance`，32→34）+ CLI + AGENTS.md + SKILL.md
- **验收**：mock onnx / mock LLM 双路径单测；llm 路径在 key 缺失时结构化报错（指引换 wd14）；默认不落库断言；MCP 工具计数测试更新。

### M1-T3｜openai_client vision 支持 + 能力探测

- `chat_completion` 接受 content parts（`[{type:"text"},{type:"image_url", image_url:{url: dataURL}}]`），保持纯文本调用完全兼容
- `POST /api/settings/test-llm` 扩展 `mode:"vision"`：发 64×64 测试图，返回 `{vision_available: bool, error?}`——**探测失败是正常结果不是 bug**
- SettingsTab 第三盏状态灯：LLM / SwarmUI / **Vision**
- **验收**：文本-only 端点探测返回明确的 `vision_available:false`；key 未配置返回"请先配置 api_key"；现有 LLM 调用（storyboard/enhance/bible 注入）零回归。

### M1-T4｜CharacterTab 提取闭环 UI

角色卡增强：上传参考图（已有）→ **"提取外貌"按钮** → provider/阈值选择 → 草稿 tags 预览（可勾选删改）→ 保存 → **"试生成"**（走 P0-1 统一后的注入链）→ 肉眼比对参考图。
- **验收**：无 SwarmUI 时提取+编辑+保存全可用（试生成按钮优雅报错）；i18n 全覆盖；appearance 保存后立即在注入链生效（`GET /api/agent/projects/{id}/characters` 断言）。

### M1-T5｜一致性漂移 QC（成品关键差异点）

- 提取时为每个角色缓存 `reference_tags`（wd14 tags 子集，存 character 记录）
- `POST /api/agent/projects/{id}/qc/consistency`：遍历"有图且含角色"的 panel → tag 图 → 与 reference_tags 算 Jaccard + 列出缺失关键 tag（发色/瞳色等优先）→ 报告 `{panel_id, character, score, missing[]}`
- UI：Storyboard 侧"一致性检查"入口 + 每格分数徽标；batch 生成后自动跑设为项目级开关（默认关）
- **验收**：mock tagger 单测；真模型冒烟下同一角色两张不同发色图分数可区分；报告可导出 JSON；QC 是纯读分析，绝不改图。
- 注：MCP 同步 `qc_consistency` 工具（34→35），让 Agent 也能把 QC 纳入自己的生成循环。

### M1-T6｜文档同步（贯穿）

AGENTS.md 新增 tagger/extract/QC 端点段；SKILL.md 角色一致性协议章节更新（参考图→提取→试生成→QC 循环）；文档一致性测试（P0-4 引入的那条）覆盖新引用。

---

## C. 里程碑 M2：成品化打磨

### M2-T1｜首次运行引导

首启状态面板：SwarmUI / LLM / Vision / Tagger 四项状态 + 每项直达动作（去配置 / 下载模型 / 指向本地目录）；数据目录自检（fonts、models）。
**验收**：全新 clone + 空数据目录按引导走通；tagger 引导明确包含"复用本地 kohya 模型目录"选项。

### M2-T2｜用户手册 + 应用内 Help

`docs/USER_GUIDE.md`（人类视角：安装→连接 SwarmUI→第一本漫画→导出）；UI 顶部 Help 抽屉（5 屏关键流程）。
**验收**：手册每个步骤与实现对照（纳入文档一致性测试）；与 AGENTS.md 明确分工（人类 vs Agent）。

### M2-T3｜遗留 P2 清理

- job 历史持久化（JSONL 追加；重启后只读历史可见，不承诺恢复执行）
- i18n 补全（StoryboardTab / ComposerTab / CharacterTab 残留硬编码）
- `GET /api/settings/?brief=1`（瘦身返回）
- 外部 tagger 通用 HTTP 适配器：**降级为预留 provider 接口**（`settings.tagger.providers` 扩展点），不承诺适配任意第三方——避免又一个孤儿抽象
**验收**：各自单测；228+ 全绿。

### M2-T4｜安装/升级体检工具

`backend/doctor.py`（或 CLI 子命令 `doctor`）：python 版本、依赖完整性、fonts、可选依赖（onnxruntime）、SwarmUI/LLM/tagger 可达性 → JSON 体检报告 + 精确修复命令。
**验收**：本机运行全绿；故意缺依赖时输出可复制的 pip 命令；M2-T1 引导面板复用它的数据。

### M2-T5｜章节支持评估（评估项，出方案不施工）

panel 分章（`chapter` 字段）+ 按章导出 + plan-pages 按章分页：产出**一页方案文档**（数据模型变更、向后兼容迁移、UI 改动面、Agent API 影响），决策后另立里程碑。
**验收**：方案文档落在 docs/，含兼容性风险评估；本里程碑不写实现代码。

---

## D. 回归保护清单

| # | 保护对象 | 标准 |
|---|---|---|
| 1 | 228 后端测试 | 每批次结束全绿；新增能力配套测试（mock 优先，真模型冒烟自动 skip） |
| 2 | 注入链顺序 | style→location→shot→composition→character 顺序与语义不变；tagger/提取只改变 character block 的**来源**（手写→可提取），不改链路 |
| 3 | 双轨统一（上轮 P0-1） | UI 生图响应契约测试不动；CharacterTab 试生成走同一条 `_do_generate` |
| 4 | 草稿确认制 | 提取默认不落库——保证手写 appearance 永不被静默覆盖 |
| 5 | QC 纯读 | qc/consistency 与 /tagger/tag 绝不修改 project JSON 与资产 |
| 6 | 模型无关性 | tagger 是旁路分析引擎；生图链路（SwarmUI + 任意模型）零感知 |
| 7 | 五处同步 | REST/MCP/CLI/AGENTS.md/SKILL.md 每次新增端点同步；MCP 工具计数测试更新（32→34→35） |
| 8 | 上轮 G 节红线 | 全部继续有效（不重写 SwarmUI 集成、不删 27+7 模板、不动 vtext/assembly 核心/alpha_fallback 等） |

---

## E. 明确不要做什么（本轮新增）

1. **不把 kohya 变成运行时依赖**：不 spawn kohya 进程、不要求其服务器常驻、不 import 其代码（AGPL 风险 + 脆弱耦合）；只做其模型目录的只读文件复用。
2. **不引入 huggingface_hub 依赖**：pinned URL 直连下载，照 inference.py 既有模式。
3. **不用 WD14 输出静默覆盖用户手写 appearance**：草稿 + 显式确认。
4. **vision 探测失败不静默伪装成功**：状态如实呈现，wd14 保底路径独立完整。
5. **rating/explicit tags 默认不进 prompt block**（显式开关才启用）。
6. **本轮不做任何训练/LoRA 功能移植**（kohya 的主业与本产品无关）。
7. **不做通用"任意第三方 tagger 适配器"**：只留 provider 扩展点，不为不存在的东西写抽象。

---

## 附：执行顺序与质量门

```
M1-T1 引擎 ──→ M1-T2 提取端点 ──→ M1-T4 UI ──→ M1-T5 QC ──→ M1-T6 文档
             └─ M1-T3 vision（可与 T2 并行）
M2：T1 → T2 → T3/T4 并行 → T5 评估（独立收尾）
```

- 每批次：`pytest backend/tests -q` 全绿 + `tsc -b && vite build` 干净 + 降级冒烟（无 SwarmUI/LLM 下 tagger 全流程可用）
- 批次惯例：对抗性复审，返工清零后进下一批
- 建议 3 批：① M1-T1+T2+T3（引擎与端点）② M1-T4+T5+T6（UI 与 QC）③ M2 全部
- **D-1 的外部确认项在本计划内闭环**：M1-T3 的 probe 把"deepseek-v4-flash 是否支持 vision"从待确认变成 UI 可见事实；无论结果如何，M1 目标都由 wd14 路径保底达成。

*编制方法备注：kohya_ss 实勘于 2026-11-15（文件清单、tagger.py/tagger_builder.py/sd-scripts 脚本逐行核读）；TT_AutoManga 基线复核于同日 21:0x（git log/status + 228 测试实跑）。*
