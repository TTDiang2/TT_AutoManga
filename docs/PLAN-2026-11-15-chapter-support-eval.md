# 章节支持方案评估（M2-T5 — 只评估不施工）

> 2026-11-15 · 依据 docs/PLAN-2026-11-15-character-consistency-production.md M2-T5
> 结论先行：**建议做，但按"轻数据模型 + 派生视图"路线**，工作量约 2 个批次；
> 主要风险不在数据模型而在 UI 与导出的组合爆炸。

## 1. 需求

- 一本书多章：`ch1`, `ch2`…（跨章连载已在 bible/一致性协议里支持内容侧）
- 按章浏览分镜列表；plan-pages 分页时知道"章边界不清空已有页"
- 按章导出（PDF/ZIP 只含该章的页）

## 2. 数据模型（建议最小方案）

**panel 增加可选 `chapter: str` 字段**（章名/id，默认缺省 = "未分章"）。
不动 page/composerPages 结构：

- pages 保持全局顺序（书就是书的页序）；章只是 panel 的属性
- 页的"属于哪章"派生 = 页内 image 元素引用的 panel 的 chapter（众数或
  第一格）——派生视图避免双写

为什么不用 `chapters: [{id, name, panel_ids}]` 结构：两份真相（列表 vs
panel.chapter）必然漂移（/api/layouts 的孤儿系统教训——G-5 红线）；panel
单字段 + 派生是一份真相。

## 3. 兼容性

- 旧项目无 chapter 字段 → 全部视为"未分章"，零迁移
- plan-pages：无行为变化（分页仍按全局顺序）；可选 `respect_chapter: false`
  默认关——章边界不强制断页，避免"每章 3.7 页"的尴尬空槽
- 导出：`POST /api/agent/export` 增加 `chapter: str?` 过滤参数——按派生章
  过滤页面
- MCP/CLI：`set_panels`/`patch_panel` 天然支持新字段，无需新工具；
  export 加可选参数需同步 AGENTS.md/SKILL.md/CLI

## 4. UI 改动面（工作量大头）

- StoryboardTab：章分组列表（简单 filter 标签即可起步）
- ComposerTab 页列表：按章筛选（可选）
- ShowcaseTab：按章归档展示（可选，二期）
- CharacterTab：不受影响

## 5. Agent API 影响

- panels PUT/PATCH 支持 chapter（字符串校验：非空、≤64 字符、无路径字符）
- plan-pages / export 各加一个可选参数
- AGENTS.md 黄金路径加一行示例

## 6. 风险

| 风险 | 缓解 |
|---|---|
| 页与章的派生不一致（页跨章混排） | 派生规则明确（首格章），UI 显示"混合章"徽标 |
| 按章导出与页码页脚的语义冲突（章内重新编号 vs 全书编号） | 提供 `renumber: bool` 开关，默认全书编号不变 |
| 组合爆炸（章 × 导出格式 × 倍率） | 参数全部可组合但文档只承诺三种常用组合 |
| plan-pages 跨章分页体验差 | 默认不按章断页（见 §3） |

## 7. 工作量估计与顺序

1. 批 A（后端）：panel.chapter 校验 + export chapter 过滤 + 测试（约半天）
2. 批 B（前端）：Storyboard 章筛选 + 导出对话框章选择（约半天）
3. 批 C（可选）：plan-pages respect_chapter + Showcase 章归档

决策点：是否需要"章封面页"（复用 build_cover，加 chapter 参数即可，低风险）。
