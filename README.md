<div align="center">

<img src="frontend/public/icons.svg" alt="TT_AutoManga" width="96" />

# TT_AutoManga

**From one idea to a finished comic — automatically.**

A story goes in; storyboarded, AI-illustrated, lettered and exported manga
pages come out. Drive it from the web UI or hand the whole pipeline to an AI
agent — same data, same API.

**[English](README.md) · [简体中文](README.zh-CN.md)**

</div>

<p align="center">
  <a href="https://github.com/TTDiang2/TT_AutoManga/releases/download/v0.2.0/TT_AutoManga-main-v2-no-url.mp4">
    <img src="docs/assets/TT_AutoManga-preview.webp" width="800"
         alt="Watch an agent use TT_AutoManga to plan panels, generate artwork, lay out pages and fix a misplaced speech bubble.">
  </a><br>
  <strong><a href="https://github.com/TTDiang2/TT_AutoManga/releases/download/v0.2.0/TT_AutoManga-main-v2-no-url.mp4">Download the demo with sound</a></strong> · 50 seconds · 1080p MP4 · Chinese captions
</p>

---

## What it does

```
idea ──► storyboard ──► image generation ──► page assembly ──► lettering ──► PDF / ZIP
         20 panels       SwarmUI, any model    36 templates       vertical text   page numbers
         with shots      seeds & variants      dynamic frames     SFX & captions  up to 4800×7200
```

The pipeline is **agent-first**: every step above is exposed as a typed tool
(36 MCP tools, 42 REST endpoints, a CLI and an agent skill), so an LLM agent
can take *"make me a comic about X"* and run the whole thing — while a human
can open the same project in the UI and polish anything by hand. Both read
and write the same project JSON.

<details>
<summary><strong>The real production run behind the demo</strong> (click to expand)</summary>

The demo comic 《魏征斩龙王》 (Wei Zheng Slays the Dragon King, a classic
Tang-dynasty tale) was produced end-to-end by an AI agent driving this
pipeline: one Chinese prose prompt per panel, `qwen-image` for artwork,
rigid per-character prompt blocks for consistency, automatic dialogue
bubbles with speaker detection, native vertical lettering, and a trapezoid
frame where the art's own perspective calls for it.

| | |
|---|---|
| ![page 1](docs/screenshots/pages/page-00.jpg) | ![page 2](docs/screenshots/pages/page-01.jpg) |
| ![page 5](docs/screenshots/pages/page-04.jpg) | ![page 7](docs/screenshots/pages/page-06.jpg) |

</details>

## ✨ Tour

<p align="center">
  <img src="docs/screenshots/v2/02-composer-trapezoid.png" width="720"
       alt="Visual composer with trapezoid frames"><br>
  <em>Visual composer — pages, frames, bubbles, SFX; the properties panel
  offers snap-to-edge and auto-gap so frame dividers stay parallel</em>
</p>

<p align="center">
  <img src="docs/screenshots/v2/04-storyboard.png" width="720"
       alt="Storyboard editor"><br>
  <em>Storyboard — one editable card per panel: scene, characters, shot,
  dialogue (speaker-aware)</em>
</p>

<p align="center">
  <img src="docs/screenshots/v2/07-assets.png" width="720"
       alt="Per-panel asset management"><br>
  <em>Assets — generate / regenerate / upload per panel, with variants and
  transparent-background overlays</em>
</p>

<p align="center">
  <img src="docs/screenshots/v2/01-showcase.png" width="720"
       alt="Showcase gallery"><br>
  <em>Showcase — every comic with its cover; view, edit, export, delete</em>
</p>

## ✨ Features

**Storyboard & story**
- LLM storyboard generation from novel text (detail-level slider), or write panels by hand
- Per panel: scene, characters, dialogue (`"Name：line"` marks the speaker), shot type (wide / medium / close-up / ECU / splash), location
- Project style profile, character prompt blocks, location blocks and a story bible — injected into every generation for cross-chapter continuity

**Image generation**
- SwarmUI integration; any installed model — danbooru-tag (SDXL/Illustrious/NoobAI) or natural-language (qwen-image) families, with per-request model / LoRA / prompt-format overrides
- Batch jobs with per-item errors, variants 1-4 with apply-what-you-like, fixed seeds for reproducibility
- img2img chaining (`init_image` + creativity) and mask inpainting for consistency and spot repairs
- Transparent-background overlays with automatic fallback matting; every PNG embeds its full generation recipe
- Local Real-ESRGAN upscaling (ONNX) for print-grade key art

**Page assembly & lettering**
- 36 built-in templates (manga / grid / hero / photo / webtoon long-strip / dynamic), custom row layouts, user-saved templates
- Automatic dialogue bubbles: speaker detection, opposite tails for two-speaker panels, slim balloons on close-ups
- Native CJK vertical typesetting: tight balanced columns (**≥5 glyphs per column, enforced**), vertical punctuation forms (︐ ︕ ︒ …)
- Style budget enforced by the pipeline: plain speech balloons by default; shout / whisper / narration as deliberate accents
- SFX text with stroke outline (era-appropriate presets), narration caption boxes, trapezoid frames that fill with art when the composition has real perspective
- Drag-a-line frame splitting in the composer, snap-to-edge / auto-gap, undo/redo

**Export & quality**
- PDF + ZIP in one call, page numbers (cover exempt), render scale up to 8× (4800×7200)
- Mandatory visual QC loop: any page renders to PNG at any scale for an agent (or you) to inspect
- 263 backend tests; path-traversal / id-injection / key-masking security hardening audited in a dedicated pass

## 🏗 Architecture

```mermaid
flowchart LR
    subgraph clients [drives the same API]
        UI["Web UI\nReact 19 + Vite"]
        AG["AI agent\nMCP · HTTP · CLI · Skill"]
    end
    subgraph backend ["FastAPI backend :5180"]
        API["42 agent endpoints\n+ storyboard / prompt / assets\n+ export / upscale"]
        R["PIL page renderer\nnative vertical typesetting"]
    end
    UI --> API
    AG --> API
    API --> R
    API --> LLM["LLM (OpenAI-compatible)\nstoryboard + prompt enhancement"]
    API --> S["SwarmUI\nlocal image generation"]
    R --> OUT["data/projects · data/assets\ndata/exports (PDF/ZIP)"]
```

## 🚀 Quick Start

Requires **Python 3.10+** and **Node.js 22+**.

```bash
git clone https://github.com/TTDiang2/TT_AutoManga.git
cd TT_AutoManga
./run.sh          # Windows: run.bat
```

The first run creates `.venv`, installs the backend dependencies and builds
the web UI, then serves <http://localhost:5180>. Later runs only start the
server.

Prefer not to touch your machine? Use Docker:

```bash
docker compose up --build      # also on http://localhost:5180
```

**You land on a finished comic.** The first start of an empty data directory
imports the bundled example 《魏征斩龙王》 (9 lettered pages) — open it in
the composer, take it apart, re-export it as PDF/ZIP. No GPU, no SwarmUI
needed for that.

**Image generation needs SwarmUI** (optional, but it is the only way to
produce images): `127.0.0.1:7801` by default, configurable in Settings;
`start-swarmui.bat` picks up `SWARMUI_DIR` (`setx SWARMUI_DIR
"D:\path\to\SwarmUI"` once). The **LLM endpoint** (storyboard generation,
prompt enhancement) is configured in Settings too — without one you can still
write panels by hand.

Optional extras:

```bash
pip install -r backend/requirements-mcp.txt         # MCP server
pip install -r backend/requirements-inference.txt   # local Real-ESRGAN upscaling
```

For frontend HMR during development: `npm --prefix frontend run dev`.

## 🤖 Agent access (MCP / Skill / CLI)

The pipeline is built to be **taken over by an AI agent** — any harness, any
model, no vendor lock-in:

- **MCP server** — `python -m backend.mcp_server` (stdio; deps in
  `backend/requirements-mcp.txt`). 36 typed tools covering the full workflow;
  `render_page_preview` returns image content so multimodal agents can *see*
  and QC their own pages. Register with any MCP client:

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

- **Agent Skill** — `skills/manga-maker/SKILL.md` follows the open
  [agentskills.io](https://agentskills.io) format: drop it into your agent's
  skills directory and it learns the full production craft — reader test,
  storyboard grammar, the character-consistency protocol, lettering
  discipline and the 7-point visual QC checklist. Content-neutral: the
  pipeline applies no filtering; content decisions stay with you and the
  model you drive it with.
- **HTTP / CLI** — `AGENTS.md` is the operator manual (golden path, schema,
  limits); `GET /openapi.json` is the machine schema; or use
  `python -m backend.agent_cli --help`.

## ⚙️ Configuration

Settings live in `data/settings.json` (gitignored, created on first change):

- **API Endpoint / Key / Model** — any chat-completions-compatible LLM (point at `http://127.0.0.1:11434/v1` for Ollama)
- **SwarmUI** — address plus presets combining model, LoRAs, steps, CFG, sampler and a global prompt suffix

## 🛠 Tech Stack

| Layer | Tech |
|---|---|
| Frontend | React 19, TypeScript, Vite, Zustand, @dnd-kit |
| Backend | FastAPI, pydantic v2, httpx, openai |
| Renderer | Pillow (server-side page renderer with native vertical typesetting) |
| Export | ReportLab (PDF), Pillow / ZIP |
| Upscale | ONNX Runtime (Real-ESRGAN) |
| AI | Any OpenAI-compatible LLM + SwarmUI |

## 📁 Project Structure

```
backend/          FastAPI app (api/, storage/, render/)
  agent.py        42 agent endpoints — the whole pipeline over HTTP
  mcp_tools.py    36 MCP tools mirroring the API
  assembly.py     template filling + automatic dialogue bubbles
  render/         server-side page renderer + vertical typesetting
  inference.py    local Real-ESRGAN upscaling
frontend/         React UI (storyboard, prompt lab, composer, showcase)
skills/manga-maker/   agent skill (production SOP + craft playbook)
docs/video/       demo film source (render(t) + frame sampler)
AGENTS.md         operator manual for AI agents
```

## 🤝 Contributing

Issues and PRs welcome. Backend tests: `python -m pytest backend/tests/`
(263 green). Frontend typecheck: `npm --prefix frontend run build`.

## 📄 License

MIT — see [LICENSE](LICENSE).

## ⚠️ Note

TT_AutoManga executes your creative direction as given. Story themes,
maturity level and imagery style are decided by the operator and the models
they configure; the pipeline itself neither filters nor judges content.
