"""Оформление: баннер магазина и обложки товаров.

Шрифты ищутся в assets/fonts (в репозитории), затем в системе.
Так баннер одинаково выглядит на Windows и на Linux-хостинге.
"""
from __future__ import annotations

import io
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ASSETS = Path(__file__).resolve().parent.parent / "assets"

PALETTES = [
    ((124, 92, 255), (58, 215, 255)),
    ((255, 92, 160), (124, 92, 255)),
    ((255, 178, 60), (255, 92, 120)),
    ((60, 200, 140), (58, 215, 255)),
    ((120, 120, 255), (200, 120, 255)),
]

WHITE = (245, 246, 252)
MUTED = (170, 176, 205)
CYAN = (94, 234, 212)
DARK = (18, 16, 30)


def _font(name: str, size: int):
    candidates = [
        ASSETS / "fonts" / name,
        Path("C:/Windows/Fonts") / name,
        Path("/usr/share/fonts/truetype/dejavu") / name,
        Path("/usr/share/fonts") / name,
    ]
    for path in candidates:
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size)
            except Exception:
                continue
    return ImageFont.load_default()


def font_bold(size: int):
    return _font("Unbounded.ttf", size)


def font_reg(size: int):
    return _font("Manrope.ttf", size)


def _gradient(size: tuple[int, int], colors: tuple) -> Image.Image:
    w, h = size
    img = Image.new("RGB", size, colors[0])
    draw = ImageDraw.Draw(img)
    c1, c2 = colors
    for y in range(h):
        t = y / max(1, h - 1)
        color = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))
        draw.line([(0, y), (w, y)], fill=color)
    return img


def _round_corners(img: Image.Image, radius: int) -> Image.Image:
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, img.size[0] - 1, img.size[1] - 1],
                                           radius=radius, fill=255)
    out = Image.new("RGBA", img.size, (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out


def banner(title: str = "Frolik Shop", subtitle: str = "цифровые игровые товары") -> bytes:
    """Баннер для приветствия."""
    img = _gradient((1200, 480), ((14, 11, 26), (52, 28, 96)))
    draw = ImageDraw.Draw(img)

    # декоративные круги
    draw.ellipse([860, -140, 1360, 360], fill=(124, 92, 255))
    draw.ellipse([1010, 210, 1390, 590], fill=(58, 215, 255))
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rounded_rectangle([60, 110, 760, 380], radius=36, fill=(10, 12, 22, 200))
    img = Image.alpha_composite(img.convert("RGBA"), overlay)

    draw = ImageDraw.Draw(img)
    draw.text((105, 150), title, font=font_bold(74), fill=WHITE)
    draw.text((107, 250), subtitle, font=font_reg(30), fill=CYAN)
    draw.text((107, 300), "автовыдача после оплаты", font=font_reg(24), fill=MUTED)

    out = io.BytesIO()
    img.convert("RGB").save(out, "JPEG", quality=92)
    return out.getvalue()


def cover(title: str, index: int = 0) -> bytes:
    """Обложка товара: градиент + название."""
    colors = PALETTES[index % len(PALETTES)]
    img = _gradient((900, 600), colors)
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rounded_rectangle([50, 340, 850, 560], radius=28, fill=(10, 12, 20, 190))
    img = Image.alpha_composite(img.convert("RGBA"), overlay)

    draw = ImageDraw.Draw(img)
    lines = textwrap.wrap(title, width=18)[:3]
    y = 380
    for line in lines:
        draw.text((80, y), line, font=font_bold(44), fill=WHITE)
        y += 50
    draw.text((80, 60), "Frolik Shop", font=font_bold(28), fill=WHITE)

    out = io.BytesIO()
    _round_corners(img.convert("RGB"), 24).convert("RGB").save(out, "JPEG", quality=92)
    return out.getvalue()
