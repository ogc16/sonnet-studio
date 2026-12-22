"""Local image generation for Sonnet Studio (stable-diffusion.cpp).

Generates still images on CPU using sd-cli.exe + a GGUF/safetensors SD model.
This is intentionally simple and dependency-free (subprocess only).

It can auto-discover Open-Higgsfield's local engine/models when available.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from oh_bridge import find_open_higgsfield, find_sd_cli as _find_sd_cli_bridge, find_sd_model as _find_sd_model_bridge, describe_integration

DEFAULT_MODEL_NAMES = [
    "stable-diffusion-v1-5-pruned-emaonly-Q4_0.gguf",
    "stable-diffusion-v1-5-pruned-emaonly-Q4_1.gguf",
    "sd_turbo.safetensors",
    "sd-v1-5.safetensors",
]


def _localappdata() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))


def find_sd_cli(explicit: str | None = None) -> Path | None:
    # Keep backward-compatible behavior but prefer bridge discovery.
    p = _find_sd_cli_bridge(explicit=explicit)
    if p:
        return p
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    env = os.environ.get("SONNET_SD_CLI")
    if env:
        candidates.append(Path(env))
    candidates += [
        _localappdata() / "sonnet-studio" / "sd.cpp" / "sd-cli.exe",
        _localappdata() / "sonnet-studio" / "sd.cpp" / "sd.exe",
    ]
    which = shutil.which("sd-cli") or shutil.which("sd")
    if which:
        candidates.append(Path(which))
    for c in candidates:
        if c.is_file():
            return c
    return None


def find_sd_model(explicit: str | None = None) -> Path | None:
    p = _find_sd_model_bridge(explicit=explicit)
    if p:
        return p
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    env = os.environ.get("SONNET_SD_MODEL")
    if env:
        candidates.append(Path(env))
    base = _localappdata() / "sonnet-studio" / "models-sd"
    for name in DEFAULT_MODEL_NAMES:
        candidates.append(base / name)
    if base.is_dir():
        for p in sorted(base.glob("*.gguf")):
            candidates.append(p)
        for p in sorted(base.glob("*.safetensors")):
            candidates.append(p)
    for c in candidates:
        if c.is_file():
            return c
    return None


def sd_doctor() -> dict:
    cli = find_sd_cli()
    model = find_sd_model()
    info = describe_integration()
    return {
        "sd_cli": str(cli) if cli else None,
        "sd_model": str(model) if model else None,
        "ready": bool(cli and model),
        "open_higgsfield": info.get("open_higgsfield"),
        "image_models_found": info.get("image_models_found", 0),
    }


def generate_image(
    *,
    prompt: str,
    negative: str = "",
    out_path: Path,
    width: int = 512,
    height: int = 512,
    steps: int = 16,
    cfg: float = 7.0,
    seed: int = 42,
    sampling: str = "euler_a",
    threads: int = 0,
    sd_cli: str | Path | None = None,
    sd_model: str | Path | None = None,
    timeout: int = 1200,
    extra_args: list[str] | None = None,
    init_image: str | Path | None = None,
    strength: float | None = None,
    control_image: str | Path | None = None,
    control_strength: float | None = None,
) -> Path:
    cli = Path(sd_cli) if sd_cli else find_sd_cli()
    model = Path(sd_model) if sd_model else find_sd_model()
    if not cli or not cli.is_file():
        oh = find_open_higgsfield()
        hint = f" Open-Higgsfield detected at {oh} but no sd-cli was found there." if oh else ""
        raise RuntimeError(
            "sd-cli.exe not found. Install stable-diffusion.cpp to "
            f"{_localappdata() / 'sonnet-studio' / 'sd.cpp'} or set SONNET_SD_CLI." + hint
        )
    if not model or not model.is_file():
        oh = find_open_higgsfield()
        hint = f" Open-Higgsfield detected at {oh}; you can point --real-model to one of its models." if oh else ""
        raise RuntimeError(
            "No SD model found. Download a GGUF/safetensors model to "
            f"{_localappdata() / 'sonnet-studio' / 'models-sd'} or set SONNET_SD_MODEL." + hint
        )

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        str(cli),
        "-m", str(model),
        "-p", prompt,
        "-n", negative,
        "-W", str(int(width)),
        "-H", str(int(height)),
        "--steps", str(int(steps)),
        "--cfg-scale", str(float(cfg)),
        "-s", str(int(seed)),
        "--sampling-method", sampling,
        "-o", str(out_path),
    ]
    if threads and threads > 0:
        cmd += ["-t", str(int(threads))]
    if init_image:
        cmd += ["-i", str(Path(init_image))]
        if strength is not None:
            cmd += ["--strength", str(float(strength))]
    if control_image:
        cmd += ["--control-image", str(Path(control_image))]
        if control_strength is not None:
            cmd += ["--control-strength", str(float(control_strength))]
    if extra_args:
        cmd += list(extra_args)

    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=timeout,
    )
    if proc.returncode != 0 or not out_path.exists():
        tail = (proc.stdout or "").strip()
        tail = tail[-2000:] if len(tail) > 2000 else tail
        raise RuntimeError(
            f"sd-cli failed (exit {proc.returncode}) for {out_path.name}.\n{tail}"
        )
    return out_path
