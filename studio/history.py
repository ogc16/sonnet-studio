"""Searchable local history library for Sonnet Studio runs.

Stores each completed run as a JSON record (JSONL index + per-run JSON) so
shots can be found later by prompt, style, title, seed, model, or file path,
and renders a browsable HTML gallery. Mirrors Open-Higgsfield's history pattern.
"""

from __future__ import annotations

import html
import json
import time
from pathlib import Path
from typing import Any

DEFAULT_HISTORY_DIR = Path("output") / "history"
INDEX_NAME = "runs.jsonl"


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime())


def history_dir(base: str | Path | None = None) -> Path:
    d = Path(base) if base else DEFAULT_HISTORY_DIR
    d.mkdir(parents=True, exist_ok=True)
    return d


def index_path(base: str | Path | None = None) -> Path:
    return history_dir(base) / INDEX_NAME


def _safe_json(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _safe_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe_json(v) for v in value]
    return value


def append_run(record: dict, base: str | Path | None = None) -> Path:
    d = history_dir(base)
    rec = _safe_json(record)
    rec.setdefault("created_at", _now_iso())
    run_id = rec.get("run_id") or time.strftime("%Y%m%d-%H%M%S")
    rec["run_id"] = run_id
    run_path = d / f"{run_id}.json"
    run_path.write_text(json.dumps(rec, indent=2, ensure_ascii=False), encoding="utf-8")
    with index_path(d).open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return run_path


def load_runs(base: str | Path | None = None) -> list[dict]:
    p = index_path(base)
    if not p.exists():
        d = Path(base) if base else DEFAULT_HISTORY_DIR
        if not d.exists():
            return []
        runs = []
        for fp in sorted(d.glob("*.json")):
            if fp.name == INDEX_NAME:
                continue
            try:
                runs.append(json.loads(fp.read_text(encoding="utf-8")))
            except Exception:
                continue
        return runs
    runs: list[dict] = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            runs.append(json.loads(line))
        except Exception:
            continue
    return runs


def _haystack(run: dict) -> str:
    parts = [
        run.get("run_id", ""),
        run.get("title", ""),
        run.get("style", ""),
        run.get("idea", ""),
        run.get("out", ""),
        run.get("poster", ""),
        run.get("mode", ""),
        str(run.get("base_seed", "")),
        str(run.get("consistency", "")),
    ]
    for shot in run.get("shots", []) or []:
        if isinstance(shot, dict):
            parts.extend(str(shot.get(k, "")) for k in (
                "prompt", "caption", "text", "seed", "image", "keyframe",
                "start_frame", "end_frame", "start_image_url", "end_image_url",
                "role", "reference_role", "negative_prompt",
            ))
            if shot.get("seed") is not None:
                parts.append(f"seed={shot['seed']}")
            if shot.get("prompt"):
                parts.append(f"prompt={shot['prompt']}")
    return "\n".join(parts).lower()


def search_runs(query: str = "", *, base: str | Path | None = None, limit: int = 20) -> list[dict]:
    # Multi-word AND matching, like Open-Higgsfield's history search.
    words = [w for w in (query or "").strip().lower().split() if w]
    runs = list(reversed(load_runs(base)))
    if words:
        runs = [r for r in runs if all(w in _haystack(r) for w in words)]
    return runs[: max(1, int(limit))]


def write_gallery(query: str = "", *, base: str | Path | None = None, limit: int = 60) -> Path:
    """Write a self-contained, searchable HTML history gallery."""
    d = history_dir(base)
    runs = search_runs(query, base=d, limit=limit)
    cards = []
    for run in runs:
        rows = []
        for i, shot in enumerate(run.get("shots") or [], 1):
            if not isinstance(shot, dict):
                continue
            prompt = html.escape(str(shot.get("prompt") or shot.get("caption") or shot.get("text") or ""))
            seed = html.escape(str(shot.get("seed", "n/a")))
            role = html.escape(str(shot.get("reference_role") or shot.get("role") or shot.get("scene") or "shot"))
            keyframe = shot.get("keyframe") or shot.get("image") or ""
            start = shot.get("start_frame") or ""
            end = shot.get("end_frame") or ""
            img_tag = ""
            if keyframe and Path(str(keyframe)).is_file():
                img_tag = f'<img src="{html.escape(Path(str(keyframe)).as_uri())}" alt="keyframe {i}" loading="lazy">'
            start_name = html.escape(Path(str(start)).name) if start else "-"
            end_name = html.escape(Path(str(end)).name) if end else "-"
            rows.append(
                f'<div class="shot">{img_tag}<div class="meta">'
                f'<b>Shot {i}</b> <span class="tag">{role}</span> <span class="seed">seed={seed}</span>'
                f'<div class="prompt">{prompt}</div>'
                f'<div class="frames">start: {start_name} &rarr; end: {end_name}</div>'
                f'</div></div>'
            )
        poster = run.get("poster") or ""
        poster_tag = (
            f'<img class="poster" src="{html.escape(Path(poster).as_uri())}" alt="poster" loading="lazy">'
            if poster and Path(poster).is_file() else ""
        )
        cards.append(
            f'<article>{poster_tag}<h2>{html.escape(str(run.get("title") or "(untitled)"))}</h2>'
            f'<div class="runmeta">{html.escape(str(run.get("run_id", "")))} | '
            f'style={html.escape(str(run.get("style", "?")))} | mode={html.escape(str(run.get("mode", "?")))} | '
            f'consistency={html.escape(str(run.get("consistency", "n/a")))} | '
            f'base_seed={html.escape(str(run.get("base_seed", "n/a")))}</div>'
            f'<div class="out">{html.escape(str(run.get("out") or ""))}</div>'
            f'<div class="shots">{"".join(rows)}</div></article>'
        )
    css = (
        "body{background:#0b0e14;color:#e6e9f0;font:14px/1.5 system-ui,Segoe UI,sans-serif;margin:24px}"
        "h1{margin:0 0 6px;font-size:22px}header{color:#9aa5b8;margin-bottom:20px}"
        "article{background:#141925;border:1px solid #283044;border-radius:10px;padding:16px;margin:0 0 18px}"
        "h2{margin:0 0 4px;font-size:17px}.runmeta,.out{color:#9aa5b8;font-size:12px;word-break:break-all}"
        ".poster{width:100%;max-width:480px;border-radius:6px;display:block;margin:8px 0}"
        ".shots{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:12px;margin-top:14px}"
        ".shot{background:#0f1420;border:1px solid #283044;border-radius:8px;overflow:hidden}"
        ".shot img{width:100%;height:130px;object-fit:cover;display:block;background:#05070a}"
        ".meta{padding:8px}.tag{color:#22d3ee;font-size:11px}.seed{color:#fbbf24;font-size:11px}"
        ".prompt{margin-top:4px;font-size:12px;color:#dbe4f5}"
        ".frames{margin-top:4px;font-size:11px;color:#7e8ca5;word-break:break-all}"
    )
    page = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<title>Sonnet Studio - History Gallery</title><style>' + css + '</style></head><body>'
        '<h1>Sonnet Studio - History Gallery</h1>'
        '<header>Completed runs with locked keyframes, start/end frame roles, exact prompts and seeds. Query: '
        + html.escape(query or "(all)") + '</header>'
        + ("".join(cards) if cards else "<p>No runs found.</p>")
        + '</body></html>'
    )
    out = d / "gallery.html"
    out.write_text(page, encoding="utf-8")
    return out


def format_run(run: dict) -> str:
    shots = run.get("shots") or []
    shot_lines = []
    for i, s in enumerate(shots, 1):
        if not isinstance(s, dict):
            continue
        role = s.get("reference_role") or s.get("role") or s.get("scene") or "shot"
        seed = s.get("seed")
        img = s.get("keyframe") or s.get("image") or ""
        prompt = (s.get("prompt") or s.get("caption") or s.get("text") or "").strip()
        prompt = (prompt[:72] + "...") if len(prompt) > 75 else prompt
        meta = f"seed={seed}" if seed is not None else "seed=n/a"
        if s.get("start_frame"):
            meta += f" start={Path(str(s['start_frame'])).name}"
        if s.get("end_frame"):
            meta += f" end={Path(str(s['end_frame'])).name}"
        if img:
            meta += f" img={Path(str(img)).name}"
        line = f"  {i}. [{role}] {meta}"
        if prompt:
            line += f" | {prompt}"
        shot_lines.append(line)
    head = (
        f"- {run.get('run_id', '?')} | {run.get('title', '(untitled)')} | style={run.get('style', '?')} "
        f"| mode={run.get('mode', '?')} | consistency={run.get('consistency', 'n/a')} | out={run.get('out', '')}"
    )
    if run.get("poster"):
        head += f" | poster={run.get('poster')}"
    return "\n".join([head] + shot_lines)
