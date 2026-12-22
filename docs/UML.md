# Sonnet Studio — UML Diagrams

All diagrams use [Mermaid](https://mermaid.js.org/) and render natively on GitHub and in most Markdown viewers. For a narrative walkthrough of each diagram, see the [Technical Reference](TECHNICAL_REFERENCE.md).

Contents:

1. [System Context](#1-system-context)
2. [Deployment View](#2-deployment-view)
3. [Component Diagram](#3-component-diagram)
4. [Class Diagram](#4-class-diagram)
5. [CLI Dispatch Flow](#5-cli-dispatch-flow)
6. [Sequence: Procedural Render](#6-sequence-procedural-render)
7. [Sequence: Real Mode Locked-Keyframe Chain](#7-sequence-real-mode-locked-keyframe-chain)
8. [Sequence: History Search and Gallery](#8-sequence-history-search-and-gallery)
9. [State Diagram: Shot and Run Lifecycle](#9-state-diagram-shot-and-run-lifecycle)
10. [Entity-Relationship: History Library](#10-entity-relationship-history-library)
11. [Data Flow: Frame to MP4](#11-data-flow-frame-to-mp4)
12. [Docker Deployment: Open-Higgsfield ↔ Sonnet Studio](#12-docker-deployment-open-higgsfield--sonnet-studio)
13. [Sequence: `local/sonnet-studio` Generation via Docker](#13-sequence-localsonnet-studio-generation-via-docker)

---

## 1. System Context

```mermaid
flowchart LR
    User["User<br/>(plain-language idea)"]
    OC["OpenCode v2<br/>TUI / opencode run"]
    Agent["sonnet agent<br/>.opencode/agents/sonnet.md"]
    LLM["llama-server<br/>Qwen3-4B-Instruct-2507 Q4_K_M<br/>127.0.0.1:8080"]
    CLI["studio/make_video.py<br/>local Python CLI"]
    SD["sd-cli.exe<br/>stable-diffusion.cpp"]
    FF["FFmpeg<br/>imageio-ffmpeg bundled"]
    OH["Open-Higgsfield<br/>(optional sibling project)"]
    Out["output/*.mp4 + *.jpg<br/>output/_stills/&lt;slug&gt;/*.png"]
    Hist["output/history/<br/>runs.jsonl, *.json, gallery.html"]

    User -->|prompt| OC
    OC -->|local provider| LLM
    LLM -->|tool calls: shell| Agent
    Agent -->|python studio\make_video.py ...| CLI
    User -->|direct CLI invocation| CLI
    CLI -->|real mode: -i / --strength| SD
    CLI -->|raw RGB24 + WAV| FF
    CLI -->|write keyframes / metadata| Out
    CLI -->|append_run| Hist
    CLI -.->|optional engine + model discovery| OH
    SD -.->|GGUF / safetensors weights| OH
    FF -->|H.264 + AAC| Out
```

## 2. Deployment View

Everything runs on one Windows PC. No cloud APIs, no paid services; the LLM binds loopback only.

```mermaid
flowchart TB
    subgraph Host["Local Windows host (16 GB RAM, i5-8365U CPU, no CUDA GPU)"]
        subgraph Loopback["127.0.0.1:8080 (loopback only)"]
            LLMS["llama-server.exe<br/>LOCALAPPDATA\sonnet-studio\llama.cpp<br/>alias sonnet-local / 32k ctx / -t 6"]
        end
        subgraph OpenCode["OpenCode v2 process"]
            OCC["opencode.jsonc<br/>provider local → sonnet-4b"]
            AG["sonnet agent<br/>4 tools: edit, shell, write, execute"]
        end
        subgraph Python["Python 3.14 process tree"]
            CLI2["make_video.py<br/>(main / ProcessPoolExecutor)"]
            MODS["config · renderer · real_renderer<br/>imagegen · oh_bridge · audio · history"]
            ENC["sd-cli.exe (subprocess)<br/>CPU diffusion"]
            FFM["ffmpeg.exe (subprocess)<br/>rawvideo stdin pipe"]
        end
        subgraph Disk["Local filesystem"]
            APP["sonnet-studio\<br/>studio/, plans/, output/"]
            EXT["LOCALAPPDATA\sonnet-studio\<br/>models/, llama.cpp/, sd.cpp/, models-sd/"]
            OH2["C:\Users\user\OneDrive\Desktop\pr\Open-Higgsfield\<br/>engine-prebuilt/, models/ (optional)"]
        end
    end

    OCC <-->|OpenAI-compatible /v1| LLMS
    OCC -->|shell tool spawns| CLI2
    CLI2 --> MODS
    MODS --> ENC
    MODS --> FFM
    MODS <--> APP
    MODS <--> EXT
    MODS -.->|read-only discovery| OH2
```

## 3. Component Diagram

```mermaid
flowchart TB
    subgraph Entry["CLI & Agent"]
        MV["make_video.py<br/>argparse, render_video,<br/>compose_real_plan, generate_real_images, doctor, main"]
    end
    subgraph Plan["Plan / Domain"]
        CFG["config.py<br/>STYLES, THEMES, SCENES,<br/>normalize_plan, build_timeline,<br/>compose_quick_plan, plan_from_file"]
    end
    subgraph Render["Frame Rendering"]
        RND["renderer.py<br/>Renderer (10 procedural scenes)"]
        RRND["real_renderer.py<br/>RealRenderer (Ken Burns + end-frame blend)"]
    end
    subgraph Media["Media Generation"]
        AUD["audio.py<br/>make_soundtrack"]
        IMG["imagegen.py<br/>generate_image, find_sd_cli,<br/>find_sd_model, sd_doctor"]
    end
    subgraph Integration["Optional Integration"]
        BR["oh_bridge.py<br/>find_open_higgsfield, list_local_image_models,<br/>describe_integration"]
    end
    subgraph Persistence["History Library"]
        HIS["history.py<br/>append_run, load_runs, search_runs,<br/>write_gallery, format_run"]
    end

    MV --> CFG
    MV --> RND
    MV --> RRND
    MV --> AUD
    MV --> IMG
    MV --> HIS
    MV --> BR
    IMG --> BR
    RND --> CFG
    RRND --> CFG
    HIS -->|JSONL + JSON + HTML| Output["output/history/"]
    IMG -->|subprocess| SDCLI["sd-cli.exe"]
    MV -->|stdin rawvideo| FFMPEG["FFmpeg"]
```

## 4. Class Diagram

```mermaid
classDiagram
    class Plan {
        +str title
        +str subtitle
        +str style
        +int width
        +int height
        +int fps
        +bool music
        +list~Shot~ shots
        +dict _timeline
        +dict _meta
    }

    class Shot {
        +str scene
        +float duration
        +str text
        +str subtitle
        +str caption
        +str prompt
        +str negative_prompt
        +int seed
        +str motion
        +str image
        +str keyframe
        +str start_frame
        +str end_frame
        +str start_image_url
        +str end_image_url
        +list~InputReference~ input_references
        +str reference_role
        +float strength
        +str consistency
    }

    class InputReference {
        +str type = "image_url"
        +str role
        +dict image_url
    }

    class config {
        <<module>>
        +list STYLES
        +dict THEMES
        +list SCENES
        +dict SCENE_HELP
        +dict STYLE_QUICK_SCENES
        +normalize_plan(raw, base_dir) dict
        +build_timeline(shots, fps, crossfade) dict
        +compose_quick_plan(...) dict
        +plan_from_file(path) dict
        +schema_help() str
    }

    class Renderer {
        +dict plan
        +list shots
        +dict timeline
        +int W, H, fps
        +dict theme
        +ndarray _base_bg
        +list _grain
        +ndarray _vignette
        +_scene_frame(index, local_t) ndarray
        +render_frame(frame_idx) ndarray
        +render_poster(frame_idx) Image
        +_scene_title(shot, u, t, idx) ndarray
        +_scene_horizon(shot, u, t, idx) ndarray
        +_scene_space(shot, u, t, idx) ndarray
        +_scene_tunnel(shot, u, t, idx) ndarray
        +_scene_city(shot, u, t, idx) ndarray
        +_scene_machine(shot, u, t, idx) ndarray
        +_scene_speed(shot, u, t, idx) ndarray
        +_scene_waves(shot, u, t, idx) ndarray
        +_scene_particles(shot, u, t, idx) ndarray
        +_scene_outro(shot, u, t, idx) ndarray
    }

    class RealRenderer {
        +dict plan
        +list~Image~ images
        +list~Image~ end_images
        +ndarray _vignette
        +list _grain
        +_load(path) Image
        +_bg_for(idx) Image
        +_ken_burns(img, t, motion, zoom) Image
        +_apply_grade(arr, frame_idx) ndarray
        +render_frame(frame_idx) ndarray
        +render_poster(frame_idx) Image
    }

    class make_video {
        <<module>>
        +slugify(value) str
        +describe_plan(plan) str
        +render_video(plan, out_path, poster_path, ffmpeg_exe, workers, renderer_cls) dict
        +compose_real_plan(...) dict
        +generate_real_images(plan, out_dir, consistency, anchor_strength, ...) dict
        +build_parser() ArgumentParser
        +doctor() int
        +main(argv) int
    }

    class imagegen {
        <<module>>
        +find_sd_cli(explicit) Path
        +find_sd_model(explicit) Path
        +sd_doctor() dict
        +generate_image(prompt, negative, out_path, init_image, strength, ...) Path
    }

    class oh_bridge {
        <<module>>
        +find_open_higgsfield(explicit) Path
        +find_sd_cli(explicit, oh_dir) Path
        +find_ffmpeg(explicit) Path
        +find_sd_model(explicit, oh_dir) Path
        +list_local_image_models(oh_dir) list~dict~
        +describe_integration(oh_dir) dict
    }

    class history {
        <<module>>
        +append_run(record, base) Path
        +load_runs(base) list~dict~
        +search_runs(query, base, limit) list~dict~
        +write_gallery(query, base, limit) Path
        +format_run(run) str
    }

    class audio {
        <<module>>
        +dict AUDIO_PRESETS
        +make_soundtrack(path, duration, style, seed) Path
    }

    class HistoryRecord {
        +str run_id
        +str created_at
        +str mode
        +str title
        +str style
        +str idea
        +str out
        +str poster
        +str consistency
        +int base_seed
        +float anchor_strength
        +str sd_model
        +str sd_cli
        +list~Shot~ shots
    }

    Plan "1" *-- "1..6" Shot
    Shot "0..*" o-- "0..3" InputReference
    Renderer ..> Plan : reads
    RealRenderer ..> Plan : reads
    make_video ..> Renderer : instantiates
    make_video ..> RealRenderer : --real
    make_video ..> history : append_run
    make_video ..> imagegen : generate_image
    imagegen ..> oh_bridge : discovery
    make_video ..> audio : make_soundtrack
    history "1" o-- "1" HistoryRecord : JSONL index
    HistoryRecord "1" *-- "2..8" Shot : snapshot
```

## 5. CLI Dispatch Flow

```mermaid
flowchart TD
    Start["make_video.py argv"] --> Parse["build_parser().parse_args()"]
    Parse --> Info{"Info / inspection flag?"}
    Info -->|--schema| Schema["print schema_help()"]
    Info -->|--styles| Styles["print STYLES, SCENES"]
    Info -->|--list-local-models| Models["oh_bridge.describe_integration()<br/>+ list_local_image_models()"]
    Info -->|--history-gallery| Gallery["history.write_gallery()"]
    Info -->|--history| Search["history.search_runs()<br/>+ format_run()"]
    Info -->|--doctor| Doctor["doctor(): numpy/PIL/ffmpeg/<br/>OH bridge / sd-cli / model"]
    Info -->|none| Source{"Mutually exclusive source"}
    Source -->|--validate PLAN| Valid["plan_from_file() → describe_plan()"]
    Source -->|--plan FILE| P1["normalize_plan()<br/>renderer_cls = Renderer"]
    Source -->|--quick| P2["compose_quick_plan()<br/>renderer_cls = Renderer"]
    Source -->|--real| P3["compose_real_plan()<br/>renderer_cls = RealRenderer"]
    P1 --> Dry{"--dry-run?"}
    P2 --> Dry
    P3 --> Dry
    Dry -->|yes| PrintPlan["print JSON plan, exit 0"]
    Dry -->|no| RealQ{"--real?"}
    RealQ -->|yes| Gen["generate_real_images()<br/>locked keyframes + frame roles"]
    RealQ -->|no| Render["render_video()<br/>workers = args.workers or auto"]
    Gen --> Render
    Render --> HistQ{"--no-history?"}
    HistQ -->|no| Append["history.append_run()<br/>exact prompt/seed/frame metadata"]
    HistQ -->|yes| Done["exit 0"]
    Append --> Done
```

## 6. Sequence: Procedural Render

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant CLI as make_video.py
    participant Cfg as config.py
    participant Aud as audio.py
    participant Rnd as Renderer / ProcessPool
    participant FF as FFmpeg

    User->>CLI: --quick --style synthwave --idea ... --duration 10
    CLI->>Cfg: compose_quick_plan(...) / normalize_plan(...)
    Cfg->>Cfg: build_timeline(shots, fps, crossfade=0.45)
    Cfg-->>CLI: canonical plan + _timeline
    CLI->>CLI: describe_plan(plan) → stdout
    opt music enabled
        CLI->>Aud: make_soundtrack(tmp/music.wav, total, style, seed)
        Aud-->>CLI: 44.1 kHz stereo WAV
    end
    CLI->>FF: Popen(ffmpeg -f rawvideo -pix_fmt rgb24 -s WxH -r fps -i -)
    loop frames 0 .. N-1 (1 or up to 4 worker processes)
        CLI->>Rnd: render_frame(i)
        Rnd->>Rnd: _scene_frame → crossfade → vignette → grain → fade
        Rnd-->>CLI: uint8[W,H,3] RGB24
        CLI->>FF: write RGB24 bytes to stdin (chunked)
    end
    CLI->>FF: close stdin, wait
    FF-->>CLI: exit 0 → output/<slug>.mp4 (H.264 yuv420p + AAC)
    CLI->>Rnd: render_poster(int(frames * 0.42))
    Rnd-->>CLI: PIL Image
    CLI->>CLI: write_poster → output/<slug>.jpg
    CLI->>CLI: history.append_run(record)
    CLI-->>User: OK <path> (<frames> frames, <seconds>s)
```

## 7. Sequence: Real Mode Locked-Keyframe Chain

This is the Open-Higgsfield-inspired start/end frame + reference media workflow.

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant CLI as make_video.py
    participant Bridge as oh_bridge / imagegen
    participant SD as sd-cli.exe
    participant RR as RealRenderer
    participant FF as FFmpeg
    participant Hist as history.py

    User->>CLI: --real --real-consistency anchor --real-anchor-strength 0.35
    CLI->>Bridge: find_sd_cli() / find_sd_model()
    Bridge-->>CLI: resolved engine + GGUF model (sonnet-studio or Open-Higgsfield)
    CLI->>CLI: compose_real_plan(): title + N real shots + outro, exact prompts, seeds
    loop i = 1 .. N shots
        CLI->>CLI: lock keyframe path output/_stills/<slug>/<slug>_real_0i.png
        CLI->>CLI: seed = base_seed (+101*(i-1) unless consistency=locked)
        alt i > 1 and consistency in (anchor, locked)
            CLI->>SD: -m model -p prompt -n negative -W -H --steps --cfg-scale -s seed -i prev_keyframe --strength 0.35 -o keyframe_i.png
        else i == 1 or consistency == varied
            CLI->>SD: -m model -p prompt -n negative -W -H --steps --cfg-scale -s seed -o keyframe_i.png
        end
        SD-->>CLI: PNG locked keyframe
        CLI->>CLI: assign start_frame, end_frame, anchor_frame,<br/>start_image_url, end_image_url, input_references
    end
    CLI->>CLI: chain: shot[i].end_frame = shot[i+1].start_frame = keyframe[i+1]
    CLI->>RR: RealRenderer(plan) preloads start + end images
    CLI->>FF: stream frames (single worker)
    loop each frame
        RR->>RR: Ken Burns on start_frame; ease toward end_frame after 65 pct progress
        RR->>RR: caption + 0.45s crossfade + 0.6s fade + grade
        RR-->>FF: RGB24 bytes
    end
    FF-->>CLI: output/<slug>-real.mp4
    CLI->>Hist: append_run(record with exact prompt, seed, frame roles, model, cli)
    Hist-->>CLI: output/history/<run_id>.json + runs.jsonl
    CLI-->>User: OK + History path
```

## 8. Sequence: History Search and Gallery

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant CLI as make_video.py
    participant Hist as history.py
    participant Disk as output/history/

    User->>CLI: --history --history-query "seed=143 medium cinematic"
    CLI->>Hist: search_runs(query, base, limit)
    Hist->>Disk: read runs.jsonl (fallback: *.json)
    Hist->>Hist: reverse (newest first), split query into words (AND)
    Hist->>Hist: match against _haystack(prompt, seed=..., roles, paths, style, title)
    Hist-->>CLI: matching run dicts
    CLI->>Hist: format_run(run)
    Hist-->>User: run_id, title, style, consistency, per-shot role/seed/start/end/prompt

    User->>CLI: --history-gallery
    CLI->>Hist: write_gallery(query, base, limit)
    Hist->>Disk: write gallery.html (self-contained CSS, file:// keyframe <img>)
    Hist-->>CLI: output/history/gallery.html
    CLI-->>User: Gallery: <path>
```

## 9. State Diagram: Shot and Run Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Parsed : argparse / mutually exclusive source
    Parsed --> PlanValidated : normalize_plan() / compose_*_plan()
    PlanValidated --> [*] : --dry-run / --validate / --schema

    state "Real mode only" as RealChain {
        [*] --> AnchorKeyframe : shot 1 text-to-image (seed = base_seed)
        AnchorKeyframe --> ChainedKeyframe : shot i>1 init_image = prev keyframe<br/>--strength = anchor_strength
        ChainedKeyframe --> ChainedKeyframe : next shot
        ChainedKeyframe --> FrameRolesAssigned : start/end frame + input_references
    }

    PlanValidated --> RealChain : --real
    PlanValidated --> FrameReady : --quick / --plan (procedural)
    RealChain --> FrameReady : locked keyframes on disk

    FrameReady --> Rendering : render_video() opens FFmpeg stdin
    Rendering --> PostProcess : all frames streamed + audio muxed
    PostProcess --> Archived : write_poster() + history.append_run()
    Archived --> [*] : output MP4, JPG, JSON, JSONL

    PlanValidated --> Failed : PlanError (exit 2)
    RealChain --> Failed : sd-cli missing / failed
    Rendering --> Failed : FFmpeg error (exit 1)
    Failed --> [*]
```

## 10. Entity-Relationship: History Library

```mermaid
erDiagram
    RUN ||--|{ SHOT : "contains 2..8"
    SHOT ||--o{ INPUT_REFERENCE : "declares 0..3"
    RUN ||--|| HISTORY_INDEX : "appended as one JSONL line"
    RUN ||--o| GALLERY_HTML : "rendered into"

    RUN {
        string run_id PK "YYYYmmdd-HHMMSS-slug"
        string created_at
        string mode "real | quick | plan"
        string title
        string subtitle
        string style
        string idea
        string out "absolute MP4 path"
        string poster "absolute JPG path"
        float duration
        int frames
        int width
        int height
        int fps
        bool music
        string consistency "anchor | locked | varied | null"
        int base_seed
        float anchor_strength
        string sd_model
        string sd_cli
    }
    SHOT {
        string scene "title | real | outro | procedural scene"
        string role "reference_role or scene"
        float duration
        string text
        string caption
        string prompt "EXACT generated prompt"
        string negative_prompt
        int seed "EXACT sd-cli seed"
        string image
        string keyframe
        string start_frame
        string end_frame
        string start_image_url "file:// URI"
        string end_image_url "file:// URI"
        string previous_frame
        string next_start_frame
        string anchor_frame
        string consistency
        float strength
        string motion
    }
    INPUT_REFERENCE {
        string type "image_url"
        string role "start_frame | start_frame_reference | locked_keyframe | end_frame"
        string image_url_url "file:// URI"
    }
    HISTORY_INDEX {
        string runs_jsonl "one JSON run record per line"
        string per_run_json "pretty-printed <run_id>.json"
    }
    GALLERY_HTML {
        string gallery_html "gallery.html with exact prompts, seeds, frame roles, previews"
    }
```

## 11. Data Flow: Frame to MP4

```mermaid
flowchart LR
    FrameIdx["frame_idx"] --> FPS["t = frame_idx / fps"]
    FPS --> TL["_timeline.starts<br/>(crossfade = 0.45s)"]
    TL --> Active["active shot i<br/>local_t = t - starts[i]"]
    Active --> Dispatch{"renderer_cls"}
    Dispatch -->|Renderer| Proc["_scene_&lt;scene&gt;(shot, u, local_t, i)<br/>+ _apply_text()"]
    Dispatch -->|RealRenderer| Ken["_ken_burns(start_frame)<br/>+ end_frame blend after 65 pct<br/>+ _draw_caption()"]
    Proc --> XF["crossfade with shot i-1<br/>if local_t &lt; 0.45s"]
    Ken --> XF
    XF --> Polish["vignette · grain · fade in/out"]
    Polish --> RGB["uint8 RGB24 array<br/>W × H × 3"]
    RGB -->|workers=1: direct| Pipe["FFmpeg stdin"]
    RGB -->|workers>1: chunk_N.raw| Pool["ProcessPoolExecutor<br/>chunk=4 (or 2)"]
    Pool --> Pipe
    Sound["audio.py music.wav<br/>44.1 kHz stereo"] -->|second input| Pipe
    Pipe --> Enc["libx264 crf=18<br/>yuv420p high faststart<br/>AAC 160k -shortest"]
    Enc --> MP4["output/&lt;slug&gt;.mp4"]
    RGB --> Poster["frame ≈ 42 pct → render_poster()"]
    Poster --> JPG["output/&lt;slug&gt;.jpg"]
```

## 12. Docker Deployment: Open-Higgsfield ↔ Sonnet Studio

`.env.example` documents `SONNET_STUDIO_URL` / `SONNET_STUDIO_API_KEY`; `docker-compose.yml` passes them into the container and adds `host.docker.internal:host-gateway`. The browser on the host reaches the container on `127.0.0.1:8787`; the container reaches the host-run Sonnet Studio HTTP backend via `host.docker.internal:<PORT>`.

```mermaid
flowchart LR
    Browser["Browser on host<br/>http://localhost:8787"]
    subgraph Docker["Docker container: open-higgsfield"]
        App["Open Higgsfield app<br/>PORT=8787, HOST=127.0.0.1"]
        Cat["localgen/__init__.py<br/>MODELS['local/sonnet-studio']"]
        Adapter["localgen/sonnet_adapter.py<br/>SONNET_STUDIO_URL + API key"]
        Data["/data volume<br/>library + history (./data)"]
        App --> Cat --> Adapter
        App --> Data
    end
    subgraph Host["Windows host"]
        Env[".env / shell env<br/>SONNET_STUDIO_URL=http://host.docker.internal:PORT<br/>SONNET_STUDIO_API_KEY=..."]
        Server["Sonnet Studio HTTP server<br/>POST /v1/images/generations<br/>(optional /v1/video/generations)"]
        CLI["studio/make_video.py<br/>+ studio/history.py<br/>output/history/"]
        Server -.->|delegates to| CLI
    end

    Browser -->|127.0.0.1:8787| App
    Env -.->|docker compose environment| Adapter
    Adapter -->|host.docker.internal:host-gateway| Server
    CLI -.->|sd-cli + FFmpeg| Media["MP4 / PNG / JSONL"]
```

## 13. Sequence: `local/sonnet-studio` Generation via Docker

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant UI as Image UI / oh.py / MCP
    participant App as Open Higgsfield (container)
    participant Adapter as sonnet_adapter.py
    participant Server as Sonnet Studio server (host)
    participant Pipe as studio/make_video.py + history.py
    participant Lib as Open Higgsfield /data library

    User->>UI: set SONNET_STUDIO_URL, docker compose up --build -d
    UI->>App: open http://localhost:8787, pick local/sonnet-studio
    App->>Adapter: _usable('local/sonnet-studio','image')
    Adapter->>Adapter: is_set() reads SONNET_STUDIO_URL
    alt URL not configured
        Adapter-->>App: ProviderError 400 (Set SONNET_STUDIO_URL)
    else configured
        UI->>App: generate_image(prompt, seed, aspect_ratio, input_references)
        App->>Adapter: generate_image(body)
        Adapter->>Server: POST <URL>/v1/images/generations<br/>Bearer SONNET_STUDIO_API_KEY (optional)
        Note over Server,Pipe: host-side server bridges the HTTP payload<br/>to the local Sonnet Studio renderer
        Server->>Pipe: run locked-keyframe / still generation with prompt + seed
        Pipe->>Pipe: append_run(record: exact prompt, seed, frame roles)
        Pipe-->>Server: b64_json or image URL
        Server-->>Adapter: 200 {data:[{b64_json|url}]}
        Adapter-->>App: Output(content, content_type)
        App->>Lib: save image with prompt/seed metadata (normal library/history path)
        App-->>UI: generated image
    end
```

