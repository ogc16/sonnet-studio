# Contributing to Sonnet Studio

Thanks for helping improve Sonnet Studio. This project is a 100% local video pipeline: no cloud APIs, no API keys, and no paid services. Please keep that principle intact.

By contributing, you agree that your work is licensed under the [MIT License](LICENSE), and you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Getting set up

Requirements: Python 3.14 (3.12+ likely works), Windows/macOS/Linux, and `numpy`, `pillow`, `imageio-ffmpeg`.

```powershell
pip install numpy pillow imageio-ffmpeg
python studio\make_video.py --doctor
python studio\make_video.py --validate plans\example-midnight-drive.json
```

Optional local extras (real-photo mode only): `sd-cli` (stable-diffusion.cpp) and a GGUF/safetensors SD model. See `README.md` → Technical Reference §4 and §13.

Optional Docker build:

```powershell
docker build -t sonnet-studio .
docker run --rm -v "$PWD/output:/app/output" sonnet-studio --doctor
```

## Before you open a PR

1. **Check existing Discussions.** For new styles, scenes, consistency strategies, or major architecture changes, open a Discussion first so the design is agreed before code.
2. **Keep core dependencies lean.** `studio/` uses only NumPy, Pillow, and `imageio-ffmpeg` (bundled FFmpeg). Avoid adding runtime packages; optional integrations belong behind discovery in `studio/oh_bridge.py`.
3. **Do not commit generated media.** `output/` is gitignored. Never commit MP4s, posters, keyframes, `.env`, or history JSON.
4. **Keep the plan contract stable.** Changes to `config.normalize_plan()` or `build_timeline()` must respect the documented bounds (1–6 shots, 1–6 s per shot, ≤30 s total, 640×360–1920×1080 multiples of 16, 12–30 fps) and update `--schema`.
5. **Preserve shot-consistency invariants.** In real mode, every shot must have a locked keyframe, `shot[i].end_frame == shot[i+1].start_frame`, and full exact `prompt`/`seed`/`input_references` recorded in history.

## Verification checklist

Run these before submitting:

```powershell
python -m py_compile studio\*.py
python studio\make_video.py --doctor
python studio\make_video.py --validate plans\example-midnight-drive.json
python studio\make_video.py --quick --style synthwave --idea "smoke test" --duration 5 --width 640 --height 368 --fps 12 --out output\smoke.mp4
python studio\make_video.py --history --history-limit 5
```

If you touch `--real`, `generate_real_images()`, or `RealRenderer`, also verify framing consistency (grayscale/histogram correlation between adjacent locked keyframes), the `end_frame == next start_frame` chain, and that history/gallery show the exact prompts and seeds. See `README.md` → Technical Reference §18 for copy-paste commands.

## Documentation

The full Technical Reference and all UML diagrams live inline in `README.md`, with standalone mirrors in `docs/TECHNICAL_REFERENCE.md` and `docs/UML.md`. If you change CLI flags, plan fields, frame roles, history schema, or architecture, update **both** the README sections and the matching `docs/` file so they stay identical.

## Pull requests

- Branch from `main`, keep changes focused, and describe the motivation and verification results in the PR.
- Reference any related Discussion or issue.
- Maintainers may ask for a quick render or history output to confirm behavior.

## Reporting security issues

Do not post credentials, private keys, or vulnerability details in public issues. Report them privately to the maintainer via GitHub at https://github.com/ogc16.
