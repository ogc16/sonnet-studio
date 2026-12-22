# Sonnet Studio — an OpenCode video director that runs 100% on your PC

Sonnet Studio plugs **OpenCode v2** into a **local llama.cpp model** and a **local
procedural video renderer**, so you can describe a short clip in plain language
and get a real MP4 on your PC. No API keys, no paid services, no cloud calls.

> **What "Sonnet" means here:** *Sonnet* is the name of the OpenCode director
> agent in `.opencode/agents/sonnet.md`. It is **not** Anthropic's Claude Sonnet.
> The language model behind it is `Qwen3-4B-Instruct-2507` (Q4_K_M GGUF) served
> locally by llama.cpp.

## Documentation

| Document | Contents |
| --- | --- |
| [docs/UML.md](docs/UML.md) | System context, deployment, component, class, CLI flow, sequence, state, ER, and data-flow diagrams (Mermaid) |
| [docs/TECHNICAL_REFERENCE.md](docs/TECHNICAL_REFERENCE.md) | Full CLI/API/schema reference, timeline math, rendering/audio/FFmpeg internals, shot-consistency algorithm, Open-Higgsfield bridge, history library, agent config, performance, verification recipes, troubleshooting |

## What it actually makes (read this first)

The renderer produces **AI-directed procedural motion-graphics clips**: animated
titles, neon landscapes, starfields, tunnels, skylines, gears, light trails,
waves and particles, with a locally synthesized stereo soundtrack, encoded to
H.264/AAC MP4 by FFmpeg, plus a poster JPG.

It is **not** diffusion text-to-video. Clips are stylized motion graphics, not
photorealistic or live-action footage. A real text-to-video model (Wan 2.x, etc.)
needs a CUDA GPU with 8–16+ GB VRAM and many GB of weights; this PC has neither
(see [Hardware notes](#hardware-notes--performance-on-this-pc)).

The local LLM is the **director**: it reads your idea, picks style / title /
subtitle / shots, and runs the renderer (or writes a storyboard plan JSON).

## Real-photo mode (local AI stills + camera motion)

This is the "photorealistic-ish" option: it generates still images locally with
stable-diffusion.cpp and animates them into a video (Ken Burns motion +
crossfades + title/outro + soundtrack). No cloud, no paid APIs.

```powershell
python studio\make_video.py --real --style noir --title "NIGHT RAIN" --subtitle "Neon reflections" --idea "rainy city street at night, cinematic, wet pavement reflections" --duration 10 --real-images 3 --real-steps 12 --real-width 512 --real-height 512 --out output\night-rain-real.mp4
```

Notes:
- **Slow on this PC:** SD 1.5 on CPU takes several minutes per image (3 images x ~3-10 min depending on steps/size). Use `--real-images 2` and `--real-steps 10-12` for a faster test.
- **RAM:** llama-server is already using ~4.5-6.6 GB. Running SD image generation at the same time on 16 GB can swap heavily. For best results stop llama-server first (`.\stop-local-llm.ps1`), render the `--real` clip manually, then start it again.
- **Quality:** this is SD 1.5 at 512x512, CPU-generated - "AI photo-like", not true photorealistic footage. It is the realistic local ceiling for this hardware.
- **Model download (one-time):** `stable-diffusion-v1-5-pruned-emaonly-Q4_0.gguf` (~1.5 GB) into `%LOCALAPPDATA%\sonnet-studio\models-sd\`. The sd.cpp binary (CPU) is already installed at `%LOCALAPPDATA%\sonnet-studio\sd.cpp\`.


### Shot consistency: locked keyframes + start/end frame roles

Real-photo mode now follows Open-Higgsfield's start/end frame workflow locally:

1. Each shot generates a **locked keyframe** first (PNG saved under `output\_stills\<slug>\`).
2. The previous shot's locked keyframe is passed to `sd-cli` as the **start-frame reference** (`-i` + `--strength`), and its `file://` URI is recorded in `input_references` with role `start_frame_reference` / `start_frame`.
3. Each animated shot starts from its locked keyframe (`start_frame` / `start_image_url`) and eases toward the next shot's locked keyframe (`end_frame` / `end_image_url`), so adjacent shots share framing and the next shot's start frame matches the previous shot's end frame.
4. Every completed run is recorded in `output\history\` with exact prompt, negative prompt, seed, model, frame roles, and file paths.

```powershell
# anchor (default): chained start-frame img2img at strength 0.35
python studio\make_video.py --real --style noir --title "NIGHT RAIN" --idea "rainy city street at night" --duration 10 --real-images 3 --real-steps 12 --real-consistency anchor --real-anchor-strength 0.35 --out output\night-rain-real.mp4

# locked: chained start-frame + identical seed on every shot
# varied: independent shots, no start-frame chaining
```

Search the history library or open the HTML gallery:

```powershell
python studio\make_video.py --history
python studio\make_video.py --history --history-query "seed=143 medium cinematic"
python studio\make_video.py --history-gallery
```

### Open-Higgsfield integration (local engine/models)

`sonnet-studio` can reuse local image engines/models from the sibling Open-Higgsfield project when available (no cloud). It auto-discovers:

- Open-Higgsfield folder: `C:\Users\user\OneDrive\Desktop\pr\Open-Higgsfield` (or set `OPEN_HIGGSFIELD_DIR`)
- sd-cli: `%LOCALAPPDATA%\sonnet-studio\sd.cpp\sd-cli.exe` first, then Open-Higgsfield `engine-prebuilt/sd-cli.exe` / built engine
- models: `%LOCALAPPDATA%\sonnet-studio\models-sd\` and Open-Higgsfield `models\` / `models\shared\`

Check what was detected:

```powershell
python studio\make_video.py --doctor
python studio\make_video.py --list-local-models
```

Use a specific local model (example):

```powershell
python studio\make_video.py --real --real-model "C:\Users\user\AppData\Local\sonnet-studio\models-sd\stable-diffusion-v1-5-pruned-emaonly-Q4_0.gguf" --style nature --title "LOCAL FRAME" --idea "cinematic mountain sunrise, photorealistic" --duration 8 --real-images 2 --real-steps 10 --out output\local-frame-real.mp4
```

### Docker / env wiring (use from Open-Higgsfield)

Open-Higgsfield's `.env.example` documents `SONNET_STUDIO_URL` and `SONNET_STUDIO_API_KEY`; its `docker-compose.yml` passes both into the container and adds `host.docker.internal:host-gateway` so the container can reach a Sonnet Studio server running on the host. This registers **sonnet-studio** (provider "Sonnet Studio", slug `local/sonnet-studio`) in the image model picker.

1. Set the backend URL (host-run Sonnet Studio example; replace `<PORT>` with your server's port):

   ```powershell
   $env:SONNET_STUDIO_URL="http://host.docker.internal:<PORT>"
   # optional
   $env:SONNET_STUDIO_API_KEY="..."
   ```

2. Build and run: `docker compose up --build -d` (from the Open-Higgsfield folder).
3. Open `http://localhost:8787` (local compose binds `127.0.0.1`).
4. In the image creation UI, open the model picker (image catalog). **sonnet-studio** (provider "Sonnet Studio", slug `local/sonnet-studio`) is listed.
5. Generate an image with `local/sonnet-studio`; the output is saved into the normal library/history with prompt/seed metadata (same app path as other generations).

MCP/CLI check (against the running app):

```powershell
python oh.py models --kind image --search sonnet            # lists local/sonnet-studio
python oh.py image "test prompt" --model local/sonnet-studio
# or call the MCP generate_image tool with model="local/sonnet-studio"
```

Full env/compose contract and diagrams: [docs/TECHNICAL_REFERENCE.md §14](docs/TECHNICAL_REFERENCE.md#14-docker--env-wiring-open-higgsfield--sonnet-studio) · [docs/UML.md §12–13](docs/UML.md#12-docker-deployment-open-higgsfield--sonnet-studio).

### Docker image (GHCR)

The renderer is also published as `ghcr.io/ogc16/sonnet-studio:latest` (MIT licensed). It runs procedural mode out of the box; real-photo mode needs local `sd-cli` and an SD model mounted into the container.

```powershell
docker pull ghcr.io/ogc16/sonnet-studio:latest
docker run --rm -v "$PWD/output:/app/output" ghcr.io/ogc16/sonnet-studio:latest --quick --style synthwave --title "DOCKER TEST" --idea "neon horizon" --duration 5 --width 640 --height 368 --fps 12
```

Build locally with `docker build -t sonnet-studio .` and run `docker run --rm sonnet-studio --doctor`.

## Quick start

From PowerShell:

```powershell
cd C:\Users\user\OneDrive\Desktop\pr\sonnet-studio
.\run-sonnet.ps1
```

This starts the local LLM (first start ~10–25 s), opens the OpenCode TUI already
set to the `sonnet` agent and the `local/sonnet-4b` model, and warms the LLM's
prompt cache in the background while you type (see [Warm prompt
cache](#warm-prompt-cache-recommended)).

Then type what you want, for example:

- `Make an 8 second cosmic clip called STARBOUND with the subtitle Beyond the noise`
- `/clip a rainy noir city clip with a glowing title NIGHT SHIFT`

The agent picks the style and arguments, runs `python studio\make_video.py ...`,
waits for the render, and replies with the MP4 path, poster path and shot list.
Everything it creates lands in `output\`.

### One-shot from the command line (no TUI)

```powershell
.\run-sonnet.ps1 run --auto --title "Circuit Bloom" "Make a 6 second tech-style clip titled CIRCUIT BLOOM with subtitle Ideas in motion. Render it to output\circuit-bloom.mp4 and tell me what you made."
```

`--auto` approves the agent's shell command without an interactive prompt; the
agent's deny rules (web tools, skills, subagents) still apply.

> On this CPU a **cold** first reply takes several minutes: the model must
> prefill ~4,700 tokens of system prompt + tool definitions before it can emit
> its first token (~13–15 tokens/s). Tool round-trips after that are much faster
> because llama.cpp reuses the cached prompt prefix. See [Warm prompt
> cache](#warm-prompt-cache-recommended) to skip most of that wait.

Stop the LLM server when you are done:

```powershell
.\stop-local-llm.ps1
```

### Warm prompt cache (recommended)

The first request in a fresh llama-server session has to prefill the whole
system prompt and tool definitions. `warmup-local-llm.ps1` sends that exact
prefix once (template: `studio\warmup-request.json`, 1 token of output) so the
KV cache is ready before you ask for a clip:

```powershell
.\warmup-local-llm.ps1
```

- `.\run-sonnet.ps1` (interactive TUI) starts the warmup automatically in the
  background, so it overlaps with the time you spend typing. Use `-NoWarmup` to
  skip it.
- On this laptop the cold warmup took 286 s for 4,736 prompt tokens (~16.6
  tokens/s); against an already warm server the same call returns in seconds.
- Re-running a one-shot `opencode run` right after a previous run is also warm
  as long as the same llama-server is still running (same prefix, new user
  message only).
- If you edit the agent prompt or its permissions, regenerate the template so
  the prefix matches again (see [Troubleshooting](#troubleshooting)); a stale
  template still works, it just reuses less.

### Use the renderer directly (no LLM, instant)

```powershell
# Quick mode: 4-shot clip from a style + idea
python studio\make_video.py --quick --style synthwave --title "MIDNIGHT DRIVE" --subtitle "A neon odyssey" --idea "night drive through a neon city" --duration 10 --out output\midnight-drive.mp4

# Storyboard plan mode
python studio\make_video.py --validate plans\example-midnight-drive.json
python studio\make_video.py --plan plans\example-midnight-drive.json --out output\midnight-drive-plan.mp4
```

Useful renderer flags:

| Flag | Meaning |
| --- | --- |
| `--quick` / `--plan FILE` | Compose from `--idea`, or render a storyboard JSON |
| `--style`, `--title`, `--subtitle`, `--idea`, `--duration` | Quick-mode inputs (duration 5–30 s, default 10) |
| `--width`, `--height`, `--fps` | Default 1280x720 @ 24 fps (fast preview: `--width 848 --height 480 --fps 16`) |
| `--music` / `--no-music` | Synthesized soundtrack is on by default |
| `--out`, `--poster`, `--no-poster` | Output MP4 / poster JPG |
| `--workers N` | Parallel render processes (default auto, up to 4; real mode uses 1) |
| `--dry-run`, `--validate`, `--schema`, `--styles`, `--doctor` | Inspect / check without rendering |
| `--ffmpeg PATH` | Override the bundled FFmpeg binary |
| `--real`, `--real-images N`, `--real-steps N`, `--real-model PATH` | Local SD stills + camera motion (see [Real-photo mode](#real-photo-mode-local-ai-stills--camera-motion)) |
| `--real-consistency {anchor,locked,varied}`, `--real-anchor-strength F` | Locked-keyframe / start-frame consistency (default `anchor`, `0.35`) |
| `--list-local-models` | List local SD models discovered (including Open-Higgsfield) |
| `--history`, `--history-query Q`, `--history-gallery` | Search run history / generate `output\history\gallery.html` |
| `--no-history`, `--history-dir DIR` | Disable history or choose its directory |

Styles: `synthwave`, `cosmic`, `automotive`, `noir`, `nature`, `tech`,
`minimal`, `daylight`.
Scenes (for plans): `title`, `horizon`, `space`, `tunnel`, `city`, `machine`,
`speed`, `waves`, `particles`, `outro`. Run `python studio\make_video.py --schema`
for the full plan JSON format.

## How it works

```
you ──► OpenCode TUI / `opencode run`
          │  agent: sonnet   model: local/sonnet-4b
          ▼
   llama-server (llama.cpp, 127.0.0.1:8080, alias sonnet-local, Qwen3-4B Q4_K_M)
          │  tool call: shell → python studio\make_video.py ...
          ▼
   Sonnet Studio renderer (Pillow + numpy + FFmpeg via imageio-ffmpeg)
          ▼
   output\<slug>.mp4 (H.264 + AAC)  +  output\<slug>.jpg poster
```

- `opencode.jsonc` declares the custom provider `local`
  (`@opencode/ai/providers/openai-compatible`, `baseURL http://127.0.0.1:8080/v1`)
  and the model `local/sonnet-4b` → `sonnet-local`, and sets `sonnet` as the
  default agent.
- `.opencode/agents/sonnet.md` is the director's system prompt + permissions.
  It denies `webfetch`, `websearch`, `subagent`, `skill`, `read`, `glob`, `grep`
  and `question`, and allows `edit`, `shell` and `execute`.
  - Denying `skill` is important: OpenCode otherwise injects the whole skills
    catalog (~78,000 characters) into the system prompt, which is far too slow
    to prefill on a CPU.
  - **Do not deny `execute`.** Counter-intuitively that makes the request
    bigger: the tools that normally live inside Code Mode (image/video/cloud
    namespaces) get attached as direct tool definitions, which pushes OpenCode's
    own token estimate over its auto-compaction threshold, so it tries to
    summarize the brand-new conversation before answering. Leaving `execute`
    allowed keeps the request at 4 tools (`edit`, `shell`, `write`, `execute`)
    and ~4,700 prompt tokens, and auto-compaction stays off.
  - Denying `read`/`glob`/`grep`/`question` just removes unused tool schemas
    (~5,000 characters) from every request.
- `warmup-local-llm.ps1` + `studio/warmup-request.json` pre-fill llama-server's
  prompt cache with the agent's system prompt + tool definitions, so the first
  user request only has to evaluate its own message.
- `.opencode/commands/clip.md` adds the `/clip <idea>` command.
- `studio/config.py` holds styles, scenes, plan validation/normalization, the
  timeline (0.45 s crossfades) and quick-mode shot composition.
- `studio/renderer.py` draws each frame (Pillow + numpy), animates text and
  captions, applies vignette/grain/fades and pipes raw RGB frames to FFmpeg.
- `studio/real_renderer.py` animates locked keyframes (Ken Burns + start/end
  frame easing + crossfades + color grade) for `--real` mode.
- `studio/imagegen.py` invokes `sd-cli.exe` for local still generation, including
  `-i`/`--strength` img2img start-frame references.
- `studio/oh_bridge.py` optionally discovers Open-Higgsfield's local `sd-cli`
  and model files (read-only; sonnet-studio works standalone).
- `studio/audio.py` synthesizes the style-specific stereo soundtrack (44.1 kHz WAV).
- `studio/history.py` stores/search every completed run in `output\history\`
  (JSONL index + per-run JSON + HTML gallery) with exact prompt/seed/frame roles.
- `studio/make_video.py` is the CLI; it renders frames in parallel with
  `ProcessPoolExecutor` (chunked, up to 4 workers) and streams them to FFmpeg.

Full API, schema, pipeline, and diagrams: [docs/TECHNICAL_REFERENCE.md](docs/TECHNICAL_REFERENCE.md) · [docs/UML.md](docs/UML.md).

### Project layout

```
sonnet-studio/
├── README.md                       overview and quick start
├── docs/
│   ├── UML.md                      Mermaid UML diagrams
│   └── TECHNICAL_REFERENCE.md      comprehensive technical reference
├── opencode.jsonc                  OpenCode project config (local provider + model)
├── .opencode/
│   ├── agents/sonnet.md            the "sonnet" director agent
│   └── commands/clip.md            /clip command
├── studio/
│   ├── config.py                   styles, scenes, plan schema, timeline
│   ├── renderer.py                 procedural frame renderer (10 scenes)
│   ├── real_renderer.py            Ken Burns + start/end frame renderer
│   ├── audio.py                    soundtrack synthesizer
│   ├── imagegen.py                 local sd-cli image generation
│   ├── oh_bridge.py                optional Open-Higgsfield discovery
│   ├── history.py                  searchable run library + HTML gallery
│   ├── make_video.py               renderer CLI
│   └── warmup-request.json         captured prompt+tool prefix for cache warmup
├── plans/example-midnight-drive.json
├── output/                         rendered MP4s, posters, _stills/, history/
├── start-local-llm.ps1             starts/health-checks llama-server
├── stop-local-llm.ps1              stops llama-server
├── warmup-local-llm.ps1            pre-fills the LLM prompt cache
└── run-sonnet.ps1                  starts LLM (+ warmup in TUI mode), launches OpenCode
```

## What is installed outside the project

| What | Where | Size |
| --- | --- | --- |
| llama.cpp CPU build b13547 (`llama-server.exe`, `llama-bench.exe`, DLLs) | `%LOCALAPPDATA%\sonnet-studio\llama.cpp\` | ~69 MB |
| `Qwen3-4B-Instruct-2507-Q4_K_M.gguf` | `%LOCALAPPDATA%\sonnet-studio\models\` | 2,382 MB (2,497,281,120 bytes) |
| llama-server logs | `%LOCALAPPDATA%\sonnet-studio\llama-server.out.log` / `.err.log` | — |

Already installed on this PC and used by the project: Python 3.14.3 with
Pillow 12.2.0, numpy 2.5.1, imageio-ffmpeg 0.8.2 (bundles FFmpeg 9.0.2), and
OpenCode v2.6.6.

### Re-downloading (fresh machine)

- **Model:** <https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF> → file
  `Qwen3-4B-Instruct-2507-Q4_K_M.gguf` → save to
  `%LOCALAPPDATA%\sonnet-studio\models\`.
- **llama.cpp:** <https://github.com/ggml-org/llama.cpp/releases> → Windows x64
  CPU build → extract so that `llama-server.exe` is at
  `%LOCALAPPDATA%\sonnet-studio\llama.cpp\llama-server.exe`.
- **OpenCode:** <https://opencode.ai> (v2).
- **Python packages:** `pip install pillow numpy imageio-ffmpeg`.

## Hardware notes & performance on this PC

- CPU: Intel Core i5-8365U, 4 cores / 8 threads (15 W). GPU: Intel UHD 620
  (no usable VRAM / no CUDA). RAM: 16 GB. Free disk: ~2–2.5 GB on `C:`.
- llama.cpp runs on the CPU only (`-t 6`, flash attention on, q8_0 KV cache,
  single slot, 32,768-token context). The server's working set is ~6.6 GB, so
  about 1.8 GB of physical RAM remains free while it runs — close heavy apps
  (browsers, games) before starting it.
- Measured on this PC:
  - LLM start: ~10–25 s.
  - Short bursts (llama-bench, 4 threads / f16 KV): ~23 tokens/s prompt, ~3.5
    tokens/s generation; 6 threads with q8_0 KV + flash attention: ~33
    tokens/s prompt, ~5 tokens/s generation.
  - Sustained run (end-to-end OpenCode test, 6-thread server): prompt
    processing ~13 tokens/s (5,849 tokens in 440 s); generation drops to
    ~1.4–1.8 tokens/s after a long prefill because the 15 W CPU throttles.
  - Whole one-shot run (`opencode run`, cold cache, first config): 671 s =
    485 s first model step (440 s prefill + 45 s tool-call generation) + 31 s
    render + 148 s final step (40 s for 321 new tokens + 108 s for 151 output
    tokens).
  - Warm-cache run (after `.\\warmup-local-llm.ps1`, shipped config with 4,736
    prompt tokens): 233 s total = 46 s first step (12.7 s for 37 new tokens +
    33 s for 67 generated) + 27 s render + 154 s final step (29 s for 308 new
    tokens + 125 s for 157 generated).
  - With a warm prompt cache the ~440 s prefill is skipped; the render itself
    is only ~30–75 s.
  - Render: ~0.45–0.8 s per 720p frame per process; a 6 s 720p/24 fps clip
    rendered in 31 s with 4 workers, an 8 s clip in 63 s.
- Low-memory options: `.\start-local-llm.ps1 -Context 16384` or `-Threads 4`.
  (Changing `-Port` requires updating `baseURL` in `opencode.jsonc`.)

## Verify the install

```powershell
python studio\make_video.py --doctor
python studio\make_video.py --list-local-models
python studio\make_video.py --validate plans\example-midnight-drive.json
python studio\make_video.py --history
python studio\make_video.py --history-gallery
.\start-local-llm.ps1
opencode models        # lists local/sonnet-4b among the available models
```

Step-by-step verification recipes (including shot framing correlation, exact
prompt/seed lookup, and gallery checks) are in
[docs/TECHNICAL_REFERENCE.md §18](docs/TECHNICAL_REFERENCE.md#18-verification-recipes).

## Troubleshooting

- **`opencode` keeps printing `retrying ... ECONNRESET` / connection refused:**
  llama-server is not running or was stopped. Run `.\start-local-llm.ps1`,
  check `http://127.0.0.1:8080/health`, and read
  `%LOCALAPPDATA%\sonnet-studio\llama-server.err.log`.
- **First response takes minutes:** expected on a 4-core CPU when the prompt
  cache is cold. Run `.\warmup-local-llm.ps1` (or launch the TUI with
  `.\run-sonnet.ps1`, which warms it in the background) and wait for the warmup
  to finish before sending the request. Tool steps after the first reply reuse
  the cached prefix and are quick.
- **OpenCode seems to "summarize the conversation" instead of making the clip
  (slow, text-only answer, DB row `compaction` with reason `auto`):** the prompt
  estimate exceeded OpenCode v2's auto-compaction threshold (16,768 tokens for
  our 32k context). Causes: the `skill` catalog or full tool catalog leaking
  into the request, a much larger agent prompt, extra MCP servers, or denying
  `execute` (which turns hidden namespace tools into direct definitions). Keep
  the permissions in `.opencode/agents/sonnet.md` as shipped; use `--title` to
  skip title generation if needed.
- **Regenerate the warmup template after editing the agent prompt/permissions:**
  start the server, capture one real request with a local logging proxy, and
  replace `studio\warmup-request.json` with `{"model": ..., "messages": [system,
  user "warm up"], "tools": [...from the request...], "stream": false,
  "max_completion_tokens": 1}`. Only the exact prefix matters; a mismatched
  template is harmless and simply reuses less.
- **Port 8080 already in use:** `.\stop-local-llm.ps1`, or start with
  `-Port 8081` and change `baseURL` in `opencode.jsonc` to match.
- **One-shot `opencode run` waits for permission:** add `--auto`.
- **Prompt got even bigger:** any global OpenCode plugin/MCP server in
  `~/.config/opencode/opencode.jsonc` (here: the Vercel plugin) adds text to the
  system prompt. The `sonnet` agent denies `skill` to keep the skills catalog
  out; extra plugins will slow the first token further.
- **PowerShell blocks the scripts:** run
  `powershell -ExecutionPolicy Bypass -File .\run-sonnet.ps1`.
- **Renderer errors:** run `python studio\make_video.py --doctor`; confirm
  `imageio-ffmpeg` is installed or pass `--ffmpeg <path-to-ffmpeg.exe>`.
- **Disk space:** outputs are written to `output\`; delete old MP4s when done.

## Limits & honest notes

- Output quality is stylized motion graphics (titles, neon suns, grids, orbits,
  waves, particles), not realistic AI video.
- The local 4B model is small. It is reliable for the one-shot quick command
  the agent prompt teaches; for complex storyboards (custom shots/captions) it
  may need a retry or a hand-edited plan JSON, validated with `--validate`.
- Everything stays on this machine: llama-server binds `127.0.0.1` only, the
  renderer makes no network calls, and the agent denies web tools, skills and
  subagents.
