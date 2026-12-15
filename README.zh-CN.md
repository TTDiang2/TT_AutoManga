<div align="center">

<img src="frontend/public/icons.svg" alt="TT_AutoManga" width="96" />

# TT_AutoManga

**从一个想法，到一部漫画——全自动。**

故事进来，排好版、画好图、配好对白的漫画页出去。你可以用网页操作，
也可以把整条流水线交给 AI 智能体——同一份数据，同一套 API。

**[English](README.md) · [简体中文](README.zh-CN.md)**

</div>

<p align="center">
  <a href="https://github.com/TTDiang2/TT_AutoManga/releases/download/v0.2.0/TT_AutoManga-main-v2-no-url.mp4">
    <img src="docs/assets/TT_AutoManga-preview.webp" width="800"
         alt="看 Agent 如何用 TT_AutoManga 自动分镜、出图、排版，再移开挡住龙王眼睛的对白气泡。">
  </a><br>
  <strong><a href="https://github.com/TTDiang2/TT_AutoManga/releases/download/v0.2.0/TT_AutoManga-main-v2-no-url.mp4">下载有声版产品宣传片</a></strong> · 50 秒 · 1080p MP4
</p>

---

## 它做什么

```
想法 ──► 分镜 ──► 出图 ──► 排版 ──► 排字 ──► PDF / ZIP
        20 格      SwarmUI    36 模板    竖排紧排    自动页码
        带景别     任意模型   动态斜框   SFX/旁白    最高 4800×7200
```

管线是 **Agent 优先**的：上面每一步都是类型化工具（36 个 MCP 工具、
42 个 REST 端点、CLI、Agent Skill），LLM 智能体接到"给我画一部关于 X
的漫画"就能跑完全程；人也可以在 UI 里打开同一项目手工打磨。两边读写
同一份 project.json。

<details>
<summary><strong>演示漫画背后的真实生产</strong>（点击展开）</summary>

演示漫画《魏征斩龙王》由 AI 智能体驱动本管线端到端完成：每格一段中文
散文提示词、qwen-image 出图、刚性角色提示块保证一致性、自动对白气泡
（说话人识别）、原生竖排排字、以及画面透视需要的梯形分镜框。

| | |
|---|---|
| ![page 1](docs/screenshots/pages/page-00.jpg) | ![page 2](docs/screenshots/pages/page-01.jpg) |
| ![page 5](docs/screenshots/pages/page-04.jpg) | ![page 7](docs/screenshots/pages/page-06.jpg) |

</details>

## ✨ 功能

**分镜与故事**
- LLM 把小说文本拆成分镜（细粒度可调），或手写每格
- 每格：场景、角色、台词（"名字：台词"自动识别说话人）、景别（远/中/特/大特/全页）、场景地点
- 项目画风、角色提示块、场景库、故事圣经——注入每次生成，跨章节保持连贯

**图像生成**
- 对接 SwarmUI；支持 danbooru 标签系（SDXL/Illustrious/NoobAI）与自然语言系（qwen-image），按请求覆盖模型 / LoRA / 提示词格式
- 批量任务逐格报错；变体 1-4 挑选采用；固定种子可复现
- 图生图链（init_image + 创作度）与蒙版局部重绘
- 透明背景覆盖层（自动抠图兜底）；每张 PNG 内嵌完整生成配方
- 本地 Real-ESRGAN（ONNX）放大到印刷级

**排版与排字**
- 36 套内置模板（漫画/网格/主格/照片/条漫长图/动态），自定义行布局，可存用户模板
- 自动对白气泡：说话人识别、双人分向气泡尾、特写格窄气泡
- 原生中文竖排排版：紧排均衡分列（**每列 ≥5 字，管线强制**）、竖排标点（︐ ︕ ︒ …）
- 排字风格预算由管线强制：默认全部椭圆气泡；尖角/耳语/旁白是显式的重音
- SFX 描边字（时代合适的拟声词预设）、旁白框、画面有透视时铺满画面的梯形框
- 排字器"拖一条线"切分分镜框、贴边对齐/自动均匀间距、撤销重做

**导出与质量**
- 一次调用同时出 PDF + ZIP，自动页码（封面免页码），渲染倍率最高 8×（4800×7200）
- 强制视觉 QC 环节：任意页面任意倍率渲染成 PNG，交给智能体（或你）过目
- 263 个后端测试；路径穿越 / id 注入 / 密钥掩码等安全加固经过专项审计

## 🏗 架构

```mermaid
flowchart LR
    subgraph clients ["同一个 API 的两种用法"]
        UI["Web UI\nReact 19 + Vite"]
        AG["AI 智能体\nMCP · HTTP · CLI · Skill"]
    end
    subgraph backend ["FastAPI 后端 :5180"]
        API["42 个 agent 端点\n+ 分镜/提示词/素材\n+ 导出/放大"]
        R["PIL 页面渲染器\n原生竖排排版"]
    end
    UI --> API
    AG --> API
    API --> R
    API --> LLM["LLM（OpenAI 兼容）\n分镜 + 提示词增强"]
    API --> S["SwarmUI\n本地图像生成"]
    R --> OUT["data/projects · data/assets\ndata/exports (PDF/ZIP)"]
```

## 🚀 快速开始

需要 **Python 3.10+** 与 **Node.js 22+**。

```bash
git clone https://github.com/TTDiang2/TT_AutoManga.git
cd TT_AutoManga
./run.sh          # Windows: run.bat
```

首次运行会自动建 `.venv`、装后端依赖、构建前端，然后打开
<http://localhost:5180>。之后每次启动只起服务。

不想污染本机环境，用 Docker：

```bash
docker compose up --build      # 同样监听 http://localhost:5180
```

**首次打开就能看到成品**：空数据目录的第一次启动会导入内置示例漫画
《魏征斩龙王》（9 页，含气泡与竖排嵌字），可以直接在合成器里拆开看、
改、导出 PDF/ZIP——不需要 GPU，也不需要 SwarmUI。

**出图需要 SwarmUI**（可选，但只有它能生成图片）：默认地址
`127.0.0.1:7801`，在「设置」里改；`start-swarmui.bat` 会自动找
`SWARMUI_DIR`（`setx SWARMUI_DIR "D:\path\to\SwarmUI"` 设一次即可）。
**LLM 端点**（分镜生成、提示词增强）同样在「设置」里配，不配也能手写分镜。

可选依赖：

```bash
pip install -r backend/requirements-mcp.txt         # MCP 服务
pip install -r backend/requirements-inference.txt   # 本地 Real-ESRGAN 放大
```

## 🤖 智能体接入（MCP / Skill / CLI）

- **MCP 服务**：`python -m backend.mcp_server`（stdio），36 个类型化工具，
  `render_page_preview` 直接返回图像内容，多模态智能体能"看见"并自查页面。
  注册示例（Claude Desktop / Codex / Cursor / ZCode 通用）：

  ```json
  {
    "mcpServers": {
      "automanga": {
        "command": "python",
        "args": ["-m", "backend.mcp_server"],
        "cwd": "D:/path/to/TT_AutoManga",
        "env": {
          "AUTOMANGA_URL": "http://127.0.0.1:5180",
          "PYTHONPATH": "D:/path/to/TT_AutoManga"
        }
      }
    }
  }
  ```

- **Agent Skill**：`skills/manga-maker/SKILL.md`（agentskills.io 格式），
  内含完整制作 SOP 与工艺手册；内容中立，管线不做过滤
- **HTTP / CLI**：`AGENTS.md` 是操作手册；`GET /openapi.json` 是机器 schema；
  或用 `python -m backend.agent_cli --help`

## 🛠 技术栈

| 层 | 技术 |
|---|---|
| 前端 | React 19, TypeScript, Vite, Zustand, @dnd-kit |
| 后端 | FastAPI, pydantic v2, httpx, openai |
| 渲染 | Pillow（服务端页面渲染器，原生竖排排版） |
| 导出 | ReportLab (PDF), Pillow / ZIP |
| 放大 | ONNX Runtime (Real-ESRGAN) |
| AI | 任意 OpenAI 兼容 LLM + SwarmUI |

## 🤝 参与贡献

欢迎 Issue 与 PR。后端测试：`python -m pytest backend/tests/`（263 通过）。
提交前请勿提交 `data/` 下的任何内容——那是用户的私有数据。

## 📄 许可

MIT —— 见 [LICENSE](LICENSE)。

## ⚠️ 说明

TT_AutoManga 按你的创作指令执行。故事题材、尺度与画风由操作者及其配置的
模型决定；管线本身不做过滤，也不做内容评判。

---

<div align="center">

**[English](README.md) · [简体中文](README.zh-CN.md)**

Made with ❤️ by [TTDiang2](https://github.com/TTDiang2)

</div>
