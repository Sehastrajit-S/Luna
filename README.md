<div align="center">
  <img src="docs/site/public/images/banner.png" width="100%" alt="Luna: the open-source AI engine you own" />

  <h1>Luna: the open-source AI engine you own</h1>

  <h3>A self-hosted AI assistant that runs on your machine, works with any model, and follows you to every device.</h3>

  <p>
    <a href="https://github.com/Sehastrajit-S/Luna/releases/latest"><img src="https://img.shields.io/github/v/release/Sehastrajit-S/Luna?style=flat-square&color=6d28d9&label=release" alt="Latest release" /></a>
    <a href="https://github.com/Sehastrajit-S/Luna/releases"><img src="https://img.shields.io/github/downloads/Sehastrajit-S/Luna/total?style=flat-square&color=7c3aed" alt="Downloads" /></a>
    <a href="https://github.com/Sehastrajit-S/Luna/stargazers"><img src="https://img.shields.io/github/stars/Sehastrajit-S/Luna?style=flat-square&color=8b5cf6" alt="Stars" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/github/license/Sehastrajit-S/Luna?style=flat-square&color=a78bfa" alt="MIT license" /></a>
    <a href="https://github.com/Sehastrajit-S/Luna/commits/main"><img src="https://img.shields.io/github/last-commit/Sehastrajit-S/Luna?style=flat-square&color=c4b5fd" alt="Last commit" /></a>
  </p>

  <p>
    <a href="https://github.com/Sehastrajit-S/Luna/releases/latest"><b>Download</b></a> ·
    <a href="https://www.luna-ai-engine.com"><b>Docs</b></a> ·
    <a href="#quick-start"><b>Quick start</b></a> ·
    <a href="#a-quick-tour"><b>Tour</b></a> ·
    <a href="docs/REMOTE.md"><b>Use it anywhere</b></a> ·
    <a href="server/skills/README.md"><b>Write a skill</b></a> ·
    <a href="CONTRIBUTING.md"><b>Contribute</b></a> ·
    <a href="https://github.com/Sehastrajit-S/Luna/discussions"><b>Discussions</b></a>
  </p>
</div>

<p align="center">
  <img src="docs/media/luna-demo.webp" width="100%" alt="Luna 0.5 demo: ten apps that come with Luna, any model, voice, asking for an app and using it, approving an email before it is sent, projects and roadmaps, the dark theme, and Luna on desktop and phone" />
  <br />
  <sub><a href="docs/media/luna-demo.mp4">Watch with sound</a> · <a href="https://www.luna-ai-engine.com/demo">Try it in your browser</a></sub>
</p>

Luna is an open-source, self-hosted AI assistant and agent engine, a private alternative to hosted chatbots. Chat with it or talk to it, hand it your files, let it take meeting notes, search the web and write documents, and keep everything on hardware you own. It runs local LLMs through Ollama out of the box, or any cloud model you choose: Claude, Gemini, OpenAI, Groq, Mistral and more.

- **Stop paying for 10 apps.** Tasks, notes, budget, meeting notes, news, recipes and more come with Luna, free and open source. Need another? Ask her to make it.
- **Private by default.** Inference runs locally through Ollama. Memory, chats and files stay in your own SQLite database.
- **Any model.** Choose your provider in Settings → AI model: Ollama, Claude, Gemini, Groq, Mistral, Cohere, NVIDIA NIM or any OpenAI-compatible endpoint.
- **Remembers you.** Facts and preferences carry over between conversations.
- **Works with your files.** Attach PDFs, Word, Excel, slides, images or code. Everything you share, and everything Luna makes, lands in the Library.
- **Extend it in plain text.** A skill is a folder with a short JSON file and a Markdown file. No Python needed.
- **Everywhere you are.** Desktop app, browser and phone. Reach your own Luna from anywhere over Tailscale, with no ports opened to the internet.

## Quick start

**Download the app** from the [latest release](https://github.com/Sehastrajit-S/Luna/releases/latest):

| Platform | File |
|---|---|
| Windows | `Luna-Setup.exe` |
| macOS | `Luna-macos.dmg` (Apple silicon and Intel) |
| Linux | `Luna-linux-x86_64.AppImage` |
| Android | `Luna-android.apk` |
| iPhone / iPad | Open your Luna in Safari and choose **Add to Home Screen** |

The desktop apps set themselves up on first launch (no Python install needed) and run a local server, or connect to one on another computer.

**No commands or file edits:** download the installer, open Luna, and follow the welcome screen. For local chat, click **Set up local chat**. Luna downloads and runs its own model engine and models. For a cloud model, choose **Use a cloud provider** and save your provider and API key in Settings. Luna installs its own Python, libraries, and browser automatically. Internet access is needed for the first download.

<details>
<summary>Developer and server installation options</summary>

**One-line install**

macOS / Linux (Terminal):

```bash
curl -fsSL https://www.luna-ai-engine.com/install.sh | sh
```

Windows (PowerShell):

```powershell
irm https://www.luna-ai-engine.com/install.ps1 | iex
```

**Docker** (any OS, server and web UI):

```bash
docker run -d --name luna -p 127.0.0.1:8899:8899 -v luna_data:/app/data ghcr.io/sehastrajit-s/luna:latest
```

Open http://localhost:8899, then pick a model in **Settings → AI model** (a local Ollama model or a cloud API key).

**From source** (Node.js 18+, Python 3.10+):

```bash
git clone https://github.com/Sehastrajit-S/Luna.git && cd Luna
npm run setup             # asks a few questions, installs dependencies, writes configuration
npm run web               # opens Luna at http://localhost:8899
```

</details>

**Use it from your phone or another computer:** share it privately over Tailscale with `npm run serve:tailscale`.

The full guide, covering Local and Remote setup, Docker, models and updating, is [docs/SETUP.md](docs/SETUP.md).

## A quick tour

Luna is a **personal AI engine** you run on your own computer. The chat model generates a reply. Luna brings your saved context, files, tools, and apps into the same workspace. You can switch between a local model and a cloud provider while keeping the same Luna workspace.

### Memory you can review and a tone that adapts

Ask Luna to remember that you prefer short answers, then start a new conversation. Luna can use that preference again, and you can review or remove saved facts. Its personality panel shows the style it has learned, including how much warmth, humor, and detail you prefer. On supported machines, Luna uses its local Laya model to read the tone of a message and adjust the reply. [How Laya works](docs/laya.md)

<img src="docs/screenshots/desktop-personality.png" width="100%" alt="Luna's personality panel showing mood, energy, and learned style preferences" />

### Explore your Knowledge Base

Open **KBase** in the sidebar to save documents and links, organize them into shelves, and search the passages Luna has indexed. Related documents appear as linked points in an interactive graph. Open a point to read its source, or choose **+ → What Luna knows about you** to review, correct, or forget a saved fact.

<img src="docs/screenshots/desktop-knowledge-base.png" width="100%" alt="Luna’s Knowledge Base with an interactive graph of sample documents, shelves, and saved facts" />

### Chat and built-in apps can share the same data

Tell Luna you spent money on groceries, then open **Apps → Budget** to see the entry in the same Budget Buddy ledger. Use **Clock** to compare time zones or set a timer. To make an app of your own, choose **Apps → Add app → Create App**, describe what it should do, and test the preview before saving it to **My apps**. You can also import an app ZIP. [App guide](docs/APPS.md) · [Budget Buddy ledger](https://github.com/Sehastrajit-S/Luna/pull/44)

<img src="docs/screenshots/desktop-apps.png" width="100%" alt="Luna's Apps launcher with Budget, Clock, and the Add app button" />

### See what shapes Luna’s personality

Open the mood button at the bottom of Luna’s sidebar. The personality engine page shows what influenced her current mood, such as your message, voice tone, or the time of day. Explore the interactive brain visualization, revisit earlier moods, or tell Luna how you actually felt if she misread you.

<img src="docs/screenshots/desktop-personality-engine.png" width="100%" alt="Luna’s personality engine with an interactive 3D brain, a sample mood explanation, and recent mood history" />

### Open the same Luna on another device

Run Luna on your computer and open that same server from your laptop or phone. Your conversations, Library, and saved apps are there when you reconnect. Tailscale lets you reach your server over a private network when you're away from home. [Remote access guide](docs/REMOTE.md)

<table>
  <tr>
    <td align="center"><img src="docs/screenshots/mobile-chat.png" width="250" alt="Luna chat on a phone" /></td>
    <td align="center"><img src="docs/screenshots/mobile-library.png" width="250" alt="Luna Library on a phone" /></td>
  </tr>
</table>

## Any model

<p>
  <img src="docs/images/logos/ollama.png" width="36" height="36" alt="Ollama" align="center" /> <img src="docs/images/logos/claude.png" width="36" height="36" alt="Claude" align="center" /> <img src="docs/images/logos/gemini.png" width="36" height="36" alt="Gemini" align="center" /> <img src="docs/images/logos/openai.png" width="36" height="36" alt="OpenAI" align="center" /> <img src="docs/images/logos/groq.png" width="36" height="36" alt="Groq" align="center" /> <img src="docs/images/logos/mistral.png" width="36" height="36" alt="Mistral" align="center" /> <img src="docs/images/logos/cohere.png" width="36" height="36" alt="Cohere" align="center" /> <img src="docs/images/logos/nvidia.png" width="36" height="36" alt="NVIDIA NIM" align="center" /> <img src="docs/images/logos/lmstudio.png" width="36" height="36" alt="LM Studio" align="center" /> <img src="docs/images/logos/llamacpp.png" width="36" height="36" alt="llama.cpp" align="center" />
</p>

| Provider | `llm_provider` | Key |
|---|---|---|
| <img src="docs/images/logos/ollama.png" width="20" height="20" alt="Ollama" align="center" /> **Ollama** (local, default) | `ollama` | none |
| <img src="docs/images/logos/claude.png" width="20" height="20" alt="Claude" align="center" /> **Anthropic Claude** | `anthropic` | `anthropic_api_key` |
| <img src="docs/images/logos/gemini.png" width="20" height="20" alt="Gemini" align="center" /> **Google Gemini** | `google` | `google_api_key` |
| <img src="docs/images/logos/groq.png" width="20" height="20" alt="Groq" align="center" /> **Groq** | `groq` | `groq_api_key` |
| <img src="docs/images/logos/mistral.png" width="20" height="20" alt="Mistral" align="center" /> **Mistral AI** | `mistral` | `mistral_api_key` |
| <img src="docs/images/logos/cohere.png" width="20" height="20" alt="Cohere" align="center" /> **Cohere** | `cohere` | `cohere_api_key` |
| <img src="docs/images/logos/nvidia.png" width="20" height="20" alt="NVIDIA" align="center" /> **NVIDIA NIM** | `nvidia-nim` | `nvidia_nim_api_key` |
| <img src="docs/images/logos/openai.png" width="20" height="20" alt="OpenAI" align="center" /> <img src="docs/images/logos/lmstudio.png" width="20" height="20" alt="LM Studio" align="center" /> <img src="docs/images/logos/llamacpp.png" width="20" height="20" alt="llama.cpp" align="center" /> **OpenAI, OpenRouter, LM Studio, llama.cpp** | `openai-compatible` | `openai_api_key` (optional for local) |

You can also list several Ollama servers in priority order, add cloud fallbacks with `llm_fallback_chain` (a failed call moves to the next one automatically), and switch models from the model pill in the chat box. Every option is documented in [`.env.example`](.env.example).

## Skills

A skill teaches Luna a new job. Drop a folder into `server/skills/` and it's picked up on the next request:

```
server/skills/my-skill/
├── skill.json   ← name, description, optional /trigger command, which tools it may use
└── SKILL.md     ← the instructions Luna follows
```

Community skills in the [Agent Skills](https://agentskills.io) format (a `SKILL.md` with `name` and `description` frontmatter) install the same way: `luna skill:install github:owner/repo/path/to/skill`, or a `https://github.com/…/tree/<branch>/<path>` link. Their `allowed-tools` become Luna permissions, so shell and file access need your OK at install.

Built in: [research](server/skills/research/), [coding agent](server/skills/coding-agent/), [desktop agent](server/skills/desktop-agent/), [dataset builder](server/skills/dataset-builder/), [document drafter](server/skills/document-drafter/), [file builder](server/skills/file-builder/), [resume checker](server/skills/resume-checker/), [job application assistant](server/skills/job-application-assistant/), [workspace suite](server/skills/workspace-suite/), plus search skills for news, papers, products, jobs, local places and tech docs. Start from [`server/skills/_template/`](server/skills/_template/).

## Run it your way

| | Command |
|---|---|
| Browser UI | `npm run web` |
| Desktop app | `npm --prefix interfaces/desktop start` |
| Share over Tailscale | `npm run serve:tailscale` |
| Terminal chat | `npm run chat` |
| Docker with Ollama / GPU / cloud model | `docker compose -f deploy/compose.yml up -d` / add `-f deploy/compose.gpu.yml` / `deploy/compose.cloud.yml` |
| Something broken? | `npm run luna -- doctor` |

Luna also exposes its memory, web, workspace, GitHub, Google and Microsoft tools as [MCP servers](CLAUDE.md#claude-desktop-mcp-setup) for Claude Desktop (`python -m server.mcp.server_memory`, …), plus add-ins for [VS Code](external_apps/vscode/), [Office](external_apps/office/) and [Google Workspace](external_apps/google-workspace/).

<details>
<summary><b>Business mode</b>: multi-user auth, rate limiting, team chat channels</summary>

<br />

Set `luna_variant=business` in `.env` (or start from [`deploy/.env.business.example`](deploy/.env.business.example)) to get multi-user JWT auth, per-user rate limiting, and Telegram, WhatsApp, Signal, Discord, Slack and webhook channels. Run it with `npm run luna -- docker:business`. Voice and desktop automation stay in personal mode.

</details>

<details>
<summary><b>Health platforms</b>: Fitbit, Oura, Garmin, Apple Health and more</summary>

<br />

<img src="docs/site/public/images/health-platforms.svg" width="100%" alt="Health platform integrations" />

Luna syncs Fitbit, Google Fit, Oura, Withings, Garmin, Apple Health and Samsung Health into 23 normalized metrics stored locally, so you can ask "How was my sleep this week?". Adding a platform is one Python file; see [`server/services/health_integrations/`](server/services/health_integrations/).

</details>

## Project layout

```
server/        FastAPI server: chat pipeline, memory, tools, connectors, skills, MCP servers
interfaces/    every client: web, mobile (Capacitor), desktop (Electron), cli, vscode, office, google-workspace
tests/         unit tests and evals
docs/          reference docs, REMOTE.md, and the docs website (docs/site)
deploy/        Docker Compose files and .env templates
scripts/       build, Docker and screenshot helpers
```

## Architecture

<p align="center">
  <img src="docs/images/architecture.svg" width="100%" alt="Luna architecture: clients and verified channels feed one chat pipeline; the agent loop reads memory, runs tools behind a permission gate, and calls an LLM layer that fails over from the active model to other Ollama servers and then to configured cloud providers."/>
</p>

**How a message flows.** Every client posts to the same chat stream. The pipeline saves the message, answers small talk without a model, builds context (relevant memories, personality, the conversation's working state, matching skills), runs quick commands, then hands the turn to the **agent loop**: the model calls tools, sees the results and repeats until it can answer. Risky tools (sending a message, closing an app, saving a skill) wait for your approval. Finalize saves the reply and queues background work such as extracting new facts.

**Models.** [`server/services/llm/`](server/services/llm/) decides where each call goes. `targets.chain()` lists the active model first, then the best model on each of your other Ollama servers, then any cloud providers you listed in `llm_fallback_chain`. If a target fails before it has produced any output, the same request moves to the next one, and the failed target is skipped for 30 seconds. Chats never go to a cloud provider you didn't configure. Native tool calling works on Ollama, OpenAI-compatible APIs (OpenAI, OpenRouter, NVIDIA NIM, Groq, Mistral) and Anthropic.

**Memory.** Facts live in SQLite with importance and recency, embeddings in ChromaDB. New facts are deduplicated or checked for contradictions, a nightly job merges near-duplicates and keeps at most `memory_max_facts`, and facts about who you are are never dropped. `search_past_conversations` finds earlier chats. Luna can also save a workflow that worked as a **learned skill** (`save_skill`, with your approval), which it follows the next time a matching request comes in.

**Channels.** Telegram, WhatsApp, Signal, Discord, Slack, GitHub and a generic webhook. Every inbound webhook must prove its sender (Telegram secret token, WhatsApp, Slack and GitHub HMAC, Discord Ed25519, a shared secret for the generic webhook) and stays off until that secret is set; Signal is polled from a local [signal-cli-rest-api](https://github.com/bbernhard/signal-cli-rest-api), so it needs no public URL. Senders listed in `channel_owner_ids` get the full Luna. Anyone else gets a **pairing code** and no model call; approve it with `luna pairing approve CODE`, or by replying `approve CODE` from your own account, and that person gets **their own guest agent**: separate history and notes, none of your memory or accounts, and only sandboxed tools (web search, public pages, and Python in a Docker container with no network). The business variant answers everyone with plain chat instead.

**Setup checks.** `luna doctor` checks tools, models, channels, secrets and access settings, and says how to fix each problem (also at `/api/system/doctor`).

**Observability.** Every LLM call, embedding, tool call and memory lookup is recorded as a trace (provider, model, attempt, latency, tokens, failure reason), served at `/api/observe/metrics` and `/api/observe/traces`. `/api/system/llm-selection` shows the active model, the failover chain and any target cooling down.

More detail on the server internals: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Contributing

Pull requests are welcome. The easiest first contribution is a skill: copy [`server/skills/_template/`](server/skills/_template/) and fill in two files. For code changes:

```bash
npm run test:smoke   # server syntax, CLI and tool tests
npm run build        # web type check and bundle
```

The tests never launch apps, type, lock the screen or play audio. See [CONTRIBUTING.md](CONTRIBUTING.md) for details.

Have a question or an idea? Start a [discussion](https://github.com/Sehastrajit-S/Luna/discussions). Use [issues](https://github.com/Sehastrajit-S/Luna/issues) for bugs and confirmed feature requests.

## Privacy

- With Ollama, no prompt or reply leaves your machine.
- Chats, memory and files live in `data/` on the server, in SQLite and ChromaDB.
- External services (web search, news, weather, Spotify, cloud models) are contacted only when you configure and use them.
- Remote access goes over your private Tailscale network, never the open internet.

## License

[MIT](LICENSE)
