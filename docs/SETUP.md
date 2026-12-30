# Setting up Luna

**To install and run without commands:** download the desktop installer from [Releases](https://github.com/Sehastrajit-S/Luna/releases/latest), open Luna, and follow the welcome screen. Luna downloads its own Python, libraries and browser. Choose **Set up local chat**. Luna downloads and runs its own model engine and models. Or choose **Use a cloud provider** and save your provider and API key in Settings. No configuration files need editing. First launch requires internet access.

Luna is a **server** (it does the thinking and keeps your chats, memory and files) and **apps** that talk to it: the desktop app, any browser, and the phone app. Set up the server once, on the computer that will run it, then use it from that computer (**Local**) or from your other devices (**Remote**, over Tailscale).

- [1. Pick how to run the server](#1-pick-how-to-run-the-server)
- [2. Choose a model](#2-choose-a-model)
- [3. Use it on this computer (Local)](#3-use-it-on-this-computer-local)
- [4. Use it from your other devices (Remote, over Tailscale)](#4-use-it-from-your-other-devices-remote-over-tailscale)
- [5. Updating](#5-updating)
- [Troubleshooting](#troubleshooting)

## 1. Pick how to run the server

| | Good for | You need |
|---|---|---|
| **A. Docker** | Any OS, nothing else to install, easy upgrades | [Docker Desktop](https://www.docker.com/products/docker-desktop/) (or Docker Engine on Linux) |
| **B. Desktop app** | A computer you use every day, with voice and desktop controls | Windows 10/11, macOS or Linux. Nothing else: it sets itself up on first launch |
| **C. From source** | Developing Luna, or Linux/macOS without Docker | Node.js 18+ and Python 3.10+ |

### A. Docker

```bash
docker run -d --name luna --restart unless-stopped \
  -p 127.0.0.1:8899:8899 -v luna_data:/app/data \
  ghcr.io/sehastrajit-s/luna:latest
```

Open **http://localhost:8899**. Everything Luna stores lives in the `luna_data` volume, including settings you save in the browser, so upgrading never loses anything.

Prefer Compose, with Ollama included? From a clone of this repo:

```bash
docker compose -f deploy/compose.yml up -d          # Luna + Ollama on CPU
docker compose -f deploy/compose.yml -f deploy/compose.gpu.yml up -d   # with an NVIDIA GPU
docker compose -f deploy/compose.cloud.yml up -d    # Luna only, for a cloud model
```

`-p 127.0.0.1:8899:8899` keeps Luna reachable from this computer only. Don't publish the port on your network; use Tailscale for other devices ([section 4](#4-use-it-from-your-other-devices-remote-over-tailscale)).

### B. Desktop app

1. Choose one route. Both install Luna and handle first-launch setup; you do not need both.

   Download the installer from [luna-ai-engine.com](https://www.luna-ai-engine.com/downloads) or [Releases](https://github.com/Sehastrajit-S/Luna/releases/latest): `Luna-Setup.exe` (Windows), `Luna-macos.dmg` (macOS) or `Luna-linux-x86_64.AppImage` (Linux).

   Or use the terminal on macOS or Linux (with Docker running, this starts the Luna server instead):
   ```sh
   curl -fsSL https://www.luna-ai-engine.com/install.sh | sh
   ```

   Or PowerShell on Windows:
   ```powershell
   irm https://www.luna-ai-engine.com/install.ps1 | iex
   ```
2. Open Luna. The first launch downloads a private copy of Python, Luna's libraries and its browser into your user profile, then starts the server. Progress and a **Try again** button appear in the app if a download fails.
3. Follow the welcome screen to download a local model or configure a cloud provider. You can reopen local model setup from **Settings → AI model → Set up a local model**.

When a Luna server is already running on port 8899 (from Docker or source), the desktop app uses it instead. Your chats, memory and settings live in the app's data folder, so updating the app never touches them.

### C. From source

```bash
git clone https://github.com/Sehastrajit-S/Luna.git && cd Luna
npm run setup     # asks a few questions, installs dependencies, writes configuration
npm run web       # Luna at http://localhost:8899
```

No manual file edits are needed. Choose local Ollama during setup, or configure a cloud provider and API key in **Settings → AI model** after starting Luna. For local models in the desktop app, setup installs the private model engine and downloads the models. Optional integrations can be configured later.

Desktop app from source: answer **y** to the desktop dependencies question during setup, then run `npm --prefix interfaces/desktop start`. On Windows, you can also double-click `setup.bat` to run the same setup wizard.

## 2. Choose a model

Open **Settings → AI model** in Luna, or set it in `.env` (start from [`.env.example`](../.env.example)).

- **Ollama (local, free, private):** install [Ollama](https://ollama.com) and pull a model, e.g. `ollama pull qwen2.5:7b`. With Docker Compose, Ollama is included: `docker compose -f deploy/compose.yml exec ollama ollama pull qwen2.5:7b`.
- **A cloud model:** pick the provider and paste its API key (Anthropic, Google, Groq, Mistral, Cohere, NVIDIA NIM, or any OpenAI-compatible service such as OpenRouter).

Optional extras in **Settings → Integrations**: GitHub, Spotify, and a SerpApi key for live store prices.

## 3. Use it on this computer (Local)

- **Browser:** http://localhost:8899
- **Desktop app:** opens on **This computer** by default (Settings → Server).

Nothing needs a token on the same computer.

## 4. Use it from your other devices (Remote, over Tailscale)

[Tailscale](https://tailscale.com) is a free private network between your devices. Luna stays off the public internet; only devices signed in to your tailnet can reach it.

### On the computer running Luna

Install Tailscale and sign in. Then:

| Server type | Share it |
|---|---|
| From source (C) | `npm run serve:tailscale` (starts Luna and shares it) |
| Desktop app (B) or Docker (A) | `tailscale serve --bg --https=8899 http://127.0.0.1:8899` |

Luna is now at `https://<this-computer>.<your-tailnet>.ts.net:8899`. Stop sharing with `npm run serve:tailscale:off` or `tailscale serve --https=8899 off`.

### On your other devices

Install Tailscale on each device and sign in with the **same account**.

| Device | How |
|---|---|
| Another computer with the desktop app | Settings → Server → **Remote over Tailscale**. Luna lists the servers it finds; pick yours and click **Save and restart**. |
| Any browser, including phones | Open `https://<this-computer>.<your-tailnet>.ts.net:8899`. On a phone, "Add to Home Screen" makes it open like an app. |
| Android app | Settings → Server: enter the same URL. |

### Who gets in without a token

- **Your own devices** (same Tailscale account) get in without a token when Luna was started from source or with the desktop app.
- **Docker:** Tailscale's proxy reaches the container from outside it, so Luna can't confirm the signed-in account and every remote device needs the **access token** once:
  ```bash
  docker exec luna cat /app/data/local_api_token
  ```
  Open `https://<…>.ts.net:8899/#token=<token>` once in each browser, or paste the token in the desktop app's Server settings.
- **Other people on your tailnet** always need the token. It's in `data/local_api_token` and printed by `npm run serve:tailscale`. Treat it like a password: it gives full access to that Luna.

Details: [REMOTE.md](REMOTE.md).

## 5. Updating

| Setup | Update |
|---|---|
| Docker | `docker pull ghcr.io/sehastrajit-s/luna:latest`, then recreate the container (or `docker compose -f deploy/compose.yml pull && docker compose -f deploy/compose.yml up -d`). Your data stays in the volume. |
| Desktop app | Download the new `Luna-Setup.exe` from Releases, quit Luna (including the tray icon), and run it. Settings and chats are kept. |
| From source | `git pull`, `npm run luna -- install`, then restart the server. |

Building installers yourself: `npm run build:desktop` writes `dist/desktop/Luna-Setup.exe`. All build output goes under `dist/<target>/` (desktop, android, ios, server) and is never committed.

## Troubleshooting

- **"Luna's server isn't running" in the app:** with Docker, check `docker ps` and `docker logs luna`. From source, check the terminal running `npm run web`.
- **The `ts.net` address doesn't load:** Tailscale must be on and signed in on both devices, and `tailscale serve status` on the server should list port 8899.
- **Luna keeps asking for a token from your phone:** that phone is signed in to a different Tailscale account, or the server runs in Docker (see above).
- **PowerShell drops the `--`** in `npm run luna -- …`: use the dedicated scripts (`npm run serve:tailscale`, `npm run chat`, `npm run setup`).
- **Voice, meeting mode or microphone don't work in the browser:** the page must be HTTPS (the `ts.net` address) or `localhost`; browsers block the microphone elsewhere.
