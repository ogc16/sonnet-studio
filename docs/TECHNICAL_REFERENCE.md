# Sonnet Studio — Comprehensive Technical Reference

Version: local working tree (December 2026) · Platform: Windows · Python 3.14 · 100% local execution

> For visual architecture, see [UML Diagrams](UML.md). For the user-facing overview, see the [README](../README.md).

---

## Table of Contents

1. [Purpose and Scope](#1-purpose-and-scope)
2. [Architecture Overview](#2-architecture-overview)
3. [Module Reference](#3-module-reference)
4. [Runtime Dependencies and External Assets](#4-runtime-dependencies-and-external-assets)
5. [Environment Variables](#5-environment-variables)
6. [CLI Reference](#6-cli-reference)
7. [Plan JSON Schema and Validation](#7-plan-json-schema-and-validation)
8. [Timeline Mathematics](#8-timeline-mathematics)
9. [Procedural Rendering Pipeline](#9-procedural-rendering-pipeline)
10. [Audio Synthesis](#10-audio-synthesis)
11. [FFmpeg Encoding and Parallel Workers](#11-ffmpeg-encoding-and-parallel-workers)
12. [Real-Photo Mode and Shot Consistency](#12-real-photo-mode-and-shot-consistency)
13. [Open-Higgsfield Bridge](#13-open-higgsfield-bridge)
14. [Docker / Env Wiring (Open-Higgsfield ↔ Sonnet Studio)](#14-docker--env-wiring-open-higgsfield--sonnet-studio)
15. [History Library and Gallery](#15-history-library-and-gallery)
16. [OpenCode Agent and Local LLM Configuration](#16-opencode-agent-and-local-llm-configuration)
17. [Performance Characteristics](#17-performance-characteristics)
18. [Verification Recipes](#18-verification-recipes)
19. [Troubleshooting](#19-troubleshooting)
20. [Extension Guide](#20-extension-guide)

---

## 1. Purpose and Scope

Sonnet Studio turns a plain-language idea into a local MP4 clip using a local LLM as a *director* and a Python media pipeline as the *renderer*. There are two rendering modes:

| Mode | Flag | Mechanism | Output character |
| --- | --- | --- | --- |
| Procedural motion graphics | `--quick`, `--plan` | NumPy + Pillow procedural scenes, animated typography, synthesized stereo audio, H.264/AAC MP4 | Stylized motion graphics; seconds to render |
| Real-photo stills + camera motion | `--real` | Local `stable-diffusion.cpp` (`sd-cli.exe`) generates locked PNG keyframes; `RealRenderer` applies Ken Burns motion, start→end frame easing, crossfades, titles, audio | "AI photo-like" stills animated into a video; minutes per image on CPU |

There are no network calls from the renderer, no API keys, and no paid services. Open-Higgsfield integration is **read-only filesystem discovery** of local engines/models; sonnet-studio remains standalone if Open-Higgsfield is absent.

---

## 2. Architecture Overview

```text
User prompt
  │
  ▼
OpenCode v2 (opencode.jsonc → default_agent: sonnet, model: local/sonnet-4b)
  │  loopback OpenAI-compatible HTTP, 127.0.0.1:8080/v1
  ▼
llama-server.exe (Qwen3-4B-Instruct-2507 Q4_K_M GGUF, alias sonnet-local)
  │  shell tool → python studio\make_video.py ...
  ▼
studio/make_video.py (CLI orchestrator)
  ├── studio/config.py        plan normalization, validation, timeline, quick composition
  ├── studio/renderer.py      Renderer (10 procedural scenes, typography, polish)
  ├── studio/real_renderer.py RealRenderer (Ken Burns, start/end frame blend)
  ├── studio/imagegen.py      sd-cli subprocess invocation + discovery facade
  ├── studio/oh_bridge.py     optional Open-Higgsfield engine/model discovery
  ├── studio/audio.py         procedural 44.1 kHz stereo WAV synthesizer
  └── studio/history.py       searchable JSONL/JSON run library + HTML gallery
        │
        ├── sd-cli.exe       (real mode only; PNG keyframes)
        ├── FFmpeg           (raw RGB24 stdin + WAV → H.264/AAC MP4)
        └── output/          (MP4, poster JPG, _stills/, history/)
```

See [UML.md](UML.md) for class, component, sequence, state, ER, and deployment diagrams.

---

## 3. Module Reference

### 3.1 `studio/make_video.py` — CLI and orchestration

| Symbol | Signature / Role |
| --- | --- |
| `slugify(value)` | `re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:48] or "clip"` |
| `describe_plan(plan)` | Prints the `Plan: ...` summary and `Timeline: ...` shot ranges |
| `write_poster(poster_path, renderer, frame_idx=None)` | Saves `render_poster()` as JPEG (`quality=90`) or native format |
| `_init_worker(plan, renderer_cls)` | Spawns-worker initializer; stores `_WORKER_RENDERER` globally (Windows `spawn`) |
| `_render_chunk((start, end, tmp_dir))` | Renders frames `[start, end)` to `chunk_<start>_<end>.raw` |
| `_default_workers(frames)` | `1` if `frames < 16`, else `max(1, min(4, (os.cpu_count() or 2) // 2))` |
| `render_video(plan, out_path, poster_path, ffmpeg_exe, workers=0, renderer_cls=Renderer)` | Synthesizes audio, starts FFmpeg, streams frames (single process or `ProcessPoolExecutor`), writes poster, returns `{"out","poster","frames","duration","size_mb","seconds","workers"}` |
| `compose_real_plan(*, idea, style, title, subtitle, duration, width, height, fps, music, image_count)` | Builds the title + N `real` shots + outro plan with exact prompts, motions, captions, `_timeline` |
| `generate_real_images(plan, out_dir, *, ..., consistency="anchor", anchor_strength=0.35)` | Locked-keyframe generation, img2img start-frame chaining, start/end frame + `input_references` role assignment |
| `build_parser()` | `argparse` parser with mutually exclusive source group |
| `doctor()` | Checks `numpy`, `PIL`, `imageio_ffmpeg`, FFmpeg version, Open-Higgsfield integration, `sd-cli`, SD model |
| `main(argv=None)` | Dispatch, rendering, history write; returns process exit code |

Module-level constants: `REAL_STYLE_PROMPTS` (one style-specific photographic prompt suffix per style), `REAL_NEGATIVE` (`"text, watermark, logo, blurry, low quality, deformed, ugly, bad anatomy, extra fingers, cartoon, anime, illustration, painting"`).

### 3.2 `studio/config.py` — Plan schema and styles

| Symbol | Role |
| --- | --- |
| `STYLES` | `synthwave`, `cosmic`, `automotive`, `noir`, `nature`, `tech`, `minimal`, `daylight` |
| `THEMES` | Per-style `bg` (top/bottom hex), `primary`, `secondary`, `accent`, `ink`, `muted`, `shadow`, `title_font`, `light`, `ambient` |
| `SCENES` | `title`, `horizon`, `space`, `tunnel`, `city`, `machine`, `speed`, `waves`, `particles`, `outro` |
| `SCENE_HELP` | Human-readable description of every scene (printed by `--schema`) |
| `STYLE_QUICK_SCENES` | 4-shot default chain per style (always `title` → 2 feature scenes → `outro`) |
| `STYLE_TAGLINES` | Default subtitle per style |
| `MAX_SHOTS=6`, `MIN_SHOT=1.0`, `MAX_SHOT=6.0`, `MAX_TOTAL=30.0` | Validation bounds |
| `DEFAULT_WIDTH=1280`, `DEFAULT_HEIGHT=720`, `DEFAULT_FPS=24` | Defaults |
| `PlanError(ValueError)` | Validation error; CLI converts to exit code `2` |
| `normalize_plan(raw, base_dir=None)` | Validates and returns the canonical plan dict with `_timeline` |
| `build_timeline(shots, fps, crossfade=0.45)` | Computes `starts`, `total`, `frames`, `crossfade` |
| `compose_quick_plan(...)` | Generates a valid 4-shot plan from style + idea without an LLM |
| `plan_from_file(path)` | Reads UTF-8(-SIG) JSON, strips optional ```` ```json ```` fence, calls `normalize_plan` |
| `schema_help()` | Formats `--schema` output including example JSON, styles, scenes, rules, quick chains |

### 3.3 `studio/renderer.py` — Procedural frame renderer

`Renderer(plan)` precomputes coordinate meshes (`self.X`, `self.Y` at full resolution; `self._GX`, `self._GY` at `72 × round(72*aspect)` for radial glows), the vertical gradient `self._base_bg`, 5 float16 film-grain tiles, a vignette mask (`strength = 0.16` for `light` themes, `0.44` for dark), and font choices.

Key methods:

- `_scene_frame(index, local_t)`: computes `u = clamp01(local_t / duration)`, dynamically dispatches `getattr(self, f"_scene_{shot['scene']}")(shot, u, local_t, index)`, then `_apply_text()`.
- `_apply_text(frame, shot, u, idx)`: centers title / outro / particles text with tracking and an accent rule, or draws a lower-third caption with an accent bar; fades text with `min(smooth(u/0.16), smooth((1-u)/0.14))`, composites with glow `7.0` for dark themes or blurred shadow for light themes.
- `render_frame(frame_idx)`: `t = frame_idx / fps`, finds active shot, performs 0.45 s crossfade with previous shot using `smooth(local_t / xf)`, multiplies by `_vignette`, adds `_grain[frame_idx % 5] * 2.1`, applies 0.35 s fade-in and 0.55 s fade-out, clips to `uint8` RGB.
- `render_poster(frame_idx=None)`: defaults to `int(frames * 0.45)`.

Scene renderers: `_scene_title`, `_scene_outro`, `_scene_horizon`, `_scene_space`, `_scene_tunnel`, `_scene_city`, `_scene_machine`, `_scene_speed`, `_scene_waves`, `_scene_particles`. Shared helpers: `rgb`, `mix`, `clamp01`, `smooth`, `ease_out`, `rgba`, `_font`, `_base`, `_layer`, `_radial`, `_composite`, `_ambient`, `_bokeh`, `_roi`, `_moon`, `_gear_points`, `_draw_gear`, `_fit_font`, `_tracked_width`, `_draw_tracked`.

### 3.4 `studio/real_renderer.py` — Ken Burns and start/end frame renderer

`RealRenderer(plan)` preloads `self.images` (from `shot["start_frame"]` or `shot["image"]`) and `self.end_images` (from `shot["end_frame"]` when different from start). Missing/corrupt files fall back to a themed vertical gradient via `_bg_for()`. It precomputes a vignette mask (`0.35..1.0` range) and 6 reusable grain frames.

- `_ken_burns(img, t, motion, zoom=1.12)`: cover-crop and pan/zoom according to `motion` (`zoom_in`, `zoom_out`, `pan_left`, `pan_right`, `pan_up`, `pan_down`).
- `render_frame(frame_idx)`:
  - `title` / `outro`: `_ken_burns(..., progress*0.35, "zoom_in", zoom=1.06)` + `_draw_title_card()`.
  - `real`: `_ken_burns(base_img, progress, motion, zoom=1.13)`; during the last 35% (`progress > 0.65`) blends toward the next locked keyframe with `tail = _smooth((progress - 0.65)/0.35) * 0.75` so the shot arrives at the next shot's `start_frame`; then `_draw_caption()`.
  - 0.45 s crossfade with the previous shot (recomputing its tail blend too), 0.6 s fade-in/out, and `_apply_grade()`.
- `render_poster(frame_idx=None)`: defaults to `min(int(fps * 1.2), frames - 1)`.

### 3.5 `studio/imagegen.py` — Local diffusion facade

- `find_sd_cli(explicit=None)`, `find_sd_model(explicit=None)`: delegate to `oh_bridge` first, keep backward-compatible fallback paths.
- `sd_doctor()`: returns `{"sd_cli", "sd_model", "ready", "open_higgsfield", "image_models_found"}`.
- `generate_image(*, prompt, negative="", out_path, width=512, height=512, steps=16, cfg=7.0, seed=42, sampling="euler_a", threads=0, sd_cli=None, sd_model=None, timeout=1200, extra_args=None, init_image=None, strength=None, control_image=None, control_strength=None) -> Path`: builds the `sd-cli` command, runs it with `subprocess.run(..., capture stdout+stderr, text=True, timeout=timeout)`, and raises `RuntimeError` with the last 2,000 characters of output on non-zero exit or missing file.

Command built:

```text
sd-cli -m <model> -p <prompt> -n <negative> -W <width> -H <height>
       --steps <steps> --cfg-scale <cfg> -s <seed> --sampling-method <sampling>
       -o <out_path>
       [-t <threads>]
       [-i <init_image> [--strength <strength>]]
       [--control-image <control_image> [--control-strength <control_strength>]]
       [<extra_args...>]
```

### 3.6 `studio/oh_bridge.py` — Open-Higgsfield discovery

See [Section 13](#13-open-higgsfield-bridge).

### 3.7 `studio/audio.py` — Procedural soundtrack

See [Section 10](#10-audio-synthesis).

### 3.8 `studio/history.py` — Searchable run library

See [Section 15](#15-history-library-and-gallery).

---

## 4. Runtime Dependencies and External Assets

Installed on this machine:

| Component | Location | Notes |
| --- | --- | --- |
| Python 3.14.3 + `pillow` 12.2.0, `numpy` 2.5.1, `imageio-ffmpeg` 0.8.2 | System Python `C:\Python314` | `imageio-ffmpeg` bundles FFmpeg 9.0.2; override with `--ffmpeg` |
| llama.cpp CPU build b13547 (`llama-server.exe`, `llama-bench.exe`, DLLs) | `%LOCALAPPDATA%\sonnet-studio\llama.cpp\` | ~69 MB |
| `Qwen3-4B-Instruct-2507-Q4_K_M.gguf` | `%LOCALAPPDATA%\sonnet-studio\models\` | 2,382 MB; served as alias `sonnet-local` |
| OpenCode v2.6.6 | Global install | Configured by `opencode.jsonc` |
| `sd-cli.exe` (stable-diffusion.cpp CPU) | `%LOCALAPPDATA%\sonnet-studio\sd.cpp\` | Also discoverable from Open-Higgsfield `engine-prebuilt/` |
| `stable-diffusion-v1-5-pruned-emaonly-Q4_0.gguf` | `%LOCALAPPDATA%\sonnet-studio\models-sd\` | ~1,494 MB; optional, required only for `--real` |
| llama-server logs | `%LOCALAPPDATA%\sonnet-studio\llama-server.out.log` / `.err.log` | Diagnostics |
| Optional sibling project | `C:\Users\user\OneDrive\Desktop\pr\Open-Higgsfield` | Detected via `localgen/__init__.py`; never modified |

Hardware: Intel Core i5-8365U (4 cores / 8 threads, 15 W), Intel UHD 620 (no CUDA), 16 GB RAM, ~2–2.5 GB free on `C:`.

---

## 5. Environment Variables

| Variable | Reader | Purpose |
| --- | --- | --- |
| `LOCALAPPDATA` | `oh_bridge`, `imagegen` | Base for `%LOCALAPPDATA%\sonnet-studio\{llama.cpp,models,sd.cpp,models-sd}` |
| `OPEN_HIGGSFIELD_DIR` | `oh_bridge.find_open_higgsfield` | Explicit Open-Higgsfield root |
| `OH_DIR` | `oh_bridge.find_open_higgsfield` | Alias for `OPEN_HIGGSFIELD_DIR` |
| `SONNET_SD_CLI`, `SD_CLI` | `oh_bridge.find_sd_cli` | Explicit `sd-cli` path precedes auto-discovery |
| `SONNET_SD_MODEL`, `SD_MODEL` | `oh_bridge.find_sd_model` | Explicit GGUF/safetensors path |
| `MODELS_DIR` | `oh_bridge._model_dirs` | Additional model search directory |

CLI flags (`--real-sd-cli`, `--real-model`, `--ffmpeg`) always take precedence over environment variables.

---

## 6. CLI Reference

Invocation: `python studio\make_video.py [OPTIONS]`

Exit codes: `0` success / info, `1` `RENDER_ERROR` (or `--doctor` NOT READY), `2` `PLAN_ERROR`.

### 6.1 Mutually exclusive source / inspection flags

| Flag | Effect |
| --- | --- |
| `--plan FILE` | Load and normalize a storyboard plan JSON; `renderer_cls = Renderer` |
| `--quick` | Compose 4-shot plan from `--idea`/`--style`; `renderer_cls = Renderer` |
| `--real` | Compose title + N real shots + outro; `renderer_cls = RealRenderer`; generates locked keyframes before rendering |
| `--schema` | Print plan JSON format, rules, styles, scenes, quick chains; exit |
| `--styles` | List styles and scenes; exit |
| `--validate PLAN` | Validate a plan JSON and print its timeline; exit |
| `--doctor` | Toolchain / Open-Higgsfield / sd.cpp diagnostics |
| `--history` | List/search completed runs (newest first) |
| `--history-gallery` | Write `output\history\gallery.html` and exit |
| `--list-local-models` | Print Open-Higgsfield path and discovered local image models with sizes |

### 6.2 Common options

| Flag | Default | Meaning |
| --- | --- | --- |
| `--idea` | `""` | One-line visual idea (quick/real mode) |
| `--style` | `synthwave` | One of `STYLES` |
| `--title`, `--subtitle` | auto | Title/outro card text |
| `--duration` | `10.0` | Target duration in seconds, 5–30 (quick/real) |
| `--width`, `--height` | `1280`, `720` | Multiple of 16; `640..1920` × `360..1080` |
| `--fps` | `24` | 12–30 |
| `--music` / `--no-music` | on | Synthesized soundtrack; `--no-music` silences even `--plan` |
| `--out` | `output\<slug>.mp4` | Output MP4 (`.mp4` forced) |
| `--poster`, `--no-poster` | `<out>.jpg` | Poster image path or disable |
| `--dry-run` | off | Build and print plan JSON without rendering |
| `--workers N` | `0` (auto ≤4) | `ProcessPoolExecutor` workers; `1` if `<16` frames; forced `1` in `--real` |
| `--ffmpeg PATH` | `imageio_ffmpeg` | Override FFmpeg binary |

### 6.3 Real-mode options

| Flag | Default | Meaning |
| --- | --- | --- |
| `--real-model` | auto | GGUF/safetensors model path |
| `--real-sd-cli` | auto | `sd-cli.exe` path |
| `--real-steps` | `16` | Diffusion steps per keyframe (lower = faster) |
| `--real-cfg` | `7.0` | CFG scale |
| `--real-seed` | `42` | Base seed; shots otherwise derive `seed + 101*(i-1)` |
| `--real-width`, `--real-height` | `512`, `512` | Generated keyframe dimensions |
| `--real-images` | `3` | Number of `real` shots / locked keyframes (clamped 2–6) |
| `--real-negative` | `REAL_NEGATIVE` | Negative prompt |
| `--real-threads` | `0` | `-t` threads passed to `sd-cli` (0 = auto) |
| `--real-prompt-prefix` | `""` | Prepended to every `real` shot prompt as `<prefix>, <prompt>` |
| `--real-consistency` | `anchor` | `anchor` \| `locked` \| `varied` (see [Section 12](#12-real-photo-mode-and-shot-consistency)) |
| `--real-anchor-strength` | `0.35` | `--strength` for img2img chaining (recommended 0.1–0.9) |

### 6.4 History options

| Flag | Default | Meaning |
| --- | --- | --- |
| `--history-dir` | `output\history` | Directory for JSON/JSONL/gallery |
| `--no-history` | off | Suppress history record for this run |
| `--history-query` | `""` | Multi-word AND filter for `--history` / `--history-gallery` |
| `--history-limit` | `10` | Max rows printed (`60` recommended for gallery) |

---

## 7. Plan JSON Schema and Validation

Run `python studio\make_video.py --schema` for the canonical example. See `plans/example-midnight-drive.json` for a checked-in plan.

```json
{
  "title": "MIDNIGHT DRIVE",
  "subtitle": "A neon odyssey",
  "style": "synthwave",
  "width": 1280,
  "height": 720,
  "fps": 24,
  "music": true,
  "shots": [
    {"scene": "title", "text": "MIDNIGHT DRIVE", "subtitle": "A neon odyssey", "duration": 2.5},
    {"scene": "horizon", "text": "CHASE THE LIGHT", "duration": 3.5},
    {"scene": "speed", "subtitle": "NO SPEED LIMIT", "duration": 3.5},
    {"scene": "outro", "text": "SONNET STUDIO", "subtitle": "MADE LOCALLY", "duration": 2.0}
  ]
}
```

### 7.1 Top-level fields

| Field | Type | Constraint / Default |
| --- | --- | --- |
| `title` | string | Whitespace collapsed, ≤60 chars, defaults to `"UNTITLED"` |
| `subtitle` | string | Whitespace collapsed, ≤90 chars, defaults to `""` |
| `style` | string | Must be in `STYLES`; default `"synthwave"` |
| `width` | number→int | `640..1920`, multiple of 16; default `1280` |
| `height` | number→int | `360..1080`, multiple of 16; default `720` |
| `fps` | number→int | `12..30`; default `24` |
| `music` | bool | Default `true` |
| `shots` | array | Non-empty, ≤`MAX_SHOTS` (6) |

### 7.2 Shot fields

| Field | Type | Constraint / Default |
| --- | --- | --- |
| `scene` / `type` | string | Must be in `SCENES` (case-insensitive); `scene` wins if both present |
| `duration` | number | Clamped to `[MIN_SHOT, MAX_SHOT]` = `[1.0, 6.0]`; default `3.0` |
| `text` | string/number | Whitespace collapsed, ≤64 chars; default `""` |
| `subtitle` | string/number | Whitespace collapsed, ≤110 chars; default `""` |

Non-string `text`/`subtitle` raises `PlanError("text/subtitle must be strings")`; booleans are rejected for numeric fields; `bool` is accepted for `music`. `plan_from_file()` tolerates a Markdown fenced JSON block.

### 7.3 Scene catalog

| Scene | Description | Text placement |
| --- | --- | --- |
| `title` | Opening title card over themed animated background | Centered |
| `horizon` | Retro sun, neon perspective grid, mountain skyline | Lower third |
| `space` | Starfield, nebula glow, shaded ringed planet | Lower third |
| `tunnel` | Rotating geometric light rings rushing toward camera | Lower third |
| `city` | Parallax skyline with lit windows, moon, rain | Lower third |
| `machine` | Glowing rotating gears and HUD rings | Lower third |
| `speed` | Light trails, perspective road, sweeping speedometer | Lower third |
| `waves` | Layered glowing sine-wave ridges under moon/sun | Lower third |
| `particles` | Floating bokeh particles and orbit rings; good for a quote | Centered |
| `outro` | Closing logo lockup with title and tagline | Centered |

### 7.4 Style catalog

| Style | Quick-mode chain | Tagline |
| --- | --- | --- |
| `synthwave` | title → horizon → speed → outro | A NEON DREAM IN MOTION |
| `cosmic` | title → space → particles → outro | BEYOND THE KNOWN |
| `automotive` | title → speed → machine → outro | BUILT FOR THE OPEN ROAD |
| `noir` | title → city → particles → outro | EVERY SHADOW TELLS A STORY |
| `nature` | title → waves → particles → outro | WHERE THE WILD BREATHES |
| `tech` | title → tunnel → machine → outro | THE FUTURE, RENDERED LOCALLY |
| `minimal` | title → particles → tunnel → outro | LESS NOISE. MORE SIGNAL. |
| `daylight` | title → waves → particles → outro | A BRIGHTER POINT OF VIEW |

---

## 8. Timeline Mathematics

`config.build_timeline(shots, fps, crossfade=0.45)` overlaps adjacent shots by `crossfade` seconds:

```text
starts[0] = 0
starts[i] = starts[i-1] + duration[i-1] - crossfade      (i ≥ 1)
total     = starts[n-1] + duration[n-1]
frames    = max(1, round(total * fps))
```

Example with durations `[2.5, 3.5, 3.5, 2.0]`, `crossfade=0.45`, `fps=24`:

| Shot | `starts[i]` | Visible end `starts[i] + duration[i]` | Overlap |
| --- | --- | --- | --- |
| 0 `title` | `0.00` | `2.50` | — |
| 1 `horizon` | `2.05` | `5.55` | `2.05–2.50` |
| 2 `speed` | `5.10` | `8.60` | `5.10–5.55` |
| 3 `outro` | `8.15` | `10.15` | `8.15–8.60` |

`total = 10.15 s`, `frames = round(10.15 × 24) = 244`. `normalize_plan()` rejects `total > MAX_TOTAL (30 s)`.

**Quick-mode timing** (`compose_quick_plan`): title and outro each receive `duration*0.20 + 0.45` clamped to `[2.0, 5.0]`; the two feature scenes split `duration + 3*0.45 - title_d - outro_d`, capped at `MAX_SHOT`. Normalization then clamps to `[1.0, 6.0]` and recomputes `_timeline`.

**Real-mode timing** (`compose_real_plan`): `title_d = outro_d = clamp(total*0.22, 1.8, 3.0)`; `middle = max(1.5, total - title_d - outro_d + 0.9)`; each of the `image_count` real shots gets `middle / image_count`. `duration` is clamped to `[5, 30]` and `image_count` to `[2, 6]`.

Per-frame, the active shot index is the last shot with `starts[i] <= t + 1e-6`; `local_t = t - starts[i]`, `u = clamp01(local_t / duration)`.

---

## 9. Procedural Rendering Pipeline

For each frame `i`:

1. `t = i / fps`; locate active shot `k` from `_timeline.starts`.
2. Call `_scene_frame(k, local_t)` → `_scene_<scene>(shot, u, local_t, k)` → `_apply_text(...)`.
3. If `k > 0` and `local_t < 0.45`, blend `a*(1-w) + b*w` where `w = smooth(local_t / 0.45)` and `a` is `_scene_frame(k-1, t - starts[k-1])`.
4. Apply vignette (`0.16` light / `0.44` dark themes), add film grain `_grain[i % 5] * 2.1`.
5. Apply global fade (`smooth(t/0.35)` in, `smooth((total-t)/0.55)` out).
6. Clip to `uint8` RGB24 array of shape `(H, W, 3)`.

Easing helpers: `clamp01(x) = min(1, max(0, x))`, `smooth(x) = x*x*(3-2*x)`, `ease_out(x) = 1 - (1-x)**3`, `mix(a,b,t) = a + (b-a)*t`.

`_apply_text` details: `title`/`outro`/`particles` center text with tracked uppercase letters and an accent line; other scenes render a lower-third caption with an animated vertical accent bar. Text alpha `min(smooth(u/0.16), smooth((1-u)/0.14) if u > 0.86 else 1)`; dark themes use `_composite(..., glow=7.0, glow_gain=0.32)`, light themes use a blurred shadow pass.

---

## 10. Audio Synthesis

`audio.make_soundtrack(path, duration, style="synthwave", seed=0) -> Path` writes a 16-bit stereo PCM WAV at `SR = 44100` Hz with NumPy only (no samples/assets).

Each style in `AUDIO_PRESETS` defines `bpm`, MIDI `root`, `scale`, four chord voicings (semitone offsets), arpeggio step/pattern/octave, pad/arp/bass gains, brightness, decay, kick beats, hat gain, echo, and pad cutoff. `midi_hz(note) = 440 * 2**((note - 69)/12)`.

Synthesis passes per bar: detuned filtered pad notes (`_pad_note`), arpeggiated plucks (`_pluck`), bass (`_bass_note`), kick (`_kick`), hi-hat (`_hat`), and stereo echo. Random generator: `np.random.default_rng(2026 + seed)` where `seed = sum(ord(c) for c in plan["title"])` in `render_video`, making the soundtrack deterministic for a given title.

---

## 11. FFmpeg Encoding and Parallel Workers

`render_video()` resolves FFmpeg via `args.ffmpeg or imageio_ffmpeg.get_ffmpeg_exe()` and launches:

```text
ffmpeg -y -hide_banner -loglevel error
  -f rawvideo -pix_fmt rgb24 -s <W>x<H> -r <fps> -i -
  [-i <tmp>/music.wav]
  -map 0:v:0 [-map 1:a:0]
  -c:v libx264 -preset medium -crf 18 -pix_fmt yuv420p -profile:v high -movflags +faststart
  [-c:a aac -b:a 160k -shortest]
  <out_path>
```

Frame delivery strategies:

- `workers == 1` (or real mode): instantiate `renderer_cls(plan)` in the main process, call `render_frame(i)` and write `.tobytes()` directly to `proc.stdin`.
- `workers > 1`: create `ProcessPoolExecutor(max_workers=workers, initializer=_init_worker, initargs=(plan, renderer_cls))`; tasks are contiguous frame chunks of `4` frames (`2` when `frames < 48`). Each worker writes `chunk_<start>_<end>.raw` in a `tempfile.TemporaryDirectory`; the parent reads 1 MiB blocks, feeds FFmpeg, and deletes each chunk. Progress prints at 25% quartiles.

`_default_workers(frames) = 1 if frames < 16 else max(1, min(4, (os.cpu_count() or 2)//2))`. `--workers` overrides up to `frames`.

Poster: `poster_idx = min(frames - 1, max(0, int(frames * 0.42)))`, rendered by a fresh `renderer_cls(plan)` and saved via `write_poster` (JPEG quality 90).

---

## 12. Real-Photo Mode and Shot Consistency

### 12.1 Plan composition

`compose_real_plan()` builds `title` → `image_count` × `real` → `outro`. Each real shot's prompt is:

```text
<idea>, <REAL_STYLE_PROMPTS[style]>, <framing variation>
```

Framing variations (cycled): `wide establishing shot`, `medium cinematic shot, depth of field`, `dramatic close detail shot, cinematic lighting`, `atmospheric wide shot, epic composition`, `cinematic angle, rich detail`, `final dramatic shot, beautiful composition`. `--real-prompt-prefix` prepends `<prefix>, ` to each. Motions cycle `zoom_in`, `pan_right`, `pan_left`, `zoom_out`, `pan_up`, `pan_down`; the second real shot carries `subtitle` as its caption.

### 12.2 Locked-keyframe generation

`generate_real_images(plan, out_dir, ...)` writes keyframes to `<out_path.parent>/_stills/<slugify(plan.title)>/<slugify(plan.title)>_real_0i.png`, where `i` is 1-based over `real` shots. For each shot:

| Consistency | Seed | Start-frame reference to `sd-cli` |
| --- | --- | --- |
| `anchor` (default) | `base_seed + 101*(i-1)` | For `i > 1`: `-i <previous keyframe> --strength <anchor_strength>` |
| `locked` | `base_seed` for all shots | For `i > 1`: `-i <previous keyframe> --strength <anchor_strength>` |
| `varied` | `base_seed + 101*(i-1)` | None (independent text-to-image) |

Each shot records exact `seed`, `prompt`, `negative_prompt`, `keyframe`, `consistency`, `image`, and `_meta` on the plan (`consistency`, `anchor_strength`, `base_seed`).

### 12.3 Open-Higgsfield frame roles

After all keyframes exist, the chain is finalized so adjacent shots share framing exactly:

| Field | Value for real shot `i` |
| --- | --- |
| `keyframe` / `image` / `start_frame` | `keyframes[i]` (this shot's locked keyframe) |
| `end_frame` | `keyframes[i+1]` (or `keyframes[i]` for the last shot) |
| `start_image_url` | `Path(keyframes[i]).resolve().as_uri()` (`file://`) |
| `end_image_url` | `Path(end_frame).resolve().as_uri()` (`file://`) |
| `anchor_frame` | `keyframes[0]` |
| `previous_frame` | `keyframes[i-1]` or `None` |
| `next_start_frame` | `keyframes[i+1]` or `None` |
| `reference_role` | `"anchor"` for shot 1 / `"start_frame"` when img2img chained |
| `input_references` | List of `{"type": "image_url", "role": ..., "image_url": {"url": file://...}}` with roles `start_frame_reference` (previous keyframe, if any), `locked_keyframe`, and `end_frame` (next keyframe, if different) |

Invariant: **shot `i` `end_frame` == shot `i+1` `start_frame`**, and shot `i+1`'s `start_frame_reference` equals shot `i`'s `start_image_url`. `title` / `outro` shots reuse the first/last keyframe as their background with roles `title_bg_from_anchor` / `outro_bg_from_last`.

### 12.4 RealRenderer motion and transitions

`RealRenderer` starts from `start_frame` with Ken Burns motion (`zoom=1.13`), then during `progress ∈ [0.65, 1.0]` blends toward `end_frame` up to weight `0.75`, so the 0.45 s crossfade lands on the next shot's exact `start_frame`. Global fade in/out is 0.6 s, followed by `_apply_grade` (vignette, grain, color grade). Real mode forces `--workers 1` because image generation is already complete and Ken Burns blending is light.

### 12.5 Verified consistency measurements

On a test 2-image `--real --real-consistency anchor --real-anchor-strength 0.35` render at 256×256 (`--real-steps 2`, seeds 42 / 143):

- Grayscale layout correlation between keyframes: **0.993**
- Color histogram correlation: **0.979**
- Mean RGB: `[99.2, 73.0, 93.7]` vs `[102.6, 70.1, 96.9]`
- `shot1.end_frame == shot2.start_frame`: `true`
- `shot2.input_references[0].image_url.url == shot1.start_image_url`: `true`

---

## 13. Open-Higgsfield Bridge

`oh_bridge.py` is optional and read-only. It is never imported by `config.py`, `renderer.py`, `audio.py`, or the procedural path; `--real`/`--doctor`/`--list-local-models` use it for discovery.

### 13.1 Detection

`find_open_higgsfield()` checks, in order: explicit argument → `OPEN_HIGGSFIELD_DIR` → `OH_DIR` → `C:\Users\user\OneDrive\Desktop\pr\Open-Higgsfield` → `<cwd>\Open-Higgsfield` → `<cwd>\..\Open-Higgsfield`. A directory qualifies only if `localgen/__init__.py` exists.

### 13.2 Engine discovery precedence (`find_sd_cli`)

1. `explicit` / `--real-sd-cli`
2. `SONNET_SD_CLI`, `SD_CLI`
3. `%LOCALAPPDATA%\sonnet-studio\sd.cpp\sd-cli.exe`, `sd.exe`
4. `<OH>\engine-prebuilt\sd-cli.exe` / `sd-cli`, `<OH>\engine\build\bin\sd-cli.exe` / `sd-cli`
5. `shutil.which("sd-cli")`, `shutil.which("sd-cli.exe")`, `shutil.which("sd")`

### 13.3 Model discovery (`find_sd_model`, `list_local_image_models`)

Search directories (`_model_dirs`), de-duplicated case-insensitively: `MODELS_DIR`, `%LOCALAPPDATA%\sonnet-studio\models-sd`, `<OH>\models`, `<OH>\models\shared`.

Preferred names: `stable-diffusion-v1-5-pruned-emaonly-Q4_0.gguf`, `...Q4_1.gguf`, `sd_turbo.safetensors`, `sd-v1-5.safetensors`, `DreamShaper_8_pruned.safetensors`, `Realistic_Vision_V5.1_fp16-no-ema.safetensors`. Fallback globs: `*.gguf`, `*.safetensors`, `*/*.gguf`, `*/*.safetensors`. Files must be `> 50 MB`. `list_local_image_models()` returns `{"name", "path", "size_mb"}` sorted by descending size. `describe_integration()` returns `{"open_higgsfield", "sd_cli", "sd_model", "ffmpeg", "image_models_found", "image_models"}`.

### 13.4 Diagnostics

```powershell
python studio\make_video.py --doctor
python studio\make_video.py --list-local-models
```

`--doctor` checks `numpy`, `PIL`, `imageio_ffmpeg`, runs `ffmpeg -version`, then prints Open-Higgsfield and photoreal-mode readiness. Missing `sd-cli`/model marks photoreal mode unavailable but procedural mode still works.

---

## 14. Docker / Env Wiring (Open-Higgsfield ↔ Sonnet Studio)

Open-Higgsfield's local catalog registers `local/sonnet-studio` (provider **"Sonnet Studio"**, slug `local/sonnet-studio`, `kind: image`, `modes: ["text_to_image"]`) and routes it through `localgen/sonnet_adapter.py` to an external HTTP backend configured by `SONNET_STUDIO_URL`. Because Docker containers cannot reach the Windows host as `localhost`, the compose file maps `host.docker.internal` to the host gateway.

### 14.1 `.env.example` (Open-Higgsfield root)

```dotenv
# All optional. Without a key here, the app asks for it in the browser.
VIDEOROUTER_API_KEY=
VIDEOROUTER_BASE_URL=https://videorouter.sh
PORT=8787
HOST=127.0.0.1
DATA_DIR=./data
MODELS_DIR=./models
# The video engine program, if it is not in ./engine (see README)
# SD_CLI=/path/to/sd-cli
# Sonnet Studio backend (enables the local/sonnet-studio model)
# SONNET_STUDIO_URL=http://host.docker.internal:PORT
# SONNET_STUDIO_API_KEY=
```

| Variable | Default | Role |
| --- | --- | --- |
| `SONNET_STUDIO_URL` | unset | Base URL of a running Sonnet Studio server on the host; non-empty value enables `local/sonnet-studio` in the local catalog (`sonnet_adapter.is_set()`) |
| `SONNET_STUDIO_API_KEY` | unset | Optional bearer token; sent as `Authorization: Bearer <key>` if non-empty |
| `PORT`, `HOST` | `8787`, `127.0.0.1` | Compose publishes `127.0.0.1:8787:8787` (loopback only) |
| `DATA_DIR`, `MODELS_DIR` | `./data`, `./models` | Library/history and local weights inside the container (`./data:/data`) |

Uncomment `SONNET_STUDIO_URL` in `.env` (copy of `.env.example`) or export it in the shell before `docker compose up`; leaving it commented keeps sonnet-studio disabled while all other Open-Higgsfield models work as before.

### 14.2 `docker-compose.yml` (Open-Higgsfield root)

```yaml
services:
  open-higgsfield:
    build:
      context: .
      target: local
    image: ghcr.io/synvia-corp/open-higgsfield:latest
    ports:
      - "127.0.0.1:8787:8787"
    volumes:
      - ./data:/data
    environment:
      # Point this at your running Sonnet Studio server to enable the local/sonnet-studio model.
      - SONNET_STUDIO_URL=${SONNET_STUDIO_URL:-}
      - SONNET_STUDIO_API_KEY=${SONNET_STUDIO_API_KEY:-}
    extra_hosts:
      - "host.docker.internal:host-gateway"
    restart: unless-stopped
```

`${VAR:-}` passes the host shell/.env value into the container (empty string when unset). `host.docker.internal:host-gateway` resolves to the Windows host from inside the container; use that hostname instead of `localhost` or `127.0.0.1`.

### 14.3 How to see and use it in Docker

1. Set the backend URL (host-run Sonnet Studio example; replace `<PORT>` with the port your Sonnet Studio server listens on):

   ```powershell
   $env:SONNET_STUDIO_URL="http://host.docker.internal:<PORT>"
   # optional
   $env:SONNET_STUDIO_API_KEY="..."
   ```

   Equivalent in `.env` (for `docker compose` to read automatically):

   ```dotenv
   SONNET_STUDIO_URL=http://host.docker.internal:<PORT>
   SONNET_STUDIO_API_KEY=
   ```

2. Build and run:

   ```powershell
   docker compose up --build -d
   ```

3. Open `http://localhost:8787` (compose binds `127.0.0.1` only).

4. In the image creation UI, open the model picker (image catalog). **sonnet-studio** (provider "Sonnet Studio", slug `local/sonnet-studio`) is listed; when `SONNET_STUDIO_URL` is set it is marked ready (`installed`/`ready` are true in `localgen.status()`), otherwise selecting it returns `Set SONNET_STUDIO_URL to use Sonnet Studio.` (HTTP 400).

5. Generate an image with `local/sonnet-studio`. The adapter posts to `<SONNET_STUDIO_URL>/v1/images/generations`, downloads the returned image (`b64_json` or `url`), and Open Higgsfield saves the result into its normal library/history with prompt/seed metadata — the same app path as other generations.

> **Host-side requirement:** `sonnet-studio` itself is a local CLI pipeline (`studio/make_video.py` + `studio/history.py`); it does not ship an HTTP server. The Docker wiring becomes functional when a Sonnet Studio-compatible HTTP server is running on the host at `SONNET_STUDIO_URL` and exposing `/v1/images/generations` (and optionally `/v1/video/generations`). The contract is defined by `Open-Higgsfield/localgen/sonnet_adapter.py`; see [Section 14.4](#144-adapter-http-contract). When no such server is running, the catalog still lists `local/sonnet-studio` but generation fails with `Could not reach Sonnet Studio at ...` (HTTP 502).

### 14.4 Adapter HTTP contract

`localgen/sonnet_adapter.generate_image()` sends `POST <SONNET_STUDIO_URL>/v1/images/generations` with `Content-Type: application/json`, optional `Authorization: Bearer <SONNET_STUDIO_API_KEY>`, and a 300 s timeout (15 s connect). Request payload:

```json
{
  "prompt": "...",
  "model": "sonnet-studio",
  "n": 1,
  "aspect_ratio": "1:1",
  "seed": 42,
  "camera": null,
  "lens": null,
  "style": null,
  "negative_prompt": null,
  "input_references": null
}
```

`n` is clamped to `1..4`; `camera`, `lens`, `style`, `negative_prompt`, and `input_references` are forwarded only when present. Responses accept `{"data": [{"b64_json": ...} | {"url": ...}]}`, `{"images": [...]}`, or a single top-level `b64_json`/`url` object. `generate_video()` posts to `/v1/video/generations` with `prompt`, `model: "sonnet-studio"`, `aspect_ratio`, `seed`, optional `start_image` (data URL from `--ref`/job image), `camera`, `lens`, `style`, `duration_secs`, and expects `b64_json` or a downloadable `url`.

The `input_references` roles match the locked-keyframe roles produced by `generate_real_images()` (`start_frame_reference`, `locked_keyframe`, `end_frame`), with `image_url` objects (`file://` URIs).

### 14.5 MCP / CLI check (against the running app)

Run from the `Open-Higgsfield` directory with the app running and `SONNET_STUDIO_URL` set:

```powershell
python oh.py models --kind image --search sonnet
# local/sonnet-studio   Configured via SONNET_STUDIO_URL   text_to_image

python oh.py image "test prompt" --model local/sonnet-studio
# or call the MCP generate_image tool with model="local/sonnet-studio"
```

`oh.py models --kind image --search sonnet` lists the catalog entry even when the backend is not configured (price column reads `Configured via SONNET_STUDIO_URL`); actually generating an image verifies that the container can reach the host server and that `/v1/images/generations` responds. Inside the container, verify DNS/host gateway with `docker compose exec open-higgsfield sh -c "echo $SONNET_STUDIO_URL"` (values are visible; secrets are not printed here).

For diagram views of this path, see [UML.md §2 and §12](UML.md#2-deployment-view).

## 15. History Library and Gallery

Every completed render (unless `--no-history`) is archived in `output\history\` (or `--history-dir`) by `history.append_run(record)`.

### 14.1 Storage layout

```text
output/history/
├── runs.jsonl                       # append-only compact JSON, one run per line
├── 20261222-125252-frame-lock.json  # pretty-printed per-run snapshot
└── gallery.html                     # generated by --history-gallery
```

`run_id = YYYYmmdd-HHMMSS-<slugify(title)[:24]>`. `load_runs()` reads `runs.jsonl` first; if absent it falls back to all `*.json` files in the directory.

### 14.2 Run record schema

Top-level keys written by `make_video.main`:

`run_id`, `created_at`, `mode` (`real` | `quick` | `plan`), `title`, `subtitle`, `style`, `idea`, `out`, `poster`, `duration`, `frames`, `width`, `height`, `fps`, `music`, `consistency`, `base_seed`, `anchor_strength`, `sd_model`, `sd_cli`, `shots[]`.

`sd_model` and `sd_cli` resolve to auto-detected values in real mode via `sd_doctor()` when flags are omitted, so history records show the exact engine/model used.

Each entry in `shots[]` stores: `scene`, `role` (`reference_role` or `scene`), `duration`, `text`, `caption`, **`prompt`** (exact), `negative_prompt`, **`seed`** (exact), `image`, `keyframe`, `start_frame`, `end_frame`, `start_image_url`, `end_image_url`, `input_references`, `previous_frame`, `next_start_frame`, `anchor_frame`, `consistency`, `strength`, `motion`.

### 14.3 Search semantics

`search_runs(query, base, limit)` reverses the list (newest first), splits `query` on whitespace into lowercase words, and returns runs where **every** word appears in `_haystack(run)` (AND matching, like Open-Higgsfield's `list_creations`). The haystack concatenates `run_id`, `title`, `style`, `idea`, `out`, `poster`, `mode`, `base_seed`, `consistency`, and per-shot `prompt`, `caption`, `text`, `seed`, `image`, `keyframe`, `start_frame`, `end_frame`, `start_image_url`, `end_image_url`, `role`, `reference_role`, `negative_prompt`, plus explicit `seed=<n>` and `prompt=<text>` tokens. `format_run()` truncates displayed prompts to 75 characters; the JSON/JSONL and gallery retain the **full exact prompt**.

### 14.4 HTML gallery

`write_gallery(query, base, limit)` writes a self-contained dark-themed HTML page with inline CSS, poster images, per-shot `<img src="file:///...">` keyframe previews, exact prompt strings, `seed=` labels, role tags, and `start: <name> → end: <name>` frame chains.

```powershell
python studio\make_video.py --history
python studio\make_video.py --history --history-query "seed=143 medium cinematic"
python studio\make_video.py --history-gallery --history-limit 60
```

---

## 16. OpenCode Agent and Local LLM Configuration

### 15.1 `opencode.jsonc`

- `model: "local/sonnet-4b"`, `default_agent: "sonnet"`.
- Provider `local` uses `@opencode/ai/providers/openai-compatible` with `baseURL: "http://127.0.0.1:8080/v1"`.
- Model `sonnet-4b` maps to llama-server `--alias sonnet-local`, `capabilities.tools = true`, `input = ["text"]`, `output = ["text"]`, `limit = {context: 32768, output: 4096}`.

### 15.2 `.opencode/agents/sonnet.md`

Frontmatter: `mode: primary`, `model: local/sonnet-4b`, `steps: 14`, `color: "#ff2d95"`.

Permissions: deny `skill`, `webfetch`, `websearch`, `subagent`, `read`, `glob`, `grep`, `question`; allow `edit` (covers `write`) and `shell`. Rationale:

- Denying `skill` prevents OpenCode from injecting the ~78,000-character skills catalog into every request — prohibitive for CPU prefill.
- **Do not deny `execute`**: doing so attaches hidden Code Mode namespace tools as direct definitions, enlarging the request past OpenCode v2's auto-compaction threshold (~16,768 tokens for 32k context) and triggering premature conversation summarization. Leaving it allowed keeps the request at 4 tools (`edit`, `shell`, `write`, `execute`) and ~4,700 prompt tokens.
- Denying unused tool schemas removes ~5,000 characters per request.

Workflow encoded in the prompt: pick style/title/duration → default quick-mode command; `--real` only on explicit photoreal request (with slowness/RAM warning and consistency + history notes); storyboard plan mode with `--schema` → `write` plan → `--validate` → `--plan`. Agent rule: do not edit `studio\`; write only to `plans\` and `output\`.

### 15.3 PowerShell scripts and prompt cache

| Script | Role |
| --- | --- |
| `start-local-llm.ps1` | Starts `llama-server.exe` loopback with `-t 6`, flash attention, q8_0 KV, 1 slot, 32,768 ctx; supports `-Context`, `-Threads`, `-Port` |
| `stop-local-llm.ps1` | Stops the server |
| `warmup-local-llm.ps1` | Posts `studio/warmup-request.json` (exact system prompt + tool prefix, `max_completion_tokens: 1`) to pre-fill the KV cache |
| `run-sonnet.ps1` | Starts LLM, launches OpenCode TUI (`sonnet`, `local/sonnet-4b`), warms cache in background (`-NoWarmup` to skip); `run --auto` approves shell calls |

Regenerate `studio/warmup-request.json` after editing the agent prompt or permissions.

---

## 17. Performance Characteristics

Measured on the i5-8365U / 16 GB / CPU-only host:

| Metric | Observation |
| --- | --- |
| llama-server startup | ~10–25 s |
| LLM sustained prompt processing | ~13 tokens/s; generation ~1.4–1.8 tokens/s after long prefill (15 W throttle) |
| Cold first reply (4,736 prompt tokens) | ~286–485 s |
| Warm-cache first reply | ~46 s; prefill mostly skipped |
| Procedural render | ~0.45–0.8 s per 720p frame per process; 6 s 720p/24 fps ≈ 31 s with 4 workers; 8 s ≈ 63 s |
| `--real` SD 1.5 on CPU | Several minutes per 512×512 image at 10–16 steps; 2–3 images recommended |
| llama-server working set | ~6.6 GB; stop it (`.\stop-local-llm.ps1`) before heavy `--real` renders to avoid swapping |

Low-memory options: `.\start-local-llm.ps1 -Context 16384` or `-Threads 4`. Changing `-Port` requires updating `baseURL` in `opencode.jsonc`.

Fast preview flags for procedural mode: `--width 848 --height 480 --fps 16` (minimum is `640x384`, fps `12`).

---

## 18. Verification Recipes

### 17.1 Toolchain and discovery

```powershell
python -m py_compile studio\oh_bridge.py studio\imagegen.py studio\history.py studio\real_renderer.py studio\make_video.py
python studio\make_video.py --doctor
python studio\make_video.py --list-local-models
python studio\make_video.py --validate plans\example-midnight-drive.json
```

Expected: `--doctor` prints `READY`, detects Open-Higgsfield, `sd-cli`, and at least one local image model.

### 17.2 Procedural render + history record

```powershell
python studio\make_video.py --quick --style synthwave --title "HISTORY CHECK" --idea "locked keyframe workflow check" --duration 5 --width 640 --height 384 --fps 12 --out output\history-check.mp4
python studio\make_video.py --history --history-limit 5
```

Expected: `OK output\history-check.mp4 (60 frames, 5.00s, ...)` and `History: output\history\<id>-history-check.json`.

### 17.3 Shot consistency + exact prompt/seed metadata

```powershell
python studio\make_video.py --real --style noir --title "FRAME LOCK" --subtitle "Chained keyframes" --idea "rainy neon alley at night, wet reflections" --duration 5 --width 640 --height 384 --fps 12 --real-images 2 --real-steps 2 --real-width 256 --real-height 256 --real-consistency anchor --real-anchor-strength 0.35 --out output\frame-lock-real.mp4
python studio\make_video.py --history --history-query "seed=143 medium cinematic"
python studio\make_video.py --history-gallery --history-limit 20
```

Expected: two locked keyframes under `output\_stills\frame-lock\`, `seed=42` and `seed=143` recorded with full exact prompts, `shot1.end_frame == shot2.start_frame`, and `gallery.html` containing exact prompt strings and `seed=42`/`seed=143`.

Numeric framing check:

```python
import json, numpy as np
from pathlib import Path
from PIL import Image
base = Path("output/_stills/frame-lock")
ga = np.asarray(Image.open(base / "frame-lock_real_01.png").convert("L").resize((64, 64)), dtype=np.float32)
gb = np.asarray(Image.open(base / "frame-lock_real_02.png").convert("L").resize((64, 64)), dtype=np.float32)
print("layout correlation:", round(float(np.corrcoef(ga.ravel(), gb.ravel())[0, 1]), 3))
rec = json.loads(Path("output/history/20261222-125252-frame-lock.json").read_text(encoding="utf-8"))
real = [s for s in rec["shots"] if s["scene"] == "real"]
print("end==start:", real[0]["end_frame"] == real[1]["start_frame"])
for i, s in enumerate(real, 1):
    print(f"shot{i}: seed={s['seed']} prompt={s['prompt']}")
```

---

## 19. Troubleshooting

| Symptom | Cause / Fix |
| --- | --- |
| `PLAN ERROR: width/height must be multiples of 16, between 640x360 and 1920x1080` | Use e.g. `640x368`, `640x384`, `848x480`, `1280x720`; note 360 is *not* a multiple of 16, so the smallest valid height is `368` (`16 × 23`) |
| `PLAN ERROR: fps must be between 12 and 30` | Use `--fps 12` or higher |
| `PLAN ERROR: clip is too long (...). Keep the total at or under 30s` | Reduce `--duration` or shot durations |
| `sd-cli.exe not found` | Install stable-diffusion.cpp to `%LOCALAPPDATA%\sonnet-studio\sd.cpp\`, set `SONNET_SD_CLI`, pass `--real-sd-cli`, or point to Open-Higgsfield `engine-prebuilt/sd-cli.exe` |
| `No SD model found` | Place a >50 MB `.gguf`/`.safetensors` in `%LOCALAPPDATA%\sonnet-studio\models-sd\` or Open-Higgsfield `models\`, set `SONNET_SD_MODEL`, or pass `--real-model` |
| `sd-cli failed (exit ...)` for a later keyframe | Check `-i <init_image>` path and `--strength`; try `--real-consistency varied` to isolate img2img; reduce steps/size |
| Heavy swapping during `--real` | Stop llama-server (`.\stop-local-llm.ps1`), render `--real`, restart; reduce `--real-steps`, `--real-width/--real-height`, `--real-images` |
| `FFmpeg binary not found` | Check `imageio-ffmpeg` install or pass `--ffmpeg <path>` |
| `opencode` retries `ECONNRESET` | llama-server stopped; run `.\start-local-llm.ps1`, check `http://127.0.0.1:8080/health` and `%LOCALAPPDATA%\sonnet-studio\llama-server.err.log` |
| OpenCode summarizes instead of rendering | Prompt estimate exceeded auto-compaction threshold; keep shipped permissions (especially allowing `execute`, denying `skill`) and avoid extra global plugins/MCP servers |
| Slow first LLM token | Cold KV cache; run `.\warmup-local-llm.ps1` or `.\run-sonnet.ps1` (auto warmup) |
| Gallery shows blank keyframe previews | Keyframe PNGs were deleted or moved; `gallery.html` uses absolute `file://` paths recorded at render time |

---

## 20. Extension Guide

| Goal | Where to change |
| --- | --- |
| Add a visual style | `config.py`: add to `STYLES`, `THEMES`, `STYLE_QUICK_SCENES`, `STYLE_TAGLINES`; `make_video.py`: add `REAL_STYLE_PROMPTS`; `audio.py`: add `AUDIO_PRESETS` |
| Add a procedural scene | `config.py`: add to `SCENES` + `SCENE_HELP`; `renderer.py`: implement `_scene_<name>(shot, u, local_t, idx)` returning an `(H, W, 3)` float array |
| Add a shot-consistency strategy | `make_video.py`: extend `generate_real_images()` consistency branching and `--real-consistency` choices; record the strategy in `_meta` and history |
| Change transition/fade timings | `config.build_timeline(crossfade=...)`, `Renderer.render_frame`, `RealRenderer.render_frame` |
| Change encoder settings | `make_video.render_video()` FFmpeg argument list |
| Extend history search fields | `history._haystack()` and the `record` dict in `make_video.main()` |
| Add another local model/engine source | `oh_bridge._model_dirs()` / `find_sd_cli()`; `imagegen` consumes the bridge automatically |
