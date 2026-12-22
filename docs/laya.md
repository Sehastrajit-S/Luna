# Laya: the fast intent router and feeling reader

Laya is a small model (a 0.8B reader with a trained head per question) that Luna asks two things about every
message, in a fraction of a second:

- **Feeling**: how the writer feels (happy, excited, amused, love, curious, sad, afraid, angry, or none). This
  sets Luna's tone.
- **Route**: what the message wants (chat, lookup, music, apps, pc, schedule, messages, ...). This is logged
  next to what Luna actually did, which gives training data and shows when the router is good enough to act
  alone. It never changes a reply yet.

It runs on the same computer as Luna, on the CPU or a GPU, and nothing leaves the machine.

## How it gets onto a computer

Luna does it all by itself, in the background, the first time the server starts
([server/runtime/laya/supervisor.py](../server/runtime/laya/supervisor.py)):

| Step | Where | Size |
|---|---|---|
| Laya's own Python environment (Laya needs torch, which Luna's doesn't carry) | `data/laya/env` | about 700 MB on disk |
| torch: the CPU build, or Apple's default on macOS (`LAYA_DEVICE=cuda` installs the CUDA build) | in that environment | about 200 MB to download |
| The trained heads: `router/`, `feeling/`, `moment/` from [Sehastrajit/luna-laya](https://huggingface.co/Sehastrajit/luna-laya) | `data/laya/models` | 48 MB |
| The reader, `Qwen/Qwen3.5-0.8B` through `nandakishorm/vega-U` | `data/laya/hf`, or your `HF_HOME` | about 1.8 GB |

Then it starts [server/runtime/laya/serve.py](../server/runtime/laya/serve.py) on `127.0.0.1` with a random port
and a token in `data/laya/token`. It keeps the service running and restarts it after a crash (three times, then
it stays down until Luna restarts). Its output goes to `data/laya/service.log`.

Until the service is ready, and whenever it's off, down or slow, Luna uses its word rules instead. Setting up
never delays a reply. The status page shows the progress ("installing torch", "loading the Laya reader") or the
error.

It is skipped on computers with less than 6 GB of memory, and on test instances (`BACKGROUND_JOBS_ENABLED=false`).

## Settings

| Setting | Default | What it does |
|---|---|---|
| `LAYA_ENABLED` | `true` | Also in Settings, AI model. Off means it is never installed or started. |
| `LAYA_MODELS_REPO` | `Sehastrajit/luna-laya` | Where the trained heads come from |
| `LAYA_MODELS_REVISION` | `main` | A branch, tag or commit of that repo |
| `LAYA_DEVICE` | `auto` | `auto` uses the GPU when torch sees one with 2.5 GB free; `cpu`; `cuda` installs CUDA torch |
| `LAYA_PYTHON` | empty | Python 3.11+ to build the environment from; empty uses the one running Luna |
| `LAYA_ROUTER_URL`, `LAYA_ROUTER_TOKEN` | empty | Use a Laya service on another computer instead; nothing is set up here |

To start over, stop Luna and delete `data/laya`.

## Publishing new heads

The heads are trained in `experiments/laya_router` (router, moment) and `experiments/feeling_model` (feeling).
Those folders are not in the repository. To publish what the nightly retrain promoted:

1. Copy the promoted folders into a `router/`, `moment/` and `feeling/` layout. Each head folder needs
   `calibration.json`, `heads.npz`, `manifest.json`, and a `questions.json` holding the exact questions it was
   fitted on. The feeling folder needs `layer.npz` and `meta.json`.
2. Check that no file holds message text.
3. Run `hf upload Sehastrajit/luna-laya <folder> .`.

Installed copies download the heads once. To pick up new ones, delete `data/laya/models` and restart, or pin
`LAYA_MODELS_REVISION` to the new commit.

Laya (Convai Innovations), vegaml and Qwen3.5-0.8B are Apache-2.0.
