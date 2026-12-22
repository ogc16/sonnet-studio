"""CPU-friendly procedural renderer for Sonnet Studio.

Everything is drawn with Pillow + NumPy and encoded through FFmpeg. No GPU,
no network and no external footage is required.
"""

from __future__ import annotations

import math
import os
import random
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from config import STYLES, STYLE_TAGLINES, THEMES

TAU = math.tau
FONT_DIR = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
FONT_FILES = {
    "impact": ["impact.ttf", "segoeuib.ttf", "arialbd.ttf"],
    "georgia": ["georgiab.ttf", "georgia.ttf", "segoeuib.ttf"],
    "bahn": ["bahnschrift.ttf", "segoeuib.ttf", "arialbd.ttf"],
    "segoe": ["segoeuib.ttf", "arialbd.ttf", "seguisb.ttf"],
    "segoeui": ["segoeui.ttf", "seguisb.ttf", "arial.ttf"],
    "consola": ["consola.ttf", "segoeui.ttf", "arial.ttf"],
}


def rgb(value: str) -> np.ndarray:
    value = value.lstrip("#")
    return np.array([int(value[i : i + 2], 16) for i in (0, 2, 4)], dtype=np.float32)


def mix(a, b, t):
    return a * (1.0 - t) + b * t


def clamp01(x):
    return max(0.0, min(1.0, x))


def smooth(x):
    x = clamp01(x)
    return x * x * (3.0 - 2.0 * x)


def ease_out(x):
    x = clamp01(x)
    return 1.0 - (1.0 - x) ** 3


def rgba(color, alpha: float):
    if isinstance(color, np.ndarray):
        r, g, b = (int(v) for v in np.clip(color, 0, 255))
    else:
        r, g, b = (int(v) for v in color[:3])
    return (r, g, b, int(max(0, min(255, alpha))))


@lru_cache(maxsize=128)
def _font(kind: str, size: int):
    size = max(8, int(size))
    for filename in FONT_FILES.get(kind, FONT_FILES["segoe"]):
        path = FONT_DIR / filename
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                continue
    return ImageFont.load_default(size)


class Renderer:
    def __init__(self, plan: dict):
        self.plan = plan
        self.shots = plan["shots"]
        self.timeline = plan["_timeline"]
        self.W = int(plan["width"])
        self.H = int(plan["height"])
        self.fps = int(plan["fps"])
        self.style = plan["style"]
        self.theme = THEMES[self.style]
        self.aspect = self.W / self.H

        xs = np.linspace(0.0, 1.0, self.W, dtype=np.float32)
        ys = np.linspace(0.0, 1.0, self.H, dtype=np.float32)
        self.X, self.Y = np.meshgrid(xs, ys)
        # Low-resolution grid used for smooth radial light fields (upscaled on demand).
        self._lh = 72
        self._lw = max(8, int(round(self._lh * self.aspect)))
        self._GX, self._GY = np.meshgrid(
            np.linspace(0.0, 1.0, self._lw, dtype=np.float32),
            np.linspace(0.0, 1.0, self._lh, dtype=np.float32),
        )

        top = rgb(self.theme["bg"][0])
        bottom = rgb(self.theme["bg"][1])
        t = self.Y[..., None]
        self._base_bg = np.broadcast_to(top, (self.H, self.W, 3)).astype(np.float32) * (1.0 - t) + bottom * t

        # Precompute a small bank of film grain tiles (full size, float16).
        rng = np.random.default_rng(2026)
        grain = []
        gw, gh = max(2, self.W // 2), max(2, self.H // 2)
        for _ in range(5):
            noise = rng.standard_normal((gh, gw)).astype(np.float32)
            up = Image.fromarray(noise, mode="F").resize((self.W, self.H), Image.Resampling.BILINEAR)
            grain.append((np.asarray(up, dtype=np.float32) * 0.75).astype(np.float16))
        self._grain = grain

        # Vignette mask.
        vig = ((self.X - 0.5) ** 2 * 1.25 + (self.Y - 0.5) ** 2 * 1.12) * 2.4
        strength = 0.16 if self.theme["light"] else 0.44
        self._vignette = (1.0 - strength * np.clip(vig, 0.0, 1.0))[..., None].astype(np.float32)

        self._title_kind = self.theme["title_font"]
        self._sub_kind = "segoeui"

    # ------------------------------------------------------------------ helpers
    def _base(self) -> np.ndarray:
        return self._base_bg.copy()

    def _layer(self):
        layer = Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
        return layer, ImageDraw.Draw(layer)

    def _radial(self, img, cx, cy, radius, color, strength=1.0, power=2.2):
        # Evaluate the smooth falloff on a 72p grid, colour it there, then let
        # Pillow's C code upscale and add it to the frame.
        dx = (self._GX - cx) * self.aspect
        dy = self._GY - cy
        d2 = dx * dx + dy * dy
        g_low = np.exp(-d2 / (radius * radius) * power).astype(np.float32)
        glow_low = np.clip(g_low[..., None] * (color * strength), 0.0, 255.0).astype(np.uint8)
        glow = np.asarray(Image.fromarray(glow_low, mode="RGB").resize((self.W, self.H), Image.Resampling.BILINEAR), dtype=np.float32)
        img += glow
        return img

    def _composite(self, base, layer, glow=0.0, glow_gain=0.7):
        # Alpha compositing and screen blending are done by Pillow in C; only the
        # float frame conversion happens in NumPy.
        base_img = Image.fromarray(np.clip(base, 0.0, 255.0).astype(np.uint8), mode="RGB").convert("RGBA")
        comp = Image.alpha_composite(base_img, layer)
        if glow > 0:
            # Blur at quarter resolution, then upscale. Visually identical for halos
            # and roughly 16x cheaper than a full-resolution Gaussian blur.
            sw, sh = max(2, self.W // 4), max(2, self.H // 4)
            small = layer.convert("RGB").resize((sw, sh), Image.Resampling.BILINEAR)
            small = small.filter(ImageFilter.GaussianBlur(max(0.4, float(glow) * 0.25)))
            glow_img = small.resize((self.W, self.H), Image.Resampling.BILINEAR)
            if abs(glow_gain - 1.0) > 1e-3:
                lut = [min(255, int(i * glow_gain)) for i in range(256)] * 3
                glow_img = glow_img.point(lut)
            comp = ImageChops.screen(comp.convert("RGB"), glow_img)
        else:
            comp = comp.convert("RGB")
        return np.asarray(comp, dtype=np.float32)

    def _ambient(self, img, t, intensity=1.0, seed=0.0, warm=True):
        th = self.theme
        p, s, a = rgb(th["primary"]), rgb(th["secondary"]), rgb(th["accent"])
        amp = th["ambient"] * intensity
        w = TAU
        self._radial(img, 0.22 + 0.10 * math.sin(w * 0.11 * t + seed), 0.28 + 0.08 * math.cos(w * 0.09 * t + seed + 1.0), 0.62, p, 0.44 * amp)
        self._radial(img, 0.80 + 0.08 * math.cos(w * 0.10 * t + seed + 2.0), 0.72 + 0.07 * math.sin(w * 0.08 * t + seed + 0.5), 0.56, s, 0.36 * amp)
        if warm:
            self._radial(img, 0.55 + 0.12 * math.sin(w * 0.07 * t + seed + 3.0), 0.14, 0.45, a, 0.20 * amp)
        return img

    def _bokeh(self, img, t, count, seed, alpha=1.0, speed=0.035):
        th = self.theme
        colors = [rgb(th["primary"]), rgb(th["secondary"]), rgb(th["accent"]), rgb(th["ink"])]
        rng = random.Random(seed)
        layer, draw = self._layer()
        W, H = self.W, self.H
        for _ in range(count):
            x0, y0 = rng.random(), rng.random()
            r = rng.uniform(0.003, 0.018) * H
            sp = rng.uniform(0.5, 1.6)
            ph = rng.uniform(0.0, TAU)
            col = colors[rng.randrange(len(colors))]
            x = (x0 + 0.02 * math.sin(TAU * 0.22 * sp * t + ph)) % 1.0
            y = (y0 - t * speed * sp) % 1.0
            rr = r * (0.8 + 0.25 * math.sin(TAU * 0.3 * sp * t + ph))
            a = int(alpha * (42 + 50 * (0.5 + 0.5 * math.sin(TAU * 0.4 * sp * t + ph))))
            draw.ellipse([x * W - rr, y * H - rr, x * W + rr, y * H + rr], fill=rgba(col, a))
        return self._composite(img, layer, glow=max(3.0, H * 0.012), glow_gain=0.85)

    def _roi(self, cx, cy, radius):
        """Pixel slice bounds for a circle whose radius is in height fractions."""
        px, py, pr = cx * self.W, cy * self.H, radius * self.H + 4
        x0 = max(0, int(px - pr))
        x1 = min(self.W, int(px + pr) + 1)
        y0 = max(0, int(py - pr))
        y1 = min(self.H, int(py + pr) + 1)
        return x0, x1, y0, y1

    def _moon(self, img, cx, cy, radius, light_color, dark_color, glow_color, glow_strength=0.5):
        """Add a softly shaded disc; radius is a fraction of frame height."""
        x0, x1, y0, y1 = self._roi(cx, cy, radius)
        if x1 > x0 and y1 > y0:
            xs = self.X[y0:y1, x0:x1]
            ys = self.Y[y0:y1, x0:x1]
            dx = (xs - cx) * self.aspect
            dy = ys - cy
            d = np.sqrt(dx * dx + dy * dy)
            mask = np.clip((radius - d) / 0.004, 0.0, 1.0)
            nx = dx / max(radius, 1e-5)
            ny = dy / max(radius, 1e-5)
            nz = np.sqrt(np.clip(1.0 - nx * nx - ny * ny, 0.0, 1.0))
            lx, ly, lz = -0.45, -0.5, 0.74
            diff = np.clip(nx * lx + ny * ly + nz * lz, 0.0, 1.0)
            shade = np.clip(diff, 0.0, 1.0) ** 1.15
            col = dark_color[None, None, :] * (1.0 - shade[..., None]) + light_color[None, None, :] * shade[..., None]
            col = col + ((1.0 - nz) ** 2.2)[..., None] * glow_color * 0.5
            sub = img[y0:y1, x0:x1]
            sub *= (1.0 - mask[..., None] * 0.96)
            sub += col * (mask[..., None] * 0.96)
        self._radial(img, cx, cy, radius * 2.4, glow_color, glow_strength)
        return img

    # ------------------------------------------------------------------ scenes
    def _scene_title(self, shot, u, t, idx):
        th, W, H = self.theme, self.W, self.H
        p = rgb(th["primary"])
        img = self._ambient(self._base(), t, 1.0, seed=idx * 1.7)
        # Soft central light shaft behind the title.
        bx = 0.5 + 0.025 * math.sin(t * 0.8)
        dx = (self.X - bx) * self.aspect
        beam = np.exp(-(dx * dx) / (0.03 ** 2)) * np.clip(1.0 - self.Y, 0.0, 1.0) * 0.34
        img += beam[..., None] * p * 0.55
        img = self._bokeh(img, t, 30, seed=101 + idx, alpha=0.8)
        return img

    def _scene_outro(self, shot, u, t, idx):
        th, W, H = self.theme, self.W, self.H
        p, s, a, ink = rgb(th["primary"]), rgb(th["secondary"]), rgb(th["accent"]), rgb(th["ink"])
        img = self._ambient(self._base(), t, 0.95, seed=idx * 2.1 + 4.0)
        img = self._bokeh(img, t, 22, seed=404 + idx, alpha=0.65)
        layer, draw = self._layer()
        cx, cy = W * 0.5, H * 0.275
        R = H * 0.072
        rot = t * 1.6
        # Two counter-rotating arcs + orbiting dot.
        for k in range(2):
            start = math.degrees(rot * (1 if k == 0 else -1)) + (0 if k == 0 else 110)
            col = p if k == 0 else s
            draw.arc([cx - R, cy - R, cx + R, cy + R], start=start, end=start + 250, fill=rgba(col, 235), width=max(3, int(H * 0.007)))
        ang = rot * 0.9
        ox, oy = cx + math.cos(ang) * R * 1.28, cy + math.sin(ang) * R * 1.28
        dot = H * 0.011
        draw.ellipse([ox - dot, oy - dot, ox + dot, oy + dot], fill=rgba(a, 245))
        # Play triangle mark.
        tri = [(cx - R * 0.24, cy - R * 0.34), (cx - R * 0.24, cy + R * 0.34), (cx + R * 0.36, cy)]
        draw.polygon(tri, fill=rgba(ink, 235))
        # Accent line under the mark.
        line_w = R * (0.9 + 0.45 * ease_out(clamp01(u / 0.4)))
        ly = cy + R * 1.75
        draw.line([(cx - line_w, ly), (cx + line_w, ly)], fill=rgba(a, 210), width=max(2, int(H * 0.004)))
        img = self._composite(img, layer, glow=8.0, glow_gain=0.8)
        return img

    def _scene_horizon(self, shot, u, t, idx):
        th, W, H = self.theme, self.W, self.H
        p, s, a = rgb(th["primary"]), rgb(th["secondary"]), rgb(th["accent"])
        hz = 0.60
        img = self._base()
        self._radial(img, 0.5, hz, 0.55, rgb("#ff7a3d"), 0.55)
        self._radial(img, 0.5, hz - 0.02, 0.36, a, 0.55)
        self._radial(img, 0.12, 0.24, 0.5, p, 0.34)
        self._radial(img, 0.88, 0.28, 0.5, s, 0.34)

        # Retro sun with cut-out stripes (computed only inside its bounding box).
        cx, cy = 0.5, hz - 0.105
        r = 0.242 * (1.0 + 0.012 * math.sin(t * 1.4))
        x0, x1, y0, y1 = self._roi(cx, cy, r + 0.01)
        if x1 > x0 and y1 > y0:
            xs = self.X[y0:y1, x0:x1]
            ys = self.Y[y0:y1, x0:x1]
            dx = (xs - cx) * self.aspect
            dy = ys - cy
            d = np.sqrt(dx * dx + dy * dy)
            sun_mask = np.clip((r - d) / 0.004, 0.0, 1.0)
            grad = np.clip((dy + r) / (2.0 * r), 0.0, 1.0)
            sun_col = a[None, None, :] * (1.0 - grad[..., None]) + p[None, None, :] * grad[..., None]
            slit = dy / r
            phase = np.mod(slit * 7.0 + 0.35 + 0.04 * math.sin(t * 0.8), 1.0)
            cut = (slit > 0.03) & (phase < 0.08 + 0.44 * np.clip(slit, 0.0, 1.0))
            mask = sun_mask * (~cut)
            sub = img[y0:y1, x0:x1]
            sub[:] = sub * (1.0 - mask[..., None] * 0.95) + sun_col * (mask[..., None] * 0.95)
        self._radial(img, cx, cy, 0.42, p, 0.22)

        # Tiny stars in the upper sky.
        layer, draw = self._layer()
        rng = random.Random(510 + idx)
        for _ in range(55):
            x, y = rng.random(), rng.random() * hz * 0.85
            rr = rng.choice([1.0, 1.0, 1.5, 2.0])
            tw = 0.5 + 0.5 * math.sin(t * 2.2 + rng.random() * TAU)
            draw.ellipse([x * W - rr, y * H - rr, x * W + rr, y * H + rr], fill=rgba((235, 235, 255), 80 + 120 * tw))
        img = self._composite(img, layer, glow=3.0, glow_gain=0.6)

        # Perspective grid (below the horizon).
        layer, draw = self._layer()
        vx, vy = W * 0.5, H * hz
        for k in range(-12, 13):
            xb = W * 0.5 + k * (W * 0.085)
            alpha = 80 if k % 3 else 140
            col = s if k % 2 == 0 else p
            draw.line([(vx, vy), (xb, H)], fill=rgba(col, alpha), width=2)
        phase_g = (t * 0.42) % 1.0
        for k in range(11):
            z = (k + phase_g) / 11.0
            y = hz + (1.0 - hz) * (z ** 2.05)
            if y > 1.01:
                continue
            col = s if k % 2 else p
            draw.line([(0, y * H), (W, y * H)], fill=rgba(col, 70 + 160 * z), width=1 + int(2 * z))
        draw.line([(0, vy), (W, vy)], fill=rgba(a, 220), width=2)
        img = self._composite(img, layer, glow=6.0, glow_gain=0.75)

        # Mountain ridges framing the sun.
        layer, draw = self._layer()
        ridge_col = mix(rgb(th["bg"][0]), rgb("#12042e"), 0.5)
        for side, (x0, x1, base, amp, seed) in enumerate([(0.0, 0.44, hz + 0.035, 0.115, 0.4), (0.56, 1.0, hz + 0.04, 0.145, 2.1)]):
            xs = np.linspace(x0, x1, 70)
            drift = t * 0.03 * (1 if side == 0 else -1)
            ys = []
            for x in xs:
                v = 0.55 * abs(math.sin((x + drift) * 8.2 + seed)) + 0.30 * math.sin((x + drift) * 19.0 + seed * 2.0) + 0.15 * math.sin((x + drift) * 33.0 + seed)
                ys.append(base - amp * v)
            pts = [(float(x * W), float(y * H)) for x, y in zip(xs, ys)]
            poly = pts + [(x1 * W, hz * H + 4), (x0 * W, hz * H + 4)]
            draw.polygon(poly, fill=rgba(ridge_col, 240))
            draw.line(pts, fill=rgba(p if side == 0 else s, 225), width=3, joint="curve")
            # A second, smaller inner ridge for depth.
            xs2 = np.linspace(x0 + (x1 - x0) * 0.18, x0 + (x1 - x0) * 0.86, 40)
            ys2 = [base - amp * 0.55 * (0.6 * abs(math.sin(x * 15.0 + seed + 1.0)) + 0.4 * abs(math.sin(x * 31.0 + seed))) + 0.02 for x in xs2]
            pts2 = [(float(x * W), float(y * H)) for x, y in zip(xs2, ys2)]
            draw.polygon(pts2 + [(x0 + (x1 - x0) * 0.86, hz * H + 4), (x0 + (x1 - x0) * 0.18, hz * H + 4)], fill=rgba(rgb(th["bg"][0]), 215))
            draw.line(pts2, fill=rgba(a, 150), width=2, joint="curve")
        img = self._composite(img, layer, glow=7.0, glow_gain=0.55)
        return img

    def _scene_space(self, shot, u, t, idx):
        th, W, H = self.theme, self.W, self.H
        p, s, a = rgb(th["primary"]), rgb(th["secondary"]), rgb(th["accent"])
        img = self._ambient(self._base(), t, 1.0, seed=idx * 1.3, warm=False)
        self._radial(img, 0.30 + 0.04 * math.sin(t * 0.3), 0.42, 0.42, rgb("#ec4899"), 0.24)
        self._radial(img, 0.72, 0.58 + 0.04 * math.cos(t * 0.25), 0.46, rgb("#3b82f6"), 0.30)

        # Drifting star field.
        layer, draw = self._layer()
        rng = random.Random(700 + idx)
        for _ in range(170):
            x, y0 = rng.random(), rng.random()
            sp = rng.uniform(0.003, 0.018)
            size = rng.choice([1.0, 1.0, 1.2, 1.6, 2.0, 2.4])
            ph = rng.uniform(0.0, TAU)
            y = (y0 + t * sp) % 1.0
            tw = 0.55 + 0.45 * math.sin(t * 2.0 + ph)
            alpha = int(110 + 140 * tw)
            draw.ellipse([x * W - size, y * H - size, x * W + size, y * H + size], fill=rgba((235, 242, 255), alpha))
            if size > 2.2:
                draw.line([(x * W - 7, y * H), (x * W + 7, y * H)], fill=rgba(a, int(alpha * 0.6)), width=1)
                draw.line([(x * W, y * H - 7), (x * W, y * H + 7)], fill=rgba(a, int(alpha * 0.6)), width=1)
        img = self._composite(img, layer, glow=4.0, glow_gain=0.8)

        # Planet with rings.
        cx = 0.725 + 0.008 * math.sin(t * 0.35)
        cy = 0.39
        R = 0.155
        rpx = R * H
        rot = -0.30
        rx, ry = rpx * 1.85, rpx * 0.46

        def ring_points(mult):
            pts = []
            for k in range(91):
                ang = TAU * k / 90.0
                lx, ly = math.cos(ang) * rx * mult, math.sin(ang) * ry * mult
                x = lx * math.cos(rot) - ly * math.sin(rot)
                y = lx * math.sin(rot) + ly * math.cos(rot)
                pts.append((cx * W + x, cy * H + y))
            return pts

        # Back half of rings.
        layer, draw = self._layer()
        for mult, col, alpha, wdt in [(1.0, p, 190, 6), (1.14, a, 140, 2), (0.84, s, 110, 2)]:
            pts = ring_points(mult)
            back = []
            for k, (px, py) in enumerate(pts):
                lx, ly = math.cos(TAU * k / 90.0), math.sin(TAU * k / 90.0)
                yr = lx * math.sin(rot) + ly * math.cos(rot)
                if yr <= 0:
                    back.append((px, py))
                else:
                    if len(back) > 1:
                        draw.line(back, fill=rgba(col, alpha), width=int(wdt), joint="curve")
                    back = []
            if len(back) > 1:
                draw.line(back, fill=rgba(col, alpha), width=int(wdt), joint="curve")
        img = self._composite(img, layer, glow=8.0, glow_gain=0.7)

        dark = mix(rgb(th["bg"][0]), rgb(th["bg"][1]), 0.45)
        img = self._moon(img, cx, cy, R, mix(s, rgb("#ffffff"), 0.28), dark, s, glow_strength=0.36)
        # Banding on the planet (subtle, clipped to disc).
        bx0, bx1, by0, by1 = self._roi(cx, cy, R + 0.01)
        if bx1 > bx0 and by1 > by0:
            xs = self.X[by0:by1, bx0:bx1]
            ys = self.Y[by0:by1, bx0:bx1]
            dx = (xs - cx) * self.aspect
            dy = ys - cy
            d = np.sqrt(dx * dx + dy * dy)
            mask = np.clip((R - d) / 0.004, 0.0, 1.0)
            bands = 0.90 + 0.10 * np.sin((dy / R) * 17.0 + (dx / R) * 2.5 + 1.0) * np.clip(1.0 - np.abs(dx / R) * 0.6, 0.2, 1.0)
            sub = img[by0:by1, bx0:bx1]
            sub *= (1.0 - mask[..., None]) + mask[..., None] * bands[..., None]

        # Front half of rings.
        layer, draw = self._layer()
        for mult, col, alpha, wdt in [(1.0, p, 230, 6), (1.14, a, 175, 2), (0.84, s, 140, 2)]:
            pts = ring_points(mult)
            front = []
            for k, (px, py) in enumerate(pts):
                lx, ly = math.cos(TAU * k / 90.0), math.sin(TAU * k / 90.0)
                yr = lx * math.sin(rot) + ly * math.cos(rot)
                if yr > 0:
                    front.append((px, py))
                else:
                    if len(front) > 1:
                        draw.line(front, fill=rgba(col, alpha), width=int(wdt), joint="curve")
                    front = []
            if len(front) > 1:
                draw.line(front, fill=rgba(col, alpha), width=int(wdt), joint="curve")
        img = self._composite(img, layer, glow=7.0, glow_gain=0.7)

        # Occasional shooting star.
        cyc = (t * 0.35 + idx * 0.17) % 1.0
        if cyc < 0.28:
            k = cyc / 0.28
            layer, draw = self._layer()
            x1 = (0.12 + 0.30 * k) * W
            y1 = (0.20 + 0.15 * k) * H
            draw.line([(x1 - 90 * (1 - k * 0.4), y1 - 45 * (1 - k * 0.4)), (x1, y1)], fill=rgba(a, int(220 * (1 - k))), width=3)
            img = self._composite(img, layer, glow=6.0, glow_gain=0.9)
        return img

    def _scene_tunnel(self, shot, u, t, idx):
        th, W, H = self.theme, self.W, self.H
        p, s, a = rgb(th["primary"]), rgb(th["secondary"]), rgb(th["accent"])
        fig = self._ambient(self._base(), t, 1.05, seed=idx * 0.9, warm=False)
        cx, cy = 0.5, 0.47
        self._radial(fig, cx, cy, 0.30, a, 0.30)
        self._radial(fig, cx, cy, 0.12, mix(a, rgb("#ffffff"), 0.4), 0.45)
        img = fig

        layer, draw = self._layer()
        # Radial light streaks.
        rng = random.Random(900 + idx)
        for k in range(34):
            ang = TAU * k / 34.0 + 0.07 * math.sin(t * 0.7 + k)
            phase = (t * (0.7 + (k % 5) * 0.12) + k * 0.37) % 1.0
            r0 = (0.10 + phase * 0.72) * H
            r1 = r0 + (0.05 + 0.10 * phase) * H
            col = [p, s, a][k % 3]
            draw.line(
                [(cx * W + math.cos(ang) * r0, cy * H + math.sin(ang) * r0), (cx * W + math.cos(ang) * r1, cy * H + math.sin(ang) * r1)],
                fill=rgba(col, int(40 + 130 * (1.0 - abs(phase - 0.5) * 2.0))),
                width=2,
            )

        n = 10
        for i in range(n):
            ph = ((i / n) + t * 0.52) % 1.0
            rad = (0.03 + (ph ** 1.55) * 0.68) * H
            fade = min(1.0, ph * 7.0) * (1.0 - ph) ** 0.55
            alpha = int(255 * clamp01(fade))
            if alpha < 8:
                continue
            col = [p, s, a][i % 3]
            sides = [4, 6, 8][i % 3]
            rot = (t * 0.55 * (1 if i % 2 == 0 else -1)) + i * 0.45
            pts = []
            for k in range(sides):
                ang = rot + TAU * k / sides
                pts.append((cx * W + math.cos(ang) * rad, cy * H + math.sin(ang) * rad))
            wdt = 2 if ph < 0.45 else 3 + int(ph * 3)
            draw.line(pts + [pts[0]], fill=rgba(col, alpha), width=wdt, joint="curve")
            if sides >= 6 and ph > 0.25:
                # small bright node on one vertex
                px, py = pts[0]
                rr = max(2.0, 0.006 * H * (0.5 + ph))
                draw.ellipse([px - rr, py - rr, px + rr, py + rr], fill=rgba(mix(col, rgb("#ffffff"), 0.5), alpha))

        # Floor horizon strip for depth.
        draw.line([(0, H * 0.86), (W, H * 0.86)], fill=rgba(s, 60), width=2)
        img = self._composite(img, layer, glow=10.0, glow_gain=0.85)
        img = self._bokeh(img, t, 16, seed=930 + idx, alpha=0.55, speed=0.06)
        return img

    def _scene_city(self, shot, u, t, idx):
        th, W, H = self.theme, self.W, self.H
        p, s, a = rgb(th["primary"]), rgb(th["secondary"]), rgb(th["accent"])
        hz = 0.74
        img = self._base()
        self._radial(img, 0.74, 0.28, 0.6, mix(rgb(th["bg"][1]), s, 0.35), 0.38)
        moon_col = rgb("#e2e8f0") if self.style == "noir" else mix(a, rgb("#ffffff"), 0.45)
        self._moon(img, 0.75, 0.25, 0.085, moon_col, mix(moon_col, rgb(th["bg"][0]), 0.82), moon_col, glow_strength=0.35)

        # Thin clouds/mist bands.
        layer, draw = self._layer()
        for k in range(4):
            y = (0.18 + k * 0.085) * H
            xoff = (t * (5 + k * 3) + k * 260) % (W + 400) - 200
            draw.rounded_rectangle([xoff, y, xoff + 420, y + 16 + k * 3], radius=12, fill=rgba((200, 215, 235), 16))
        img = self._composite(img, layer, glow=10.0, glow_gain=0.4)

        def skyline(seed, base_y, min_h, max_h, min_w, max_w, shift, col, win_col, win_alpha, density=0.45):
            rng = random.Random(seed)
            layer, draw = self._layer()
            x = -120.0
            counter = 0
            while x < W + 160:
                bw = rng.uniform(min_w, max_w)
                bh = rng.uniform(min_h, max_h)
                bx = x - shift
                top = base_y - bh
                draw.rectangle([bx, top, bx + bw, H], fill=rgba(col, 255))
                # antenna / roof variation
                if rng.random() < 0.28:
                    ax = bx + bw * rng.uniform(0.3, 0.7)
                    draw.line([(ax, top), (ax, top - rng.uniform(10, 34))], fill=rgba(col, 255), width=2)
                # windows
                ww, wh, gx, gy = 5, 7, 12, 15
                cols = max(1, int((bw - 12) // gx))
                rows = max(1, int((bh - 16) // gy))
                start_x = bx + (bw - cols * gx) / 2 + 3
                for r in range(rows):
                    for cidx in range(cols):
                        if rng.random() < density:
                            flick = 0.72 + 0.28 * math.sin(t * (0.6 + rng.random() * 1.2) + rng.random() * TAU)
                            wc = win_col if rng.random() < 0.78 else s
                            wx = start_x + cidx * gx
                            wy = top + 10 + r * gy
                            draw.rectangle([wx, wy, wx + ww * 0.65, wy + wh * 0.75], fill=rgba(wc, int(win_alpha * flick)))
                x += bw + rng.uniform(4, 18)
                counter += 1
            return layer

        far = skyline(11 + idx * 7, hz * H + 10, 0.13 * H, 0.32 * H, 34, 76, t * 7.0, mix(rgb(th["bg"][1]), rgb(th["bg"][0]), 0.35), a, 150, density=0.36)
        img = self._composite(img, far, glow=0.0)
        mid = skyline(23 + idx * 5, hz * H + 36, 0.16 * H, 0.38 * H, 44, 92, t * 18.0, mix(rgb(th["bg"][0]), rgb(th["bg"][1]), 0.15), mix(a, rgb("#ffffff"), 0.15), 210, density=0.42)
        img = self._composite(img, mid, glow=4.0, glow_gain=0.35)

        # Wet street with vertical reflections.
        base_street = hz * H + 36
        layer, draw = self._layer()
        draw.rectangle([0, base_street, W, H], fill=rgba((4, 7, 12), 205))
        rng = random.Random(331 + idx)
        for k in range(26):
            x = rng.random() * W
            wdt = rng.uniform(2, 7)
            col = a if rng.random() < 0.6 else s
            alpha = int(rng.uniform(24, 78) * (0.75 + 0.25 * math.sin(t * 2.0 + k)))
            draw.line([(x, base_street + 6), (x + rng.uniform(-10, 10), H)], fill=rgba(col, alpha), width=int(wdt))
        img = self._composite(img, layer, glow=6.0, glow_gain=0.5)

        # Rain streaks.
        if self.style != "daylight":
            layer, draw = self._layer()
            rng = random.Random(441 + idx)
            rain_alpha = 78 if self.style in ("noir", "synthwave", "tech", "automotive") else 40
            for _ in range(95):
                x0, y0 = rng.random(), rng.random()
                sp = rng.uniform(0.5, 1.2)
                ln = rng.uniform(10, 26)
                x = (x0 - t * 0.05 * sp) % 1.0
                y = (y0 + t * 0.55 * sp) % 1.0
                draw.line([(x * W, y * H), (x * W - ln * 0.35, y * H + ln)], fill=rgba((200, 220, 240), rng.randint(rain_alpha // 2, rain_alpha)), width=1)
            img = self._composite(img, layer, glow=0.0)
        return img

    # -- machine -------------------------------------------------------------
    @staticmethod
    def _gear_points(cx, cy, r, teeth, rot):
        pts = []
        steps = teeth * 4
        for k in range(steps):
            ang = rot + TAU * k / steps
            rr = r if (k % 4) < 2 else r * 0.82
            pts.append((cx + math.cos(ang) * rr, cy + math.sin(ang) * rr))
        return pts

    def _draw_gear(self, draw, cx, cy, r, teeth, rot, fill_col, edge_col):
        pts = self._gear_points(cx, cy, r, teeth, rot)
        draw.polygon(pts, fill=rgba(fill_col, 250))
        draw.line(pts + [pts[0]], fill=rgba(edge_col, 245), width=4, joint="curve")
        hr = r * 0.40
        draw.ellipse([cx - hr, cy - hr, cx + hr, cy + hr], fill=(0, 0, 0, 0))
        draw.ellipse([cx - hr, cy - hr, cx + hr, cy + hr], outline=rgba(edge_col, 235), width=4)
        hub = r * 0.14
        draw.ellipse([cx - hub, cy - hub, cx + hub, cy + hub], fill=rgba(fill_col, 255), outline=rgba(edge_col, 240), width=3)
        # Spokes inside the cut-out.
        for k in range(5):
            ang = rot * 0.6 + TAU * k / 5.0
            draw.line(
                [(cx + math.cos(ang) * hub, cy + math.sin(ang) * hub), (cx + math.cos(ang) * hr, cy + math.sin(ang) * hr)],
                fill=rgba(edge_col, 175),
                width=3,
            )
        # Inner tick ring.
        for k in range(24):
            ang = -rot * 0.4 + TAU * k / 24.0
            r0, r1 = r * 0.62, r * 0.68
            draw.line(
                [(cx + math.cos(ang) * r0, cy + math.sin(ang) * r0), (cx + math.cos(ang) * r1, cy + math.sin(ang) * r1)],
                fill=rgba(edge_col, 140),
                width=2,
            )

    def _scene_machine(self, shot, u, t, idx):
        th, W, H = self.theme, self.W, self.H
        p, s, a = rgb(th["primary"]), rgb(th["secondary"]), rgb(th["accent"])
        img = self._ambient(self._base(), t, 0.85, seed=idx * 1.1, warm=False)
        self._radial(img, 0.36, 0.50, 0.42, p, 0.26)
        self._radial(img, 0.62, 0.40, 0.34, s, 0.24)

        # Blueprint dot grid.
        layer, draw = self._layer()
        for gx in range(24, W, 48):
            for gy in range(24, H, 48):
                draw.ellipse([gx - 1, gy - 1, gx + 1, gy + 1], fill=rgba(s, 28))
        img = self._composite(img, layer)

        fill_dark = rgb("#0a1220") if not th["light"] else rgb("#1f2937")
        layer, draw = self._layer()
        gears = [
            (0.35, 0.50, 0.265, 16, 0.55, 1.0, p),
            (0.565, 0.33, 0.155, 12, -0.95, -1.25, s),
            (0.610, 0.635, 0.120, 10, 1.30, 1.65, a),
            (0.175, 0.73, 0.092, 9, -1.60, -2.1, s),
        ]
        for i, (cx, cy, r, teeth, base_rot, speed, col) in enumerate(gears):
            self._draw_gear(draw, cx * W, cy * H, r * H, teeth, base_rot + t * speed, fill_dark, col)

        # HUD arcs and ticks around the center.
        hx, hy = 0.50 * W, 0.48 * H
        for k, (rad, start, span, wdt, col) in enumerate([(0.36 * H, t * 40, 85, 2, s), (0.40 * H, -t * 28 + 160, 55, 2, p), (0.44 * H, t * 18 + 60, 120, 1, a)]):
            draw.arc([hx - rad, hy - rad, hx + rad, hy + rad], start=start, end=start + span, fill=rgba(col, 170), width=wdt)
        # Scanning line.
        scan_y = (0.12 + 0.76 * ((t * 0.22 + idx * 0.13) % 1.0)) * H
        draw.line([(0, scan_y), (W, scan_y)], fill=rgba(s, 70), width=2)
        # Corner brackets.
        for sx, sy in [(0.045, 0.08), (0.955, 0.08), (0.045, 0.92), (0.955, 0.92)]:
            dx = 38 if sx < 0.5 else -38
            dy = 38 if sy < 0.5 else -38
            x, y = sx * W, sy * H
            draw.line([(x, y), (x + dx, y)], fill=rgba(a, 130), width=3)
            draw.line([(x, y), (x, y + dy)], fill=rgba(a, 130), width=3)
        img = self._composite(img, layer, glow=11.0, glow_gain=0.8)
        img = self._bokeh(img, t, 12, seed=820 + idx, alpha=0.5, speed=0.02)
        return img

    # -- speed ---------------------------------------------------------------
    def _scene_speed(self, shot, u, t, idx):
        th, W, H = self.theme, self.W, self.H
        p, s, a = rgb(th["primary"]), rgb(th["secondary"]), rgb(th["accent"])
        hz = 0.46
        img = self._base()
        self._radial(img, 0.5, hz, 0.55, p, 0.40)
        self._radial(img, 0.5, hz, 0.30, a, 0.35)
        self._radial(img, 0.15, 0.25, 0.45, s, 0.25)
        self._radial(img, 0.85, 0.30, 0.45, p, 0.25)

        # Horizon skyline silhouette.
        layer, draw = self._layer()
        rng = random.Random(55 + idx)
        x = -20.0
        while x < W + 20:
            bw = rng.uniform(26, 70)
            bh = rng.uniform(8, 46)
            draw.rectangle([x, hz * H - bh, x + bw, hz * H + 2], fill=rgba(mix(rgb(th["bg"][0]), rgb("#000000"), 0.25), 230))
            x += bw + rng.uniform(2, 10)
        img = self._composite(img, layer, glow=4.0, glow_gain=0.35)

        # Light trails streaming across the scene.
        layer, draw = self._layer()
        rng = random.Random(1200 + idx)
        palette = [p, s, a, mix(a, rgb("#ffffff"), 0.5)]
        trails = []
        for _ in range(48):
            y = rng.uniform(0.08, 0.95)
            if 0.40 < y < 0.58:
                y = rng.choice([0.34, 0.60, 0.68, 0.78, 0.86])
            trails.append(
                {
                    "y": y,
                    "x0": rng.random() * 1.6 - 0.3,
                    "len": rng.uniform(0.06, 0.22) * (0.7 + y),
                    "speed": rng.uniform(0.5, 1.5) * (0.6 + y * 0.7),
                    "dir": 1 if rng.random() < 0.55 else -1,
                    "col": palette[rng.randrange(len(palette))],
                    "w": rng.choice([2, 2, 3, 4]),
                    "alpha": rng.uniform(100, 215),
                }
            )
        for i, tr in enumerate(trails):
            xpos = ((tr["x0"] + tr["dir"] * t * tr["speed"] * 0.75) % 1.6 + 1.6) % 1.6 - 0.3
            x1 = xpos * W
            x2 = (xpos + tr["len"]) * W
            y = tr["y"] * H
            if tr["dir"] < 0:
                x1, x2 = -x2, -x1
            draw.line([(x1, y), (x2, y)], fill=rgba(tr["col"], tr["alpha"]), width=tr["w"])
            # bright head
            hx = x2 if tr["dir"] > 0 else x1
            rr = tr["w"] + 2
            draw.ellipse([hx - rr, y - rr, hx + rr, y + rr], fill=rgba(mix(tr["col"], rgb("#ffffff"), 0.6), tr["alpha"]))
        img = self._composite(img, layer, glow=9.0, glow_gain=0.9)

        # Road.
        layer, draw = self._layer()
        vx, vy = W * 0.5, hz * H
        road_col = (3, 6, 12) if not th["light"] else (24, 30, 44)
        draw.polygon([(vx - 14, vy), (vx + 14, vy), (W * 0.88, H), (W * 0.12, H)], fill=rgba(road_col, 238))
        # Edge lines.
        draw.line([(vx, vy), (W * 0.12, H)], fill=rgba(s, 220), width=3)
        draw.line([(vx, vy), (W * 0.88, H)], fill=rgba(p, 220), width=3)
        # Center dashes scrolling toward the camera.
        phase_d = (t * 1.5) % 1.0
        for k in range(8):
            z0 = (k + phase_d) / 8.0
            z1 = (k + phase_d + 0.34) / 8.0
            if z1 > 1.0:
                z1 = 1.0
            y0 = hz + (1.0 - hz) * (z0 ** 2.5)
            y1 = hz + (1.0 - hz) * (z1 ** 2.5)
            wdt = max(1, int(2 + 9 * z0))
            draw.line([(vx, y0 * H), (vx, y1 * H)], fill=rgba(a, int(110 + 120 * z0)), width=wdt)
        # Lane dividers.
        for side in (-1, 1):
            for k in range(6):
                z0 = ((k + phase_d * 0.9) / 6.0)
                z1 = min(1.0, z0 + 0.22)
                if z1 <= z0:
                    continue
                y0 = hz + (1.0 - hz) * (z0 ** 2.5)
                y1 = hz + (1.0 - hz) * (z1 ** 2.5)
                x0 = vx + side * z0 * 0.22 * W
                x1 = vx + side * z1 * 0.22 * W
                draw.line([(x0, y0 * H), (x1, y1 * H)], fill=rgba(s, int(80 + 90 * z0)), width=max(1, int(1 + 4 * z0)))
        img = self._composite(img, layer, glow=5.0, glow_gain=0.5)

        # Speedometer HUD (bottom-right).
        layer, draw = self._layer()
        gx, gy, R = 0.805 * W, 0.675 * H, 0.19 * H
        a0, sweep_total = 145.0, 250.0
        sweep = 0.72 + 0.20 * (0.5 + 0.5 * math.sin(t * 1.25 - 0.6))
        ang_end = a0 + sweep_total * sweep
        box = [gx - R, gy - R, gx + R, gy + R]
        draw.arc(box, start=a0, end=a0 + sweep_total, fill=rgba((210, 225, 240), 55), width=max(8, int(H * 0.015)))
        draw.arc(box, start=a0, end=ang_end, fill=rgba(p, 245), width=max(8, int(H * 0.015)))
        # Ticks.
        for k in range(21):
            ang = math.radians(a0 + sweep_total * k / 20.0)
            r0, r1 = R * 0.80, R * (0.92 if k % 5 == 0 else 0.87)
            col = a if k % 5 == 0 else (220, 235, 245)
            draw.line(
                [(gx + math.cos(ang) * r0, gy + math.sin(ang) * r0), (gx + math.cos(ang) * r1, gy + math.sin(ang) * r1)],
                fill=rgba(col, 220 if k % 5 == 0 else 130),
                width=3 if k % 5 == 0 else 2,
            )
        # Needle.
        nang = math.radians(ang_end)
        nx, ny = gx + math.cos(nang) * R * 0.72, gy + math.sin(nang) * R * 0.72
        draw.line([(gx - math.cos(nang) * R * 0.14, gy - math.sin(nang) * R * 0.14), (nx, ny)], fill=rgba(a, 250), width=max(3, int(H * 0.007)))
        hub = max(5, int(H * 0.020))
        draw.ellipse([gx - hub, gy - hub, gx + hub, gy + hub], fill=rgba(p, 250), outline=rgba((255, 255, 255), 230), width=2)
        # Speed readout.
        speed_val = int(60 + 170 * sweep)
        font_big = _font("bahn", int(H * 0.060))
        font_small = _font("bahn", int(H * 0.020))
        num = f"{speed_val:03d}"
        draw.text((gx, gy + R * 0.42), num, font=font_big, fill=rgba((255, 255, 255), 240), anchor="mm")
        draw.text((gx, gy + R * 0.68), "KM/H", font=font_small, fill=rgba(a, 220), anchor="mm")
        img = self._composite(img, layer, glow=9.0, glow_gain=0.8)
        return img

    def _scene_waves(self, shot, u, t, idx):
        th, W, H = self.theme, self.W, self.H
        p, s, a = rgb(th["primary"]), rgb(th["secondary"]), rgb(th["accent"])
        img = self._base()
        self._radial(img, 0.76, 0.27, 0.45, a, 0.52)
        self._radial(img, 0.15, 0.30, 0.50, rgb(th["bg"][1]), 0.35)
        self._radial(img, 0.25, 0.25, 0.42, p, 0.22)
        moon_light = mix(a, rgb("#ffffff"), 0.4)
        self._moon(img, 0.76, 0.27, 0.085, moon_light, mix(moon_light, rgb(th["bg"][0]), 0.80), a, glow_strength=0.45)

        # Stars / fireflies.
        layer, draw = self._layer()
        rng = random.Random(88 + idx)
        for _ in range(46):
            x, y = rng.random(), rng.random() * 0.5
            rr = rng.choice([1.0, 1.0, 1.5, 2.0])
            tw = 0.5 + 0.5 * math.sin(t * 2.0 + rng.random() * TAU)
            draw.ellipse([x * W - rr, y * H - rr, x * W + rr, y * H + rr], fill=rgba((240, 250, 255), 60 + 120 * tw))
        img = self._composite(img, layer, glow=3.0, glow_gain=0.6)

        xs = np.linspace(-0.05, 1.05, 140)
        deep = rgb(th["bg"][0])
        layer_specs = [
            (0.53, 0.040, 1.55, 0.32, 0.0, mix(s, p, 0.30), s, 150, 2.5),
            (0.61, 0.052, 1.85, 0.46, 1.4, mix(p, deep, 0.25), p, 190, 3.0),
            (0.71, 0.060, 2.05, 0.60, 2.6, mix(p, rgb("#0f766e") if self.style == "nature" else s, 0.28), mix(p, s, 0.4), 215, 3.0),
            (0.83, 0.052, 2.35, 0.38, 3.7, mix(p, deep, 0.62), p, 240, 3.5),
        ]
        for k, (base_y, amp, freq, speed, phase0, fill_col, edge_col, alpha, wdt) in enumerate(layer_specs):
            phase = t * speed + phase0
            ys = base_y + amp * np.sin(xs * freq * TAU + phase) + amp * 0.42 * np.sin(xs * freq * 2.17 * TAU - phase * 1.25 + k * 1.3)
            # Lateral drift makes each layer feel alive.
            ys += 0.012 * np.sin(t * 0.8 + k)
            top_pts = [(float(x * W), float(y * H)) for x, y in zip(xs, ys)]
            poly = top_pts + [(W * 1.05, H), (-0.05 * W, H)]
            layer, draw = self._layer()
            draw.polygon(poly, fill=rgba(fill_col, alpha))
            draw.line(top_pts, fill=rgba(edge_col, 235), width=int(wdt), joint="curve")
            # Soft highlight ripple on top of each ridge.
            for m in range(1, 4):
                ys2 = ys + m * 0.013 + 0.006 * np.sin(xs * 33.0 + phase * 1.4 + m)
                pts2 = [(float(x * W), float(y * H)) for x, y in zip(xs, ys2) if y < 0.99]
                if len(pts2) > 2:
                    draw.line(pts2, fill=rgba(edge_col, 38 - m * 7), width=2, joint="curve")
            img = self._composite(img, layer, glow=8.0 + k * 1.5, glow_gain=0.62)

        # Floating light motes above the waves.
        img = self._bokeh(img, t, 20, seed=303 + idx, alpha=0.7, speed=0.05)
        return img

    def _scene_particles(self, shot, u, t, idx):
        th, W, H = self.theme, self.W, self.H
        p, s, a = rgb(th["primary"]), rgb(th["secondary"]), rgb(th["accent"])
        img = self._ambient(self._base(), t, 1.0, seed=idx * 1.9 + 0.8)

        # Orbit rings.
        layer, draw = self._layer()
        cx, cy = 0.5 * W, 0.47 * H
        for k, (rx, ry, tilt, col, alpha) in enumerate([(0.36, 0.12, -0.32, p, 115), (0.47, 0.17, 0.24, s, 80), (0.58, 0.21, -0.10, a, 55)]):
            pts = []
            for j in range(121):
                ang = TAU * j / 120.0 + t * (0.12 + k * 0.05) * (1 if k % 2 == 0 else -1)
                lx, ly = math.cos(ang) * rx * H, math.sin(ang) * ry * H
                x = lx * math.cos(tilt) - ly * math.sin(tilt)
                y = lx * math.sin(tilt) + ly * math.cos(tilt)
                pts.append((cx + x, cy + y))
            draw.line(pts, fill=rgba(col, alpha), width=2, joint="curve")
            # One orbiting light per ring.
            ang = t * 0.55 + k * 2.1
            lx, ly = math.cos(ang) * rx * H, math.sin(ang) * ry * H
            ox = cx + lx * math.cos(tilt) - ly * math.sin(tilt)
            oy = cy + lx * math.sin(tilt) + ly * math.cos(tilt)
            rr = max(3.0, H * 0.008)
            draw.ellipse([ox - rr, oy - rr, ox + rr, oy + rr], fill=rgba(mix(col, rgb("#ffffff"), 0.55), 245))
        img = self._composite(img, layer, glow=8.0, glow_gain=0.8)
        img = self._bokeh(img, t, 52, seed=606 + idx, alpha=1.0, speed=0.045)
        return img

    # ------------------------------------------------------------------ text
    def _fit_font(self, draw, text, kind, base_size, max_width, tracking_ratio=0.0):
        size = int(base_size)
        for _ in range(24):
            font = _font(kind, size)
            tracking = size * tracking_ratio
            width = self._tracked_width(draw, text, font, tracking)
            if width <= max_width or size <= 14:
                return font, tracking
            size = int(size * 0.93)
        font = _font(kind, 14)
        return font, 14 * tracking_ratio

    @staticmethod
    def _tracked_width(draw, text, font, tracking):
        if not text:
            return 0.0
        return sum(draw.textlength(ch, font=font) for ch in text) + tracking * (len(text) - 1)

    def _draw_tracked(self, draw, text, font, x, y, tracking, fill, align="left"):
        total = self._tracked_width(draw, text, font, tracking)
        if align == "center":
            x -= total / 2.0
        elif align == "right":
            x -= total
        for ch in text:
            draw.text((x, y), ch, font=font, fill=fill, anchor="lm")
            x += draw.textlength(ch, font=font) + tracking

    def _apply_text(self, frame, shot, u, idx):
        th, W, H = self.theme, self.W, self.H
        scene = shot["scene"]
        text = shot.get("text", "")
        subtitle = shot.get("subtitle", "")
        if scene == "title":
            text = text or self.plan["title"]
            subtitle = subtitle or self.plan["subtitle"] or STYLE_TAGLINES[self.style]
        elif scene == "outro":
            text = text or self.plan["title"]
            subtitle = subtitle or "A SONNET LOCAL FILM"
        elif scene == "particles" and not text and subtitle:
            text, subtitle = subtitle, ""

        if not text and not subtitle:
            return frame

        alpha_in = smooth(clamp01(u / 0.16))
        alpha_out = smooth(clamp01((1.0 - u) / 0.14)) if u > 0.86 else 1.0
        # Never let an incoming caption show before the previous one is gone:
        # the crossfade handles that.
        alpha = clamp01(min(alpha_in, alpha_out))
        if alpha <= 0.006:
            return frame

        ink = rgb(th["ink"])
        muted = rgb(th["muted"])
        accent = rgb(th["accent"])
        primary = rgb(th["primary"])
        is_light = th["light"]

        layer, draw = self._layer()
        p_in = ease_out(clamp01(u / 0.34))

        if scene in ("title", "outro", "particles"):
            cy = 0.49 * H if scene != "outro" else 0.565 * H
            rise = (1.0 - ease_out(clamp01(u / 0.42))) * H * 0.035
            if text:
                base_size = H * (0.125 if scene != "particles" else 0.078)
                text_u = text.upper()
                font, tracking = self._fit_font(draw, text_u, self._title_kind, base_size, W * 0.84, 0.045)
                tracking += (1.0 - p_in) * font.size * 0.055
                y_title = cy + rise + (H * 0.012 if scene == "outro" else 0.0)
                self._draw_tracked(draw, text_u, font, W * 0.5, y_title, tracking, rgba(ink, 255 * alpha), align="center")

                # Accent line above the title.
                line_w = (W * 0.055) * p_in
                ly = y_title - font.size * 0.78
                if scene != "outro":
                    draw.line([(W * 0.5 - line_w, ly), (W * 0.5 + line_w, ly)], fill=rgba(accent, 225 * alpha), width=max(2, int(H * 0.0045)))

                if subtitle:
                    sub_u = subtitle.upper()
                    sfont, strack = self._fit_font(draw, sub_u, "segoeui", H * (0.031 if scene != "particles" else 0.026), W * 0.80, 0.16)
                    sy = y_title + font.size * 0.74 + (H * 0.02 if scene == "outro" else 0.0)
                    self._draw_tracked(draw, sub_u, sfont, W * 0.5, sy, strack + (1.0 - p_in) * 2.0, rgba(muted, 240 * alpha), align="center")
            elif subtitle:
                sub_u = subtitle.upper()
                sfont, strack = self._fit_font(draw, sub_u, "segoeui", H * 0.040, W * 0.8, 0.14)
                self._draw_tracked(draw, sub_u, sfont, W * 0.5, cy, strack, rgba(ink, 240 * alpha), align="center")
        else:
            # Lower-third caption block.
            x0 = W * 0.048
            x_text = W * 0.072
            y_base = H * 0.865
            rise = (1.0 - ease_out(clamp01(u / 0.38))) * H * 0.028
            title_font = None
            if text:
                text_u = text.upper()
                title_font, tracking = self._fit_font(draw, text_u, self._title_kind, H * 0.072, W * 0.80, 0.035)
                y_title = y_base - H * 0.010 + rise
                self._draw_tracked(draw, text_u, title_font, x_text, y_title, tracking, rgba(ink, 250 * alpha), align="left")
            if subtitle:
                sub_u = subtitle.upper()
                sfont, strack = self._fit_font(draw, sub_u, "segoeui", H * 0.026, W * 0.80, 0.12)
                y_sub = (y_base + H * 0.058) if text else (y_base - H * 0.012)
                self._draw_tracked(draw, sub_u, sfont, x_text, y_sub, strack, rgba(muted, 235 * alpha), align="left")
            # Accent bar grows from its top.
            bar_top = (y_base - H * 0.070) if text else (y_base - H * 0.036)
            bar_bottom = (y_base + H * 0.080) if subtitle else (y_base + H * 0.028)
            bar_h = (bar_bottom - bar_top) * p_in
            bar_w = max(3, int(W * 0.0045))
            draw.rectangle([x0, bar_top, x0 + bar_w, bar_top + bar_h], fill=rgba(accent, 235 * alpha))

        # Soft shadow/halo pass for readability.
        if is_light:
            shadow_layer, sdraw = self._layer()
            # Cheap approach: reuse text layer shifted down-right as a shadow.
            shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            shadow.paste(layer, (max(1, int(W * 0.002)), max(2, int(H * 0.004))))
            shadow = shadow.filter(ImageFilter.GaussianBlur(3.0))
            img_rgba = shadow.split()
            shadow = Image.merge("RGBA", (img_rgba[0], img_rgba[1], img_rgba[2], img_rgba[3].point(lambda v: int(v * 0.35))))
            arr = np.asarray(shadow, dtype=np.float32)
            sa = arr[..., 3:4] / 255.0
            frame = frame * (1.0 - sa) + arr[..., :3] * sa
            frame = self._composite(frame, layer, glow=0.0)
        else:
            frame = self._composite(frame, layer, glow=7.0, glow_gain=0.32)
        return frame

    # ------------------------------------------------------------------ frame
    def _scene_frame(self, index: int, local_t: float) -> np.ndarray:
        shot = self.shots[index]
        dur = shot["duration"]
        u = clamp01(local_t / dur)
        fn = getattr(self, f"_scene_{shot['scene']}")
        frame = fn(shot, u, local_t, index)
        frame = self._apply_text(frame, shot, u, index)
        return frame

    def render_frame(self, frame_idx: int) -> np.ndarray:
        t = frame_idx / self.fps
        starts = self.timeline["starts"]
        xf = self.timeline["crossfade"]
        n = len(self.shots)

        # Find the active shot (the last one whose start time has passed).
        i = 0
        for j in range(n):
            if starts[j] <= t + 1e-6:
                i = j
            else:
                break
        local_t = t - starts[i]
        if i > 0 and local_t < xf:
            w = smooth(local_t / xf)
            prev_t = t - starts[i - 1]
            a = self._scene_frame(i - 1, prev_t)
            b = self._scene_frame(i, local_t)
            frame = a * (1.0 - w) + b * w
        else:
            frame = self._scene_frame(i, local_t)

        # Film polish: vignette + grain.
        frame = frame * self._vignette
        frame += self._grain[frame_idx % len(self._grain)][..., None] * 2.1

        # Global fade in / out.
        total = self.timeline["total"]
        fade = 1.0
        if t < 0.35:
            fade = min(fade, smooth(t / 0.35))
        remaining = total - t
        if remaining < 0.55:
            fade = min(fade, smooth(remaining / 0.55))
        if fade < 1.0:
            frame *= fade

        return np.clip(frame, 0.0, 255.0).astype(np.uint8)

    def render_poster(self, frame_idx: int | None = None) -> Image.Image:
        if frame_idx is None:
            frame_idx = max(0, min(self.timeline["frames"] - 1, int(self.timeline["frames"] * 0.45)))
        return Image.fromarray(self.render_frame(frame_idx), mode="RGB")
