"""Shared definitions for Sonnet Studio's local video renderer."""

from __future__ import annotations

import json
import re
from pathlib import Path

STYLES = [
    "synthwave",
    "cosmic",
    "automotive",
    "noir",
    "nature",
    "tech",
    "minimal",
    "daylight",
]

# Palette keys:
#   bg: [top, bottom] gradient, primary / secondary / accent: motif colors,
#   ink: main text, muted: secondary text, shadow: text halo.
THEMES = {
    "synthwave": {
        "bg": ["#050216", "#2a0b4a"],
        "primary": "#ff2d95",
        "secondary": "#00e5ff",
        "accent": "#ffd166",
        "ink": "#ffffff",
        "muted": "#e2c8ff",
        "shadow": "#05010f",
        "title_font": "impact",
        "light": False,
        "ambient": 1.0,
    },
    "cosmic": {
        "bg": ["#02040f", "#0d1642"],
        "primary": "#8b5cf6",
        "secondary": "#38bdf8",
        "accent": "#f0abfc",
        "ink": "#ffffff",
        "muted": "#c7d2fe",
        "shadow": "#02040f",
        "title_font": "segoe",
        "light": False,
        "ambient": 1.0,
    },
    "automotive": {
        "bg": ["#07090d", "#1b2430"],
        "primary": "#ff6b1a",
        "secondary": "#38bdf8",
        "accent": "#f8fafc",
        "ink": "#ffffff",
        "muted": "#d7dee8",
        "shadow": "#05070a",
        "title_font": "impact",
        "light": False,
        "ambient": 0.9,
    },
    "noir": {
        "bg": ["#05070a", "#151b24"],
        "primary": "#e2e8f0",
        "secondary": "#ef4444",
        "accent": "#f59e0b",
        "ink": "#ffffff",
        "muted": "#cbd5e1",
        "shadow": "#030405",
        "title_font": "georgia",
        "light": False,
        "ambient": 0.75,
    },
    "nature": {
        "bg": ["#041317", "#0e3b3f"],
        "primary": "#34d399",
        "secondary": "#fbbf24",
        "accent": "#fda4af",
        "ink": "#ffffff",
        "muted": "#c7f0e2",
        "shadow": "#02100f",
        "title_font": "georgia",
        "light": False,
        "ambient": 0.9,
    },
    "tech": {
        "bg": ["#030812", "#0b2036"],
        "primary": "#22d3ee",
        "secondary": "#a78bfa",
        "accent": "#34d399",
        "ink": "#ffffff",
        "muted": "#bfe6f5",
        "shadow": "#02060d",
        "title_font": "bahn",
        "light": False,
        "ambient": 0.95,
    },
    "minimal": {
        "bg": ["#121417", "#23272e"],
        "primary": "#fb7185",
        "secondary": "#5eead4",
        "accent": "#fbbf24",
        "ink": "#ffffff",
        "muted": "#d5d9e0",
        "shadow": "#0b0d10",
        "title_font": "bahn",
        "light": False,
        "ambient": 0.8,
    },
    "daylight": {
        "bg": ["#fff6e9", "#ffd9c2"],
        "primary": "#e11d48",
        "secondary": "#2563eb",
        "accent": "#f59e0b",
        "ink": "#111827",
        "muted": "#334155",
        "shadow": "#fff7ed",
        "title_font": "segoe",
        "light": True,
        "ambient": 0.45,
    },
}

SCENES = [
    "title",
    "horizon",
    "space",
    "tunnel",
    "city",
    "machine",
    "speed",
    "waves",
    "particles",
    "outro",
]

SCENE_HELP = {
    "title": "Opening title card over a themed animated background.",
    "horizon": "Retro sun, neon perspective grid and mountain skyline (synthwave).",
    "space": "Starfield, nebula glow and a shaded ringed planet.",
    "tunnel": "Rotating geometric light rings rushing toward the camera.",
    "city": "Parallax skyline with lit windows, moon and rain.",
    "machine": "Glowing rotating gears and HUD rings.",
    "speed": "Light trails, perspective road and a sweeping speedometer.",
    "waves": "Layered glowing sine-wave ridges under a moon/sun.",
    "particles": "Floating bokeh particles and orbit rings; good for a quote.",
    "outro": "Closing logo lockup with title and tagline.",
}

STYLE_QUICK_SCENES = {
    "synthwave": ["title", "horizon", "speed", "outro"],
    "cosmic": ["title", "space", "particles", "outro"],
    "automotive": ["title", "speed", "machine", "outro"],
    "noir": ["title", "city", "particles", "outro"],
    "nature": ["title", "waves", "particles", "outro"],
    "tech": ["title", "tunnel", "machine", "outro"],
    "minimal": ["title", "particles", "tunnel", "outro"],
    "daylight": ["title", "waves", "particles", "outro"],
}

STYLE_TAGLINES = {
    "synthwave": "A NEON DREAM IN MOTION",
    "cosmic": "BEYOND THE KNOWN",
    "automotive": "BUILT FOR THE OPEN ROAD",
    "noir": "EVERY SHADOW TELLS A STORY",
    "nature": "WHERE THE WILD BREATHES",
    "tech": "THE FUTURE, RENDERED LOCALLY",
    "minimal": "LESS NOISE. MORE SIGNAL.",
    "daylight": "A BRIGHTER POINT OF VIEW",
}

MAX_SHOTS = 6
MIN_SHOT = 1.0
MAX_SHOT = 6.0
MAX_TOTAL = 30.0
DEFAULT_WIDTH = 1280
DEFAULT_HEIGHT = 720
DEFAULT_FPS = 24


class PlanError(ValueError):
    """Raised when a clip plan is invalid."""


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:48] or "clip"


def _clean_text(value, limit: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, (str, int, float)):
        raise PlanError("text/subtitle must be strings")
    text = " ".join(str(value).replace("\n", " ").split())
    return text[:limit]


def _number(value, name: str, default: float | None = None) -> float:
    if value is None and default is not None:
        return float(default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PlanError(f"{name} must be a number")
    return float(value)


def normalize_plan(raw: dict, base_dir: Path | None = None) -> dict:
    """Validate and normalize a plan dict into the renderer's canonical shape."""
    if not isinstance(raw, dict):
        raise PlanError("plan must be a JSON object")

    style = str(raw.get("style") or "synthwave").strip().lower()
    if style not in THEMES:
        raise PlanError(f"unknown style '{style}'. Valid styles: {', '.join(STYLES)}")

    width = int(_number(raw.get("width"), "width", DEFAULT_WIDTH))
    height = int(_number(raw.get("height"), "height", DEFAULT_HEIGHT))
    fps = int(_number(raw.get("fps"), "fps", DEFAULT_FPS))
    if not (640 <= width <= 1920 and 360 <= height <= 1080 and width % 16 == 0 and height % 16 == 0):
        raise PlanError("width/height must be multiples of 16, between 640x360 and 1920x1080")
    if not (12 <= fps <= 30):
        raise PlanError("fps must be between 12 and 30")

    title = _clean_text(raw.get("title"), 60) or "UNTITLED"
    subtitle = _clean_text(raw.get("subtitle"), 90)

    shots_raw = raw.get("shots")
    if not isinstance(shots_raw, list) or not shots_raw:
        raise PlanError("shots must be a non-empty list")
    if len(shots_raw) > MAX_SHOTS:
        raise PlanError(f"too many shots ({len(shots_raw)}). Maximum is {MAX_SHOTS}")

    shots = []
    for i, item in enumerate(shots_raw):
        if not isinstance(item, dict):
            raise PlanError(f"shot {i + 1} must be an object")
        scene = str(item.get("scene") or item.get("type") or "").strip().lower()
        if scene not in SCENES:
            raise PlanError(f"shot {i + 1}: unknown scene '{scene}'. Valid scenes: {', '.join(SCENES)}")
        duration = _number(item.get("duration"), f"shot {i + 1} duration", 3.0)
        duration = max(MIN_SHOT, min(MAX_SHOT, duration))
        shot = {
            "scene": scene,
            "duration": round(duration, 3),
            "text": _clean_text(item.get("text"), 64),
            "subtitle": _clean_text(item.get("subtitle"), 110),
        }
        shots.append(shot)

    timeline = build_timeline(shots, fps)
    if timeline["total"] > MAX_TOTAL:
        raise PlanError(f"clip is too long ({timeline['total']:.1f}s). Keep the total at or under {MAX_TOTAL:.0f}s")

    return {
        "title": title,
        "subtitle": subtitle,
        "style": style,
        "width": width,
        "height": height,
        "fps": fps,
        "music": bool(raw.get("music", True)),
        "shots": shots,
        "_timeline": timeline,
    }


def build_timeline(shots: list[dict], fps: int, crossfade: float = 0.45) -> dict:
    """Compute shot start times, frame count and total duration with dissolves."""
    starts = []
    cursor = 0.0
    for i, shot in enumerate(shots):
        starts.append(round(cursor, 4))
        if i < len(shots) - 1:
            cursor += shot["duration"] - crossfade
        else:
            cursor += shot["duration"]
    total = round(cursor, 4)
    return {
        "starts": starts,
        "total": total,
        "frames": max(1, int(round(total * fps))),
        "crossfade": crossfade,
    }


def compose_quick_plan(
    idea: str,
    style: str = "synthwave",
    title: str | None = None,
    subtitle: str | None = None,
    duration: float = 10.0,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    fps: int = DEFAULT_FPS,
    music: bool = True,
) -> dict:
    """Build a 4-shot plan from a one-line idea without needing an LLM."""
    style = (style or "synthwave").strip().lower()
    if style not in THEMES:
        raise PlanError(f"unknown style '{style}'. Valid styles: {', '.join(STYLES)}")

    idea = " ".join((idea or "").split())
    if not idea:
        idea = STYLE_TAGLINES[style].capitalize()
    if not title:
        words = re.sub(r"[^A-Za-z0-9 ]+", " ", idea).split()[:4]
        title = " ".join(words).upper() if words else style.upper()
    title = _clean_text(title, 60)
    tagline = _clean_text(subtitle or STYLE_TAGLINES[style], 90)

    duration = max(5.0, min(MAX_TOTAL, float(duration)))
    elements = STYLE_QUICK_SCENES[style]
    # Title and outro get 20% each; the two feature scenes share the rest.
    feature_total = duration * 0.60 + 0.45 * 3  # dissolves are counted once
    raw = [duration * 0.20 + 0.45, feature_total / 2, feature_total / 2, duration * 0.20 + 0.45]
    # The first / last shots are never shorter than 2s and never longer than 5s.
    raw[0] = max(2.0, min(5.0, raw[0]))
    raw[3] = raw[0]
    raw[1] = raw[2] = (duration + 0.45 * 3 - raw[0] - raw[3]) / 2
    if raw[1] > MAX_SHOT:
        raw[1] = raw[2] = MAX_SHOT

    shots = []
    for i, scene in enumerate(elements):
        entry = {"scene": scene, "duration": round(max(MIN_SHOT, raw[i]), 3), "text": "", "subtitle": ""}
        if scene == "title":
            entry["text"] = title
            entry["subtitle"] = tagline
        elif scene == "outro":
            entry["text"] = title
            entry["subtitle"] = "A SONNET LOCAL FILM"
        elif scene == "particles" and style in ("cosmic", "noir", "nature", "minimal", "daylight"):
            entry["text"] = tagline[:40].upper() if len(tagline) <= 40 else ""
        shots.append(entry)

    return normalize_plan(
        {
            "title": title,
            "subtitle": tagline,
            "style": style,
            "width": width,
            "height": height,
            "fps": fps,
            "music": music,
            "shots": shots,
        }
    )


def plan_from_file(path: str | Path) -> dict:
    path = Path(path)
    if not path.exists():
        raise PlanError(f"plan file not found: {path}")
    text = path.read_text(encoding="utf-8-sig").strip()
    # Be forgiving if a model wrapped the JSON in a markdown fence.
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, flags=re.S | re.I)
    if fence:
        text = fence.group(1)
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise PlanError(f"invalid JSON in {path.name}: {exc}") from exc
    return normalize_plan(raw, base_dir=path.parent)


def schema_help() -> str:
    example = {
        "title": "MIDNIGHT DRIVE",
        "subtitle": "A neon odyssey",
        "style": "synthwave",
        "width": 1280,
        "height": 720,
        "fps": 24,
        "music": True,
        "shots": [
            {"scene": "title", "text": "MIDNIGHT DRIVE", "subtitle": "A neon odyssey", "duration": 2.5},
            {"scene": "horizon", "text": "CHASE THE LIGHT", "duration": 3.5},
            {"scene": "speed", "subtitle": "NO SPEED LIMIT", "duration": 3.5},
            {"scene": "outro", "text": "SONNET STUDIO", "subtitle": "MADE LOCALLY", "duration": 2.0},
        ],
    }
    lines = [
        "PLAN JSON",
        "=========",
        json.dumps(example, indent=2),
        "",
        f"styles ({len(STYLES)}): " + ", ".join(STYLES),
        f"scenes ({len(SCENES)}):",
    ]
    for name in SCENES:
        lines.append(f"  - {name}: {SCENE_HELP[name]}")
    quick = {k: " -> ".join(v) for k, v in STYLE_QUICK_SCENES.items()}
    lines += [
        "",
        "rules:",
        f"  - 1 to {MAX_SHOTS} shots; each duration {MIN_SHOT:.0f}-{MAX_SHOT:.0f}s; total <= {MAX_TOTAL:.0f}s.",
        "  - Every shot needs a valid 'scene'. 'text' and 'subtitle' are optional.",
        "  - title/outro/particles show text centered; other scenes show text as a lower-third caption.",
        "  - width/height default 1280x720, fps default 24, music default true.",
        "",
        "quick-mode scene chains:",
    ]
    lines += [f"  - {style}: {chain}" for style, chain in quick.items()]
    return "\n".join(lines)
