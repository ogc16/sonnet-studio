#!/usr/bin/env python3
"""Sonnet Studio - local video renderer CLI.

Examples
--------
Quick clip (no plan file needed):
    python studio\\make_video.py --quick --idea "neon city at night" --style synthwave --title "MIDNIGHT DRIVE" --duration 10 --out output\\midnight-drive.mp4

Render a storyboard plan:
    python studio\\make_video.py --plan plans\\my-clip.json --out output\\my-clip.mp4

Inspect the format:
    python studio\\make_video.py --schema

Validate a plan without rendering:
    python studio\\make_video.py --validate plans\\my-clip.json
"""

from __future__ import annotations

import argparse
import concurrent.futures as futures
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

STUDIO_DIR = Path(__file__).resolve().parent
if str(STUDIO_DIR) not in sys.path:
    sys.path.insert(0, str(STUDIO_DIR))

from audio import make_soundtrack  # noqa: E402
from config import (  # noqa: E402
    DEFAULT_FPS,
    DEFAULT_HEIGHT,
    DEFAULT_WIDTH,
    SCENES,
    STYLES,
    PlanError,
    compose_quick_plan,
    plan_from_file,
    schema_help,
)
from renderer import Renderer  # noqa: E402
from imagegen import find_sd_cli, find_sd_model, generate_image, sd_doctor  # noqa: E402
from real_renderer import RealRenderer  # noqa: E402


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:48] or "clip"


def describe_plan(plan: dict) -> str:
    tl = plan["_timeline"]
    lines = [
        f'Plan: "{plan["title"]}" | style={plan["style"]} | {len(plan["shots"])} shots | '
        f'{tl["total"]:.2f}s | {plan["width"]}x{plan["height"]} @ {plan["fps"]}fps | '
        f'music={"on" if plan["music"] else "off"}',
    ]
    starts = tl["starts"]
    parts = []
    for i, shot in enumerate(plan["shots"]):
        end = starts[i] + shot["duration"]
        label = shot["scene"]
        if shot.get("text"):
            label += f'("{shot["text"][:28]}")'
        parts.append(f"{label} {starts[i]:.2f}-{end:.2f}s")
    lines.append("Timeline: " + " | ".join(parts))
    return "\n".join(lines)


def write_poster(poster_path: Path, renderer: Renderer, frame_idx: int | None = None) -> Path:
    poster_path.parent.mkdir(parents=True, exist_ok=True)
    img = renderer.render_poster(frame_idx)
    if poster_path.suffix.lower() in (".jpg", ".jpeg"):
        img.save(poster_path, quality=90)
    else:
        img.save(poster_path)
    return poster_path


# --------------------------------------------------------------------------
# Parallel rendering workers (Windows uses spawn, so keep this top-level).
# --------------------------------------------------------------------------
_WORKER_RENDERER = None


def _init_worker(plan: dict, renderer_cls=Renderer):
    global _WORKER_RENDERER
    _WORKER_RENDERER = renderer_cls(plan)


def _render_chunk(task: tuple[int, int, str]) -> tuple[int, int, str]:
    start, end, tmp_dir = task
    assert _WORKER_RENDERER is not None
    path = os.path.join(tmp_dir, f"chunk_{start:05d}_{end:05d}.raw")
    with open(path, "wb") as handle:
        for i in range(start, end):
            handle.write(_WORKER_RENDERER.render_frame(i).tobytes())
    return start, end, path


def _default_workers(frames: int) -> int:
    logical = os.cpu_count() or 2
    # Keep one or two logical cores free for FFmpeg, the OS and the UI.
    auto = max(1, min(4, logical // 2))
    return 1 if frames < 16 else auto


def render_video(
    plan: dict,
    out_path: Path,
    poster_path: Path | None,
    ffmpeg_exe: str | None,
    workers: int = 0,
    renderer_cls=Renderer,
) -> dict:
    import imageio_ffmpeg

    ffmpeg = ffmpeg_exe or imageio_ffmpeg.get_ffmpeg_exe()
    if not ffmpeg or not Path(ffmpeg).exists():
        raise RuntimeError("FFmpeg binary not found (install imageio-ffmpeg)")

    tl = plan["_timeline"]
    total = tl["total"]
    frames = tl["frames"]
    fps = plan["fps"]
    W, H = plan["width"], plan["height"]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if workers <= 0:
        workers = _default_workers(frames)
    workers = max(1, min(int(workers), frames))

    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="sonnet-studio-") as tmp:
        tmp_dir = Path(tmp)
        audio_path = None
        if plan["music"]:
            audio_path = make_soundtrack(tmp_dir / "music.wav", total, plan["style"], seed=sum(ord(c) for c in plan["title"]))

        cmd = [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{W}x{H}",
            "-r",
            str(fps),
            "-i",
            "-",
        ]
        if audio_path is not None:
            cmd += ["-i", str(audio_path)]
        cmd += ["-map", "0:v:0"]
        if audio_path is not None:
            cmd += ["-map", "1:a:0"]
        cmd += [
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-profile:v",
            "high",
            "-movflags",
            "+faststart",
        ]
        if audio_path is not None:
            cmd += ["-c:a", "aac", "-b:a", "160k", "-shortest"]
        cmd += [str(out_path)]

        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        state = {"last_quarter": -1, "done": 0}

        def report(done: int):
            state["done"] = done
            pct = int(done * 100 / frames)
            quarter = pct // 25
            if quarter > state["last_quarter"]:
                state["last_quarter"] = quarter
                print(f"  rendering {min(100, pct):3d}% ({done}/{frames})", file=sys.stderr, flush=True)

        def feed(raw: bytes):
            assert proc.stdin is not None
            proc.stdin.write(raw)

        try:
            if workers == 1:
                local_renderer = renderer_cls(plan)
                for i in range(frames):
                    feed(local_renderer.render_frame(i).tobytes())
                    report(i + 1)
            else:
                chunk = 4 if frames >= 48 else 2
                tasks = [(s, min(frames, s + chunk), str(tmp_dir)) for s in range(0, frames, chunk)]
                with futures.ProcessPoolExecutor(max_workers=workers, initializer=_init_worker, initargs=(plan, renderer_cls)) as pool:
                    for start, end, raw_path in pool.map(_render_chunk, tasks):
                        with open(raw_path, "rb") as handle:
                            while True:
                                block = handle.read(1024 * 1024)
                                if not block:
                                    break
                                feed(block)
                        try:
                            os.remove(raw_path)
                        except OSError:
                            pass
                        report(end)
        except BrokenPipeError:
            pass
        finally:
            if proc.stdin is not None:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
        stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        code = proc.wait()
        if code != 0:
            raise RuntimeError(f"FFmpeg failed (exit {code}): {stderr.strip()[:1200]}")

        poster_saved = None
        if poster_path is not None:
            # Choose a frame in the middle of a feature shot (not the very start/end).
            poster_idx = min(frames - 1, max(0, int(frames * 0.42)))
            poster_renderer = renderer_cls(plan)
            poster_saved = write_poster(poster_path, poster_renderer, poster_idx)

    elapsed = time.perf_counter() - started
    size_mb = out_path.stat().st_size / (1024 * 1024)
    return {
        "out": str(out_path),
        "poster": str(poster_saved) if poster_saved else None,
        "frames": frames,
        "duration": total,
        "size_mb": round(size_mb, 2),
        "seconds": round(elapsed, 1),
        "workers": workers,
    }


REAL_STYLE_PROMPTS = {
    "synthwave": "cinematic neon 1980s city street at night, wet reflections, magenta and cyan lights, ultra detailed, photorealistic",
    "cosmic": "deep space nebula, stars, distant planet, cinematic astronomy photograph, ultra detailed, photorealistic",
    "automotive": "sports car on mountain road, cinematic automotive photography, dramatic lighting, ultra detailed, photorealistic",
    "noir": "rainy noir city alley at night, cinematic film still, moody shadows, volumetric fog, photorealistic",
    "nature": "dramatic natural landscape, cinematic nature photography, golden hour, ultra detailed, photorealistic",
    "tech": "futuristic technology lab, glowing circuits, cinematic sci-fi photograph, ultra detailed, photorealistic",
    "minimal": "minimalist modern architecture, clean lines, soft natural light, cinematic photograph, photorealistic",
    "daylight": "sunlit scenic landscape, bright cinematic travel photograph, blue sky, ultra detailed, photorealistic",
}

REAL_NEGATIVE = "text, watermark, logo, blurry, low quality, deformed, ugly, bad anatomy, extra fingers, cartoon, anime, illustration, painting"


def compose_real_plan(
    *,
    idea: str,
    style: str,
    title: str | None = None,
    subtitle: str | None = None,
    duration: float = 10.0,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    fps: int = DEFAULT_FPS,
    music: bool = True,
    image_count: int = 3,
) -> dict:
    from config import build_timeline, THEMES, PlanError

    style = (style or "synthwave").strip().lower()
    if style not in THEMES:
        raise PlanError(f"unknown style '{style}'. Valid styles: {', '.join(STYLES)}")
    idea = (idea or "").strip() or f"{style} cinematic scene"
    title = (title or "").strip() or "UNTITLED"
    subtitle = (subtitle or "").strip() or idea[:60]
    duration = max(5.0, min(30.0, float(duration)))
    image_count = max(2, min(6, int(image_count)))

    base_prompt = REAL_STYLE_PROMPTS.get(style, REAL_STYLE_PROMPTS["cinematic"] if "cinematic" in REAL_STYLE_PROMPTS else next(iter(REAL_STYLE_PROMPTS.values())))
    # Build per-shot prompts (simple variations around the idea).
    variations = [
        f"{idea}, {base_prompt}, wide establishing shot",
        f"{idea}, {base_prompt}, medium cinematic shot, depth of field",
        f"{idea}, {base_prompt}, dramatic close detail shot, cinematic lighting",
        f"{idea}, {base_prompt}, atmospheric wide shot, epic composition",
        f"{idea}, {base_prompt}, cinematic angle, rich detail",
        f"{idea}, {base_prompt}, final dramatic shot, beautiful composition",
    ]

    # Shot timing: title, N images, outro
    total = duration
    title_d = max(1.8, min(3.0, total * 0.22))
    outro_d = max(1.8, min(3.0, total * 0.22))
    middle = max(1.5, total - title_d - outro_d + 0.9)  # overlaps account for crossfades
    per = middle / image_count
    motions = ["zoom_in", "pan_right", "pan_left", "zoom_out", "pan_up", "pan_down"]

    shots = [
        {"scene": "title", "duration": round(title_d, 2), "text": title, "caption": subtitle, "motion": "zoom_in"},
    ]
    for i in range(image_count):
        shots.append({
            "scene": "real",
            "duration": round(per, 2),
            "caption": "" if i != 1 else subtitle,
            "motion": motions[i % len(motions)],
            "prompt": variations[i % len(variations)],
        })
    shots.append(
        {"scene": "outro", "duration": round(outro_d, 2), "text": title, "caption": "AI-directed local photoreal stills", "motion": "zoom_in"}
    )

    plan = {
        "title": title,
        "style": style,
        "width": width,
        "height": height,
        "fps": fps,
        "music": bool(music),
        "subtitle": subtitle,
        "shots": shots,
    }
    plan["_timeline"] = build_timeline(plan["shots"], plan["fps"])
    return plan


def generate_real_images(
    plan: dict,
    out_dir: Path,
    *,
    sd_cli=None,
    sd_model=None,
    steps=16,
    cfg=7.0,
    seed=42,
    width=512,
    height=512,
    negative=REAL_NEGATIVE,
    threads=0,
    consistency: str = "anchor",
    anchor_strength: float = 0.35,
) -> dict:
    # Open-Higgsfield-style locked keyframe chain:
    # every shot generates a locked keyframe first; the previous shot's locked
    # keyframe is passed as the init/start-frame reference for the next shot and
    # as the start frame for that shot's animated video segment.
    # - anchor: chained start-frame reference with controlled img2img strength.
    # - locked: chained start-frame reference plus a single shared seed.
    # - varied: independent text-to-image keyframes (legacy behavior).
    out_dir.mkdir(parents=True, exist_ok=True)
    base = slugify(plan.get("title") or "clip")
    real_shots = [s for s in plan["shots"] if s.get("scene") == "real"]
    total = len(real_shots)
    anchor_seed = int(seed)
    keyframes: list[str] = []

    for i, shot in enumerate(real_shots, start=1):
        prompt = shot.get("prompt") or plan.get("title") or "cinematic photo"
        img_path = out_dir / f"{base}_real_{i:02d}.png"
        shot_seed = anchor_seed if consistency == "locked" else anchor_seed + (i - 1) * 101
        shot["seed"] = shot_seed
        shot["keyframe"] = str(img_path)
        shot["negative_prompt"] = negative
        shot["consistency"] = consistency

        init_image = keyframes[-1] if (consistency in ("anchor", "locked") and keyframes) else None
        strength = float(anchor_strength) if init_image else None
        if init_image:
            shot["start_frame"] = init_image
            shot["reference_role"] = "start_frame"
            shot["strength"] = strength
        else:
            shot["reference_role"] = "anchor"
        shot["input_references"] = (
            [{"type": "image_url", "image_url": {"url": Path(init_image).resolve().as_uri()}, "role": "start_frame"}]
            if init_image else []
        )

        print(
            f"  generating locked keyframe {i}/{total} (seed {shot_seed}{', start-frame ref' if init_image else ''})...",
            file=sys.stderr,
            flush=True,
        )
        generate_image(
            prompt=prompt,
            negative=negative,
            out_path=img_path,
            width=width,
            height=height,
            steps=steps,
            cfg=cfg,
            seed=shot_seed,
            sd_cli=sd_cli,
            sd_model=sd_model,
            threads=threads,
            init_image=init_image,
            strength=strength,
        )
        shot["image"] = str(img_path)
        keyframes.append(str(img_path))
        print(f"  ok {img_path.name}", file=sys.stderr, flush=True)

    # Assign start/end frame + reference media roles for the animated video segments.
    # Each shot starts from its locked keyframe and eases toward the next shot's
    # locked keyframe, so the next shot's start frame matches the previous end frame.
    for idx, shot in enumerate(real_shots):
        kf = keyframes[idx]
        nxt = keyframes[idx + 1] if idx + 1 < len(keyframes) else kf
        shot["start_frame"] = kf
        shot["end_frame"] = nxt
        shot["keyframe"] = kf
        shot["image"] = kf
        shot["anchor_frame"] = keyframes[0]
        shot["previous_frame"] = keyframes[idx - 1] if idx > 0 else None
        shot["next_start_frame"] = nxt if idx + 1 < len(keyframes) else None
        shot["start_image_url"] = Path(kf).resolve().as_uri()
        shot["end_image_url"] = Path(nxt).resolve().as_uri()
        refs = []
        if shot.get("previous_frame"):
            refs.append({"type": "image_url", "role": "start_frame_reference",
                         "image_url": {"url": Path(shot["previous_frame"]).resolve().as_uri()}})
        refs.append({"type": "image_url", "role": "locked_keyframe",
                     "image_url": {"url": shot["start_image_url"]}})
        if nxt != kf:
            refs.append({"type": "image_url", "role": "end_frame",
                         "image_url": {"url": shot["end_image_url"]}})
        shot["input_references"] = refs

    # Use first/last generated images as backgrounds for title/outro too.
    first = keyframes[0] if keyframes else None
    last = keyframes[-1] if keyframes else first
    for shot in plan["shots"]:
        if shot.get("scene") in ("title", "outro") and not shot.get("image"):
            shot["image"] = first if shot["scene"] == "title" else last
            shot["reference_role"] = "title_bg_from_anchor" if shot["scene"] == "title" else "outro_bg_from_last"
            shot["start_frame"] = shot["image"]
            shot["end_frame"] = shot["image"]
    plan.setdefault("_meta", {})["consistency"] = consistency
    plan["_meta"]["anchor_strength"] = float(anchor_strength)
    plan["_meta"]["base_seed"] = int(seed)
    return plan


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="make_video.py",
        description="Sonnet Studio: render a local AI-directed motion-graphics clip to MP4.",
        epilog="Run with --schema to see the plan JSON format and valid styles/scenes.",
    )
    src = p.add_mutually_exclusive_group()
    src.add_argument("--plan", help="Path to a storyboard plan JSON file")
    src.add_argument("--quick", action="store_true", help="Compose a 4-shot clip from --idea without a plan file")
    src.add_argument("--real", action="store_true", help="Generate local AI stills (sd.cpp) and animate them into a photoreal-style clip")
    src.add_argument("--schema", action="store_true", help="Print the plan JSON format, styles and scenes, then exit")
    src.add_argument("--styles", action="store_true", help="List styles and scenes, then exit")
    src.add_argument("--validate", metavar="PLAN", help="Validate a plan JSON file without rendering")
    src.add_argument("--doctor", action="store_true", help="Check the local rendering toolchain")
    src.add_argument("--history", action="store_true", help="List/search completed runs in the local history library")

    p.add_argument("--idea", default="", help="One-line visual idea (quick mode)")
    p.add_argument("--style", default="synthwave", help=f"Visual style: {', '.join(STYLES)} (quick mode; default synthwave)")
    p.add_argument("--title", default="", help="Title text shown on the title/outro cards (quick mode)")
    p.add_argument("--subtitle", default="", help="Subtitle/tagline (quick mode)")
    p.add_argument("--duration", type=float, default=10.0, help="Target total duration in seconds, 5-30 (quick mode; default 10)")
    p.add_argument("--width", type=int, default=DEFAULT_WIDTH, help=f"Frame width, multiple of 16 (default {DEFAULT_WIDTH})")
    p.add_argument("--height", type=int, default=DEFAULT_HEIGHT, help=f"Frame height, multiple of 16 (default {DEFAULT_HEIGHT})")
    p.add_argument("--fps", type=int, default=DEFAULT_FPS, help=f"Frames per second, 12-30 (default {DEFAULT_FPS})")
    p.add_argument("--music", dest="music", action="store_true", default=True, help="Add a synthesized music bed (default on)")
    p.add_argument("--no-music", dest="music", action="store_false", help="Render silent video")

    p.add_argument("--out", help="Output MP4 path (default: output/<slug>.mp4)")
    p.add_argument("--poster", help="Poster image path (default: same name as --out with .jpg)")
    p.add_argument("--no-poster", action="store_true", help="Do not write a poster image")
    p.add_argument("--dry-run", action="store_true", help="Build and validate the plan, print it, but do not render")
    p.add_argument("--workers", type=int, default=0, help="Parallel render processes (default 0 = auto, up to 4)")
    p.add_argument("--ffmpeg", help="Path to an ffmpeg executable (default: bundled imageio-ffmpeg binary)")

    real = p.add_argument_group("real mode (local AI stills + camera motion)")
    real.add_argument("--real-model", help="Path to SD model GGUF/safetensors (default: auto-detect in %%LOCALAPPDATA%%\\sonnet-studio\\models-sd)")
    real.add_argument("--real-sd-cli", help="Path to sd-cli.exe (default: auto-detect)")
    real.add_argument("--real-steps", type=int, default=16, help="Diffusion steps per image (default 16; lower=faster)")
    real.add_argument("--real-cfg", type=float, default=7.0, help="CFG scale (default 7.0)")
    real.add_argument("--real-seed", type=int, default=42, help="Base random seed (default 42)")
    real.add_argument("--real-width", type=int, default=512, help="Generated image width (default 512)")
    real.add_argument("--real-height", type=int, default=512, help="Generated image height (default 512)")
    real.add_argument("--real-images", type=int, default=3, help="Number of AI stills to generate (default 3)")
    real.add_argument("--real-negative", default=REAL_NEGATIVE, help="Negative prompt")
    real.add_argument("--real-threads", type=int, default=0, help="sd-cli threads (default auto)")
    real.add_argument("--real-prompt-prefix", default="", help="Extra style/subject prefix prepended to each generated still prompt")
    real.add_argument("--real-consistency", choices=["anchor", "locked", "varied"], default="anchor", help="Shot consistency strategy for --real mode (default: anchor)")
    real.add_argument("--real-anchor-strength", type=float, default=0.35, help="How strongly later real shots follow the anchor keyframe when consistency=anchor (0.1-0.9, default 0.35)")
    real.add_argument("--history-dir", default=str(Path('output') / 'history'), help="Directory for run history JSON records")
    real.add_argument("--no-history", action="store_true", help="Do not write a history record for this run")
    p.add_argument("--history-query", default="", help="Filter history by prompt/title/style/seed/path (use with --history)")
    p.add_argument("--history-limit", type=int, default=10, help="Max history rows to show (default 10)")
    p.add_argument("--history-gallery", action="store_true", help="Write a searchable HTML history gallery and exit")
    real.add_argument("--list-local-models", action="store_true", help="List local image models discovered from sonnet-studio/Open-Higgsfield")
    return p


def doctor() -> int:
    from oh_bridge import describe_integration, list_local_image_models

    ok = True
    print("Sonnet Studio doctor")
    print("--------------------")
    print(f"Python: {sys.version.split()[0]} ({sys.executable})")
    for mod in ("numpy", "PIL", "imageio_ffmpeg"):
        try:
            m = __import__(mod)
            print(f"  [ok] {mod} {getattr(m, '__version__', '')}")
        except Exception as exc:  # noqa: BLE001
            ok = False
            print(f"  [MISSING] {mod}: {exc}")
    ff = None
    try:
        import imageio_ffmpeg

        ff = imageio_ffmpeg.get_ffmpeg_exe()
        print(f"  [ok] ffmpeg: {ff}")
        r = subprocess.run([ff, "-hide_banner", "-version"], capture_output=True, text=True, timeout=20)
        print("       " + (r.stdout.splitlines()[0] if r.stdout else "ffmpeg did not report a version"))
    except Exception as exc:  # noqa: BLE001
        ok = False
        print(f"  [MISSING] ffmpeg: {exc}")

    oh = describe_integration()
    print("Open-Higgsfield integration:")
    if oh.get("open_higgsfield"):
        print(f"  [ok] Open-Higgsfield: {oh['open_higgsfield']}")
        print(f"       local image models discovered: {oh.get('image_models_found', 0)}")
        for m in (oh.get("image_models") or [])[:5]:
            print(f"       - {m['name']} ({m['size_mb']} MB)")
    else:
        print("  [info] Open-Higgsfield not found (optional). Set OPEN_HIGGSFIELD_DIR to enable auto-discovery.")

    print("Photoreal mode (local AI stills):")
    sd = sd_doctor()
    if sd["sd_cli"]:
        print(f"  [ok] sd-cli: {sd['sd_cli']}")
    else:
        ok = False
        print("  [MISSING] sd-cli: install stable-diffusion.cpp or point to Open-Higgsfield engine-prebuilt/sd-cli.exe")
    if sd["sd_model"]:
        size_mb = Path(sd["sd_model"]).stat().st_size / (1024*1024)
        status = "[ok]" if size_mb > 100 else "[DOWNLOADING?]"
        print(f"  {status} sd model: {sd['sd_model']} ({size_mb:.0f} MB)")
        extras = list_local_image_models()
        if len(extras) > 1:
            print(f"       {len(extras)} local image model(s) available; use --real-model to pick one")
    else:
        print("  [MISSING] sd model: put a .gguf/.safetensors model in %LOCALAPPDATA%\\sonnet-studio\\models-sd")
        print("            or download/use one from Open-Higgsfield and pass --real-model <path>")
    if not sd["ready"]:
        print("  (photoreal mode not ready; procedural motion-graphics mode still works)")

    print("Result: " + ("READY" if ok else "NOT READY (procedural mode may still work)"))
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.schema:
        print(schema_help())
        return 0
    if args.styles:
        print("styles: " + ", ".join(STYLES))
        print("scenes: " + ", ".join(SCENES))
        return 0
    if args.list_local_models:
        from oh_bridge import describe_integration, list_local_image_models
        info = describe_integration()
        print("Open-Higgsfield:", info.get("open_higgsfield") or "(not found)")
        models = list_local_image_models()
        if not models:
            print("No local image models found.")
            return 0
        print(f"Local image models ({len(models)}):")
        for m in models:
            print(f"- {m['name']} | {m['size_mb']} MB | {m['path']}")
        return 0
    if args.history_gallery:
        from history import write_gallery
        out = write_gallery(args.history_query, base=args.history_dir, limit=args.history_limit)
        print(f"Gallery: {out}")
        return 0
    if args.history:
        from history import search_runs, format_run
        runs = search_runs(args.history_query, base=args.history_dir, limit=args.history_limit)
        if not runs:
            print("No history runs found.")
            return 0
        for run in runs:
            print(format_run(run))
        return 0
    if args.doctor:
        return doctor()

    try:
        if args.validate:
            plan = plan_from_file(args.validate)
            print(describe_plan(plan))
            print("VALID")
            return 0

        renderer_cls = Renderer
        if args.plan:
            plan = plan_from_file(args.plan)
            default_name = slugify(args.plan and Path(args.plan).stem or plan["title"])
        elif args.quick:
            plan = compose_quick_plan(
                idea=args.idea,
                style=args.style,
                title=args.title or None,
                subtitle=args.subtitle or None,
                duration=args.duration,
                width=args.width,
                height=args.height,
                fps=args.fps,
                music=args.music,
            )
            default_name = slugify(args.title or args.idea or plan["style"])
        elif args.real:
            plan = compose_real_plan(
                idea=args.idea,
                style=args.style,
                title=args.title or None,
                subtitle=args.subtitle or None,
                duration=args.duration,
                width=args.width,
                height=args.height,
                fps=args.fps,
                music=args.music,
                image_count=args.real_images,
            )
            if getattr(args, "real_prompt_prefix", ""):
                for shot in plan.get("shots", []):
                    if shot.get("scene") == "real":
                        shot["prompt"] = args.real_prompt_prefix.strip() + ", " + shot.get("prompt", "")
            default_name = slugify(args.title or args.idea or plan["style"]) + "-real"
            renderer_cls = RealRenderer
        else:
            parser.print_help()
            print("\nNothing to do: pass --quick, --real, --plan, --validate, --schema or --doctor.")
            return 0

        plan["music"] = bool(plan.get("music", True)) and bool(args.music)

        out_path = Path(args.out) if args.out else Path("output") / f"{default_name}.mp4"
        if out_path.suffix.lower() != ".mp4":
            out_path = out_path.with_suffix(".mp4")
        out_path = out_path.resolve()
        if args.no_poster:
            poster_path = None
        else:
            poster_path = Path(args.poster).resolve() if args.poster else out_path.with_suffix(".jpg")

        print(describe_plan(plan))
        if args.dry_run:
            print("DRY RUN - plan is valid; nothing rendered.")
            print(json.dumps({k: v for k, v in plan.items() if not k.startswith("_")}, indent=2))
            return 0

        if args.real:
            print("Generating local AI stills (photoreal mode)...")
            print("Note: CPU image generation is slow (minutes per image). This uses no cloud APIs.")
            print(f"Shot consistency: {args.real_consistency} (anchor_strength={args.real_anchor_strength})")
            stills_dir = out_path.parent / "_stills" / slugify(plan.get('title') or 'clip')
            generate_real_images(
                plan,
                stills_dir,
                sd_cli=args.real_sd_cli,
                sd_model=args.real_model,
                steps=args.real_steps,
                cfg=args.real_cfg,
                seed=args.real_seed,
                width=args.real_width,
                height=args.real_height,
                negative=args.real_negative,
                threads=args.real_threads,
                consistency=args.real_consistency,
                anchor_strength=args.real_anchor_strength,
            )

        print(f"Rendering -> {out_path}")
        # Real mode: single worker is safest (images already generated; ken burns is light).
        workers = 1 if args.real else args.workers
        result = render_video(plan, out_path, poster_path, args.ffmpeg or None, workers=workers, renderer_cls=renderer_cls)
        print(
            f"OK {result['out']} ({result['frames']} frames, {result['duration']:.2f}s, "
            f"{result['size_mb']} MB, rendered in {result['seconds']}s using {result['workers']} worker(s))"
        )
        if result["poster"]:
            print(f"Poster: {result['poster']}")

        if not args.no_history:
            from history import append_run
            run_id = time.strftime("%Y%m%d-%H%M%S") + "-" + slugify(plan.get("title") or "clip")[:24]
            record = {
                "run_id": run_id,
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "mode": "real" if args.real else ("quick" if args.quick else "plan"),
                "title": plan.get("title"),
                "subtitle": plan.get("subtitle"),
                "style": plan.get("style"),
                "idea": args.idea or "",
                "out": result.get("out"),
                "poster": result.get("poster"),
                "duration": result.get("duration"),
                "frames": result.get("frames"),
                "width": plan.get("width"),
                "height": plan.get("height"),
                "fps": plan.get("fps"),
                "music": plan.get("music"),
                "consistency": (plan.get("_meta") or {}).get("consistency"),
                "base_seed": (plan.get("_meta") or {}).get("base_seed"),
                "anchor_strength": (plan.get("_meta") or {}).get("anchor_strength"),
                "sd_model": (args.real_model or (sd_doctor().get("sd_model") if args.real else None)),
                "sd_cli": (args.real_sd_cli or (sd_doctor().get("sd_cli") if args.real else None)),
                "shots": [],
            }
            for shot in plan.get("shots", []):
                record["shots"].append({
                    "scene": shot.get("scene"),
                    "role": shot.get("reference_role") or shot.get("scene"),
                    "duration": shot.get("duration"),
                    "text": shot.get("text"),
                    "caption": shot.get("caption"),
                    "prompt": shot.get("prompt"),
                    "negative_prompt": shot.get("negative_prompt"),
                    "seed": shot.get("seed"),
                    "image": shot.get("image"),
                    "keyframe": shot.get("keyframe"),
                    "start_frame": shot.get("start_frame"),
                    "end_frame": shot.get("end_frame"),
                    "start_image_url": shot.get("start_image_url"),
                    "end_image_url": shot.get("end_image_url"),
                    "input_references": shot.get("input_references"),
                    "previous_frame": shot.get("previous_frame"),
                    "next_start_frame": shot.get("next_start_frame"),
                    "anchor_frame": shot.get("anchor_frame"),
                    "consistency": shot.get("consistency"),
                    "strength": shot.get("strength"),
                    "motion": shot.get("motion"),
                })
            hist_path = append_run(record, base=args.history_dir)
            print(f"History: {hist_path}")
        return 0
    except PlanError as exc:
        print(f"PLAN ERROR: {exc}", file=sys.stderr)
        print("Run `python studio\\make_video.py --schema` to see the valid format.", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"RENDER ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
