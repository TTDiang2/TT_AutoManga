# TT_AutoManga 用户手册

> 面向人类用户。Agent/自动化请读 `AGENTS.md`；漫画工艺规则请读
> `skills/manga-maker/SKILL.md`（那是给 Agent 的施工手册，但对人同样适用）。

## 1. 安装与启动

1. 需要 Python 3.10+（fastapi + uvicorn）。
2. 双击 `run.bat`（或 `python -m backend.main 5180`）→ 打开 `http://127.0.0.1:5180`。
   - `run.bat` 会自动检测已运行的实例并直接打开界面。
   - 出图需要 SwarmUI：双击 `start-swarmui.bat`（端口 7801）。**分镜、排版、导出
     无需 SwarmUI**——只有生图需要。
3. 顶部如出现"安装引导"卡片，按条目处理即可。随时可在终端跑体检：
   `python -m backend.doctor`（或界面内引导）。
   - 可选依赖：`pip install -r backend/requirements-inference.txt`
     （本地放大 + WD14 打标，不装不影响主流程）。

## 2. 连接服务（Settings 页）

- **LLM**：填 OpenAI 兼容端点 + api_key + 模型名 → 点"测试连接"。
  "探测视觉"按钮检查该端点能否看图（只有"视觉 LLM 提取外貌"需要；本地
  WD14 打标器不依赖它）。
- **SwarmUI**：确认地址 → 点"测试连接"。SwarmUI 里选好出图模型/步数/CFG
  （MOSS-Image SFT 系列模型会自动纠偏步数）。
- **WD14 打标器（可选）**：`data/settings.json` 的 `tagger.model_dirs` 默认
  指向 kohya_ss 的 `wd14_tagger_model` 目录——已有模型就直接复用，不会动
  你的文件；没有则在首次使用时自动下载（约 395 MB）。

## 3. 第一本漫画（五步）

1. **分镜**（Storyboard 页）：粘贴小说文本 → 生成分镜；或手动添加/编辑
   每格（场景描述、角色、台词、shot、composition）。角色卡在 Characters 页
   维护——外貌描述会原样注入每张相关 prompt。
2. **出图**（Assets 页）：逐格生成或"Generate All"。
   透明 PNG（浮空角色/SFX）勾选 remove background。
3. **排版**（Composer 页）：模板浏览器选模板（支持收藏/最近/按格数筛选），
   气泡自动排布；"Auto Pages"先预览规划再一键应用；一致性检查入口在
   Storyboard 页。
4. **预览**：每页渲染与导出像素级一致，所见即所得。
5. **导出**（Composer 页右上）：PDF/ZIP，可加页码、选倍率（打印建议 4×）。

## 4. 角色一致性闭环

1. Characters 页给角色**上传一张参考图**。
2. 编辑角色 → "提取外貌"（选 WD14/视觉 LLM）→ **草稿填充到外貌框**，
   人工审核删改（剧情词/情绪词删掉，只留物理特征）→ 保存。
3. "试生成"出角色定妆照，肉眼比对参考图。
4. Storyboard 页"一致性检查"：逐格比对生成图与角色的参考标签，
   缺发色/瞳色的格子优先标出——重新生成不合格的格子。
5. 提取只是辅助：**你审核后的外貌描述才是正典**，任何提取都不会静默覆盖。

## 5. 常见问题

- **界面打不开**：`run.bat` 提示端口被占 → 换端口 `run.bat 5181`。
- **生图一直失败**：先跑 `python -m backend.doctor`；九成是 SwarmUI 没起
  或地址不对。
- **文字乱码/豆腐块**：字体缺失——把中文字体 .ttf 放进 `data/fonts/`。
- **WD14 显示 downloadable**：要么在 Settings 指向已有模型目录，要么点一次
  提取让它下载。
- **JSON 被我改坏了**：`data/projects/<id>/project.json` 是纯 JSON，修好
  即可；最坏情况删掉重建项目。

## 6. 数据在哪

- 项目：`data/projects/<id>/project.json`（纯 JSON，可手工微调）
- 图片资产：`data/assets/`
- 导出：`data/exports/`
- 设置：`data/settings.json`
- WD14 模型：`data/models/wd14/`（自有）或外部目录只读引用
