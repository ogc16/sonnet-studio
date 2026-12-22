"""Bridge to Open-Higgsfield local capabilities.

This lets sonnet-studio reuse Open-Higgsfield's local engine/model installs
(stable-diffusion.cpp sd-cli, downloaded GGUF models, ffmpeg) when they exist.
It is optional: sonnet-studio still works standalone.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Optional

DEFAULT_OH_DIR = Path(r"C:\Users\user\OneDrive\Desktop\pr\Open-Higgsfield")


def _localappdata() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))


def find_open_higgsfield(explicit: str | None = None) -> Optional[Path]:
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    env = os.environ.get("OPEN_HIGGSFIELD_DIR") or os.environ.get("OH_DIR")
    if env:
        candidates.append(Path(env))
    candidates += [
        DEFAULT_OH_DIR,
        Path.cwd() / "Open-Higgsfield",
        Path.cwd().parent / "Open-Higgsfield",
    ]
    for c in candidates:
        if c.is_dir() and (c / "localgen" / "__init__.py").is_file():
            return c.resolve()
    return None


def find_sd_cli(explicit: str | None = None, oh_dir: Path | None = None) -> Optional[Path]:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    for env in ("SONNET_SD_CLI", "SD_CLI"):
        val = os.environ.get(env)
        if val:
            candidates.append(Path(val))

    # sonnet-studio default location
    candidates.append(_localappdata() / "sonnet-studio" / "sd.cpp" / "sd-cli.exe")
    candidates.append(_localappdata() / "sonnet-studio" / "sd.cpp" / "sd.exe")

    # Open-Higgsfield locations
    oh = oh_dir or find_open_higgsfield()
    if oh:
        candidates.append(oh / "engine-prebuilt" / "sd-cli.exe")
        candidates.append(oh / "engine-prebuilt" / "sd-cli")
        candidates.append(oh / "engine" / "build" / "bin" / "sd-cli.exe")
        candidates.append(oh / "engine" / "build" / "bin" / "sd-cli")

    # PATH
    for name in ("sd-cli", "sd-cli.exe", "sd"):
        which = shutil.which(name)
        if which:
            candidates.append(Path(which))

    for c in candidates:
        if c.is_file():
            return c.resolve()
    return None


def find_ffmpeg(explicit: str | None = None) -> Optional[Path]:
    if explicit:
        p = Path(explicit)
        return p if p.is_file() else None
    which = shutil.which("ffmpeg")
    if which:
        return Path(which)
    # imageio-ffmpeg fallback handled by caller
    return None


def _model_dirs(oh_dir: Path | None = None) -> list[Path]:
    dirs: list[Path] = []
    env = os.environ.get("MODELS_DIR")
    if env:
        dirs.append(Path(env))
    dirs.append(_localappdata() / "sonnet-studio" / "models-sd")
    oh = oh_dir or find_open_higgsfield()
    if oh:
        dirs.append(oh / "models")
        dirs.append(oh / "models" / "shared")
    # also common local HF cache isn't scanned (too noisy)
    # de-dupe while preserving order
    out = []
    seen = set()
    for d in dirs:
        key = str(d).lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(d)
    return out


def find_sd_model(explicit: str | None = None, oh_dir: Path | None = None) -> Optional[Path]:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    for env in ("SONNET_SD_MODEL", "SD_MODEL"):
        val = os.environ.get(env)
        if val:
            candidates.append(Path(val))

    preferred_names = [
        "stable-diffusion-v1-5-pruned-emaonly-Q4_0.gguf",
        "stable-diffusion-v1-5-pruned-emaonly-Q4_1.gguf",
        "sd_turbo.safetensors",
        "sd-v1-5.safetensors",
        "DreamShaper_8_pruned.safetensors",
        "Realistic_Vision_V5.1_fp16-no-ema.safetensors",
    ]
    for d in _model_dirs(oh_dir):
        for name in preferred_names:
            candidates.append(d / name)
        if d.is_dir():
            for p in sorted(d.glob("*.gguf")):
                candidates.append(p)
            for p in sorted(d.glob("*.safetensors")):
                candidates.append(p)
            # OH stores models under named folders
            for p in sorted(d.glob("*/*.gguf")):
                candidates.append(p)
            for p in sorted(d.glob("*/*.safetensors")):
                candidates.append(p)

    for c in candidates:
        try:
            if c.is_file() and c.stat().st_size > 50 * 1024 * 1024:
                return c.resolve()
        except OSError:
            continue
    return None


def list_local_image_models(oh_dir: Path | None = None) -> list[dict]:
    """List plausible local image models (sd1.5/sdxl/gguf/safetensors) found on disk."""
    found: list[dict] = []
    seen: set[str] = set()
    for d in _model_dirs(oh_dir):
        if not d.is_dir():
            continue
        for pattern in ("*.gguf", "*.safetensors", "*/*.gguf", "*/*.safetensors"):
            for p in d.glob(pattern):
                try:
                    if not p.is_file():
                        continue
                    size = p.stat().st_size
                except OSError:
                    continue
                if size < 50 * 1024 * 1024:
                    continue
                key = str(p.resolve()).lower()
                if key in seen:
                    continue
                seen.add(key)
                found.append({"name": p.name, "path": str(p.resolve()), "size_mb": round(size / (1024 * 1024), 1)})
    found.sort(key=lambda x: (-(x["size_mb"]), x["name"].lower()))
    return found


def describe_integration(oh_dir: Path | None = None) -> dict:
    oh = oh_dir or find_open_higgsfield()
    cli = find_sd_cli(oh_dir=oh)
    model = find_sd_model(oh_dir=oh)
    ffmpeg = find_ffmpeg()
    models = list_local_image_models(oh)
    return {
        "open_higgsfield": str(oh) if oh else None,
        "sd_cli": str(cli) if cli else None,
        "sd_model": str(model) if model else None,
        "ffmpeg": str(ffmpeg) if ffmpeg else None,
        "image_models_found": len(models),
        "image_models": models[:10],
    }
