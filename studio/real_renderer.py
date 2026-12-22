"""Ken Burns / cinematic renderer for AI-generated stills.

Takes locally generated images and turns them into an animated video with
slow pans/zooms, crossfades, title/outro cards, grain and vignette.
"""

from __future__ import annotations

import math
import os
import random
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from config import THEMES

FONT_DIR = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
FONT_FILES = {
    "impact": ["impact.ttf", "segoeuib.ttf", "arialbd.ttf"],
    "georgia": ["georgiab.ttf", "georgia.ttf", "segoeuib.ttf"],
    "bahn": ["bahnschrift.ttf", "segoeuib.ttf", "arialbd.ttf"],
    "segoe": ["segoeuib.ttf", "arialbd.ttf", "seguisb.ttf"],
    "segoeui": ["segoeui.ttf", "seguisb.ttf", "arial.ttf"],
    "consola": ["consola.ttf", "segoeui.ttf", "arial.ttf"],
}


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def _smooth(x: float) -> float:
    x = _clamp01(x)
    return x * x * (3.0 - 2.0 * x)


def _ease_out(x: float) -> float:
    x = _clamp01(x)
    return 1.0 - (1.0 - x) ** 3


def _rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return tuple(int(h[i : i + 2], 16) for i in (0, 2, 4))


@lru_cache(maxsize=128)
def _font(kind: str, size: int):
    size = max(8, int(size))
    for name in FONT_FILES.get(kind, FONT_FILES["segoe"]):
        path = FONT_DIR / name
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                continue
    return ImageFont.load_default(size)


def _fit_cover(img: Image.Image, w: int, h: int) -> Image.Image:
    src_w, src_h = img.size
    scale = max(w / src_w, h / src_h)
    nw, nh = int(math.ceil(src_w * scale)), int(math.ceil(src_h * scale))
    img = img.resize((nw, nh), Image.Resampling.LANCZOS)
    left = (nw - w) // 2
    top = (nh - h) // 2
    return img.crop((left, top, left + w, top + h))


class RealRenderer:
    def __init__(self, plan: dict):
        self.plan = plan
        self.shots = plan["shots"]
        self.timeline = plan["_timeline"]
        self.W = int(plan["width"])
        self.H = int(plan["height"])
        self.fps = int(plan["fps"])
        self.style = plan["style"]
        self.theme = THEMES.get(self.style, THEMES["cinematic"] if "cinematic" in THEMES else THEMES["noir"])

        # Preload source images (start frame / locked keyframe) and end frames.
        self.images: list[Image.Image | None] = []
        self.end_images: list[Image.Image | None] = []
        for shot in self.shots:
            path = shot.get("start_frame") or shot.get("image")
            self.images.append(self._load(path))
            end_path = shot.get("end_frame")
            self.end_images.append(self._load(end_path) if end_path and end_path != path else None)

        # Precompute a vignette mask.
        y, x = np.ogrid[: self.H, : self.W]
        cx, cy = self.W / 2.0, self.H / 2.0
        rx, ry = self.W * 0.62, self.H * 0.62
        d = ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2
        vig = np.clip(1.0 - 0.45 * d, 0.35, 1.0).astype(np.float32)
        self._vignette = vig[..., None]

        # Grain frames (small, reusable).
        rng = np.random.default_rng(1337)
        self._grain = []
        gh, gw = max(2, self.H // 2), max(2, self.W // 2)
        for _ in range(6):
            g = rng.normal(0, 10, (gh, gw, 1)).astype(np.float32)
            g = np.array(Image.fromarray(np.clip(g[..., 0] + 128, 0, 255).astype(np.uint8), mode="L")
                         .resize((self.W, self.H), Image.Resampling.BILINEAR), dtype=np.float32)
            self._grain.append((g - 128.0)[..., None])

        self._title_kind = self.theme.get("title_font", "segoe")
        self._sub_kind = "segoeui"

    @staticmethod
    def _load(path) -> Image.Image | None:
        if path and Path(path).is_file():
            try:
                return Image.open(path).convert("RGB")
            except OSError:
                return None
        return None

    def _bg_for(self, idx: int) -> Image.Image:
        img = self.images[idx] if idx < len(self.images) else None
        if img is None:
            # dark themed fallback
            top = _rgb(self.theme["bg"][0])
            bot = _rgb(self.theme["bg"][1])
            arr = np.zeros((self.H, self.W, 3), dtype=np.uint8)
            for y in range(self.H):
                t = y / max(1, self.H - 1)
                arr[y, :, 0] = int(top[0] * (1 - t) + bot[0] * t)
                arr[y, :, 1] = int(top[1] * (1 - t) + bot[1] * t)
                arr[y, :, 2] = int(top[2] * (1 - t) + bot[2] * t)
            return Image.fromarray(arr, mode="RGB")
        return img

    def _ken_burns(self, img: Image.Image, t: float, motion: str, zoom: float = 1.12) -> Image.Image:
        """Crop/pan/zoom into the image. t in [0,1]."""
        # Work on a cover-sized base larger than output so we can move.
        base_scale = 1.18
        bw = int(self.W * base_scale)
        bh = int(self.H * base_scale)
        base = _fit_cover(img, bw, bh)

        # Motion presets.
        if motion == "zoom_in":
            z = 1.0 + (zoom - 1.0) * _smooth(t)
            px, py = 0.5, 0.5
        elif motion == "zoom_out":
            z = zoom - (zoom - 1.0) * _smooth(t)
            px, py = 0.5, 0.5
        elif motion == "pan_left":
            z = 1.06
            px = 0.58 - 0.16 * _smooth(t)
            py = 0.5
        elif motion == "pan_right":
            z = 1.06
            px = 0.42 + 0.16 * _smooth(t)
            py = 0.5
        elif motion == "pan_up":
            z = 1.06
            px = 0.5
            py = 0.58 - 0.16 * _smooth(t)
        elif motion == "pan_down":
            z = 1.06
            px = 0.5
            py = 0.42 + 0.16 * _smooth(t)
        else:
            # gentle drift
            z = 1.0 + 0.06 * _smooth(t)
            px = 0.5 + 0.04 * math.sin(t * math.pi)
            py = 0.5 - 0.02 * math.cos(t * math.pi)

        crop_w = int(self.W / z)
        crop_h = int(self.H / z)
        crop_w = max(16, min(bw, crop_w))
        crop_h = max(16, min(bh, crop_h))
        cx = int(px * (bw - crop_w))
        cy = int(py * (bh - crop_h))
        cx = max(0, min(bw - crop_w, cx))
        cy = max(0, min(bh - crop_h, cy))
        frame = base.crop((cx, cy, cx + crop_w, cy + crop_h))
        return frame.resize((self.W, self.H), Image.Resampling.LANCZOS)

    def _draw_text_center(self, draw: ImageDraw.ImageDraw, text: str, y: int, font, fill, stroke_fill=None, stroke_width=0):
        text = (text or "").strip()
        if not text:
            return
        bbox = draw.textbbox((0, 0), text, font=font, stroke_width=stroke_width)
        tw = bbox[2] - bbox[0]
        x = (self.W - tw) // 2
        draw.text((x, y), text, font=font, fill=fill, stroke_width=stroke_width, stroke_fill=stroke_fill)

    def _draw_title_card(self, base: Image.Image, shot: dict, local_t: float, duration: float, outro: bool = False) -> Image.Image:
        # Darken/blur the background image for legibility.
        bg = base.filter(ImageFilter.GaussianBlur(radius=6)).copy()
        overlay = Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        # soft gradient scrim
        for y in range(self.H):
            a = int(110 + 70 * (abs(y - self.H * 0.52) / (self.H * 0.52)))
            od.line([(0, y), (self.W, y)], fill=(0, 0, 0, max(0, min(200, a))))
        bg = Image.alpha_composite(bg.convert("RGBA"), overlay).convert("RGB")

        draw = ImageDraw.Draw(bg)
        accent = _rgb(self.theme.get("accent", "#ffb36b"))
        fg = _rgb(self.theme.get("fg", "#ffffff"))
        dim = _rgb(self.theme.get("dim", "#d0d0d0"))

        title = (shot.get("text") or self.plan.get("title") or "").upper()
        subtitle = (shot.get("caption") or self.plan.get("subtitle") or "").strip()
        if outro and not shot.get("text"):
            title = (self.plan.get("title") or "THE END").upper()
        if outro and not shot.get("caption"):
            subtitle = shot.get("caption") or "A Sonnet Studio film"

        # Animate in.
        appear = _ease_out(local_t / max(0.1, min(1.0, duration * 0.35)))
        y_title = int(self.H * (0.42 if not outro else 0.44) + (1 - appear) * 24)
        y_sub = y_title + int(self.H * 0.11)

        title_font = _font(self._title_kind, max(28, int(self.H * 0.11)))
        sub_font = _font(self._sub_kind, max(14, int(self.H * 0.032)))

        # Accent line
        line_w = int(self.W * (0.10 + 0.18 * appear))
        lx = (self.W - line_w) // 2
        ly = y_title - int(self.H * 0.05)
        draw.rectangle([lx, ly, lx + line_w, ly + max(2, self.H // 180)], fill=accent)

        self._draw_text_center(draw, title, y_title, title_font, fill=fg, stroke_fill=(0, 0, 0), stroke_width=max(2, self.H // 220))
        if subtitle and (local_t > 0.25 or duration < 1.0):
            alpha = _clamp01((local_t - 0.25) / 0.5)
            sub_col = tuple(int(dim[i] * alpha + 20 * (1 - alpha)) for i in range(3))
            self._draw_text_center(draw, subtitle.upper() if len(subtitle) < 48 else subtitle, y_sub, sub_font, fill=sub_col)

        # Small footer label
        if not outro:
            foot = _font(self._sub_kind, max(10, int(self.H * 0.02)))
            self._draw_text_center(draw, "AI-DIRECTED  •  LOCAL  •  PHOTOREAL STILLS", int(self.H * 0.86), foot, fill=(170, 170, 170))
        return bg

    def _draw_caption(self, img: Image.Image, caption: str, local_t: float, duration: float) -> Image.Image:
        caption = (caption or "").strip()
        if not caption:
            return img
        base = img.convert("RGBA")
        overlay = Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
        d = ImageDraw.Draw(overlay)
        pad = int(self.H * 0.04)
        font = _font(self._sub_kind, max(14, int(self.H * 0.032)))
        bbox = d.textbbox((0, 0), caption, font=font, stroke_width=2)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        box_w = min(self.W - pad * 2, tw + pad * 2)
        box_h = th + pad
        x0 = (self.W - box_w) // 2
        y0 = int(self.H * 0.78)
        appear = _clamp01(local_t / 0.4)
        a = int(150 * appear)
        d.rounded_rectangle([x0, y0, x0 + box_w, y0 + box_h], radius=max(6, self.H // 60), fill=(0, 0, 0, a))
        d.text((x0 + (box_w - tw) // 2, y0 + (box_h - th) // 2 - 2), caption, font=font, fill=(240, 240, 240, int(255 * appear)), stroke_width=2, stroke_fill=(0, 0, 0, int(220 * appear)))
        return Image.alpha_composite(base, overlay).convert("RGB")

    def _apply_grade(self, arr: np.ndarray, frame_idx: int) -> np.ndarray:
        # subtle contrast/S-curve + warm/cool tint from theme
        x = arr.astype(np.float32) / 255.0
        # contrast
        x = (x - 0.5) * 1.08 + 0.5
        # mild S curve
        x = x + (x - x * x) * (x - 0.5) * 0.25
        # tint
        accent = np.array(_rgb(self.theme.get("accent", "#ffb36b")), dtype=np.float32) / 255.0
        tint = accent * 0.03
        x = x * (1.0 - 0.03) + tint
        # vignette
        x = x * self._vignette
        # grain
        g = self._grain[frame_idx % len(self._grain)] / 255.0
        x = x + g * 0.035
        return np.clip(x * 255.0, 0, 255).astype(np.uint8)

    def render_frame(self, frame_idx: int) -> np.ndarray:
        t = frame_idx / max(1, self.fps)
        # find active shot
        starts = self.timeline["starts"]
        shot_idx = 0
        for i, s in enumerate(starts):
            if t >= s:
                shot_idx = i
        shot = self.shots[shot_idx]
        start = starts[shot_idx]
        local_t = max(0.0, t - start)
        duration = float(shot.get("duration", 2.0))
        progress = _clamp01(local_t / max(0.001, duration))
        scene = shot.get("scene", "real")

        base_img = self._bg_for(shot_idx)
        motion = shot.get("motion") or ["zoom_in", "pan_right", "pan_left", "zoom_out", "pan_up"][shot_idx % 5]

        if scene in ("title", "outro"):
            frame = self._ken_burns(base_img, progress * 0.35, "zoom_in", zoom=1.06)
            frame = self._draw_title_card(frame, shot, local_t, duration, outro=(scene == "outro"))
        else:
            frame = self._ken_burns(base_img, progress, motion, zoom=1.13)
            # Ease toward the next shot's locked keyframe (end_frame role) so
            # the transition arrives at the next shot's exact start frame.
            end_img = self.end_images[shot_idx] if shot_idx < len(self.end_images) else None
            if end_img is not None:
                tail = _smooth((progress - 0.65) / 0.35) * 0.75
                if tail > 0.001:
                    frame = Image.blend(frame, self._ken_burns(end_img, 0.0, "zoom_in", zoom=1.0), tail)
            frame = self._draw_caption(frame, shot.get("caption", ""), local_t, duration)

        # Crossfade from previous shot.
        cross = float(self.timeline.get("crossfade", 0.0))
        if shot_idx > 0 and local_t < cross:
            prev_idx = shot_idx - 1
            prev_shot = self.shots[prev_idx]
            prev_start = starts[prev_idx]
            prev_local = max(0.0, t - prev_start)
            prev_dur = float(prev_shot.get("duration", 2.0))
            prev_prog = _clamp01(prev_local / max(0.001, prev_dur))
            prev_base = self._bg_for(prev_idx)
            prev_motion = prev_shot.get("motion") or ["zoom_in", "pan_right", "pan_left", "zoom_out", "pan_up"][prev_idx % 5]
            if prev_shot.get("scene") in ("title", "outro"):
                prev_frame = self._ken_burns(prev_base, prev_prog * 0.35, "zoom_in", zoom=1.06)
                prev_frame = self._draw_title_card(prev_frame, prev_shot, prev_local, prev_dur, outro=(prev_shot.get("scene") == "outro"))
            else:
                prev_frame = self._ken_burns(prev_base, prev_prog, prev_motion, zoom=1.13)
                prev_end = self.end_images[prev_idx] if prev_idx < len(self.end_images) else None
                if prev_end is not None:
                    tail = _smooth((prev_prog - 0.65) / 0.35) * 0.75
                    if tail > 0.001:
                        prev_frame = Image.blend(prev_frame, self._ken_burns(prev_end, 0.0, "zoom_in", zoom=1.0), tail)
                prev_frame = self._draw_caption(prev_frame, prev_shot.get("caption", ""), prev_local, prev_dur)
            a = _smooth(local_t / max(0.001, cross))
            frame = Image.blend(prev_frame, frame, a)

        # Fade in/out.
        fade = 0.6
        if t < fade:
            k = _smooth(t / fade)
            frame = Image.blend(Image.new("RGB", (self.W, self.H), (0, 0, 0)), frame, k)
        total = float(self.timeline["total"])
        if t > total - fade:
            k = _smooth((total - t) / fade)
            frame = Image.blend(Image.new("RGB", (self.W, self.H), (0, 0, 0)), frame, k)

        arr = np.array(frame, dtype=np.uint8)
        return self._apply_grade(arr, frame_idx)

    def render_poster(self, frame_idx: int | None = None) -> Image.Image:
        if frame_idx is None:
            frame_idx = min(int(self.fps * 1.2), max(0, self.timeline["frames"] - 1))
        return Image.fromarray(self.render_frame(frame_idx), mode="RGB")
