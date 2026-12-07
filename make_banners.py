"""Генерация баннеров Frolik Shop (запускать один раз на ПК, Pillow нужен только здесь).

    python make_banners.py

Создаёт assets/banner_main.jpg и assets/banner_shop.jpg.
Шрифт: Montserrat Italic (variable) — положите рядом файл fonts/Montserrat-Italic.ttf
или поправьте FONT_PATH.
"""
import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1280, 420
FONT_PATH = next((p for p in (
    "assets/fonts/Montserrat-Italic.ttf",
    "fonts/Montserrat-Italic.ttf",
    "/usr/share/fonts/truetype/google-fonts/ofl/montserrat/Montserrat-Italic[wght].ttf",
) if Path(p).exists()), None)

PINK = (255, 45, 154)
DEEP = (46, 8, 82)
MAGENTA = (176, 18, 138)


def background() -> Image.Image:
    img = Image.new("RGB", (W, H))
    px = img.load()
    for y in range(H):
        for x in range(W):
            t = (x / W * 0.55 + y / H * 0.45)
            r = int(DEEP[0] + (MAGENTA[0] - DEEP[0]) * t)
            g = int(DEEP[1] + (MAGENTA[1] - DEEP[1]) * t)
            b = int(DEEP[2] + (MAGENTA[2] - DEEP[2]) * t)
            px[x, y] = (r, g, b)
    img = img.convert("RGBA")

    # мягкое свечение в центре
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((W * 0.18, H * 0.05, W * 0.82, H * 0.95), fill=PINK + (90,))
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(90)))

    # тонкая сетка
    grid = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grid)
    for x in range(0, W, 48):
        gd.line((x, 0, x, H), fill=(255, 255, 255, 14), width=1)
    for y in range(0, H, 48):
        gd.line((0, y, W, y), fill=(255, 255, 255, 14), width=1)
    img = Image.alpha_composite(img, grid)

    # россыпь значков: плюсики, кружки, звёзды
    rnd = random.Random(7)
    deco = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dd = ImageDraw.Draw(deco)
    for _ in range(46):
        x, y = rnd.randint(10, W - 10), rnd.randint(10, H - 10)
        s = rnd.randint(7, 17)
        kind = rnd.choice("pcs")
        col = (255, 255, 255, rnd.randint(28, 60))
        if kind == "p":
            dd.line((x - s, y, x + s, y), fill=col, width=3)
            dd.line((x, y - s, x, y + s), fill=col, width=3)
        elif kind == "c":
            dd.ellipse((x - s, y - s, x + s, y + s), outline=col, width=3)
        else:
            pts = []
            for i in range(10):
                a = math.pi / 5 * i - math.pi / 2
                rad = s * (1.0 if i % 2 == 0 else 0.45)
                pts.append((x + rad * math.cos(a), y + rad * math.sin(a)))
            dd.polygon(pts, outline=col)
    img = Image.alpha_composite(img, deco)

    # затемнение по краям
    vig = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(vig).rectangle((0, 0, W, H), outline=(10, 0, 25, 200), width=70)
    return Image.alpha_composite(img, vig.filter(ImageFilter.GaussianBlur(55)))


def fit_font(text: str, max_w: int, start: int = 330) -> ImageFont.FreeTypeFont:
    size = start
    while size > 40:
        f = ImageFont.truetype(FONT_PATH, size)
        f.set_variation_by_axes([900])
        box = f.getbbox(text, stroke_width=size // 14)
        if box[2] - box[0] <= max_w:
            return f
        size -= 6
    return f


def title(img: Image.Image, text: str, max_w: int) -> Image.Image:
    f = fit_font(text, max_w)
    stroke = max(6, f.size // 13)
    cx, cy = W // 2, H // 2
    box = f.getbbox(text, stroke_width=stroke)
    x = cx - (box[0] + box[2]) // 2
    y = cy - (box[1] + box[3]) // 2

    # неоновое свечение
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).text((x, y), text, font=f, fill=PINK + (255,), stroke_width=stroke + 6,
                              stroke_fill=PINK + (255,))
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(26)))

    # тёмная «глубина» под буквами
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    for i in range(1, 15):
        sd.text((x + i, y + i * 1.1), text, font=f, fill=(58, 6, 74, 255),
                stroke_width=stroke, stroke_fill=(58, 6, 74, 255))
    img = Image.alpha_composite(img, shadow)

    # обводка + белая заливка
    main = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(main).text((x, y), text, font=f, fill=(255, 255, 255, 255),
                              stroke_width=stroke, stroke_fill=PINK + (255,))
    return Image.alpha_composite(img, main)


def tagline(img: Image.Image, text: str) -> Image.Image:
    f = ImageFont.truetype(FONT_PATH, 34)
    f.set_variation_by_axes([700])
    d = ImageDraw.Draw(img)
    w = d.textlength(text, font=f)
    d.text(((W - w) / 2, H - 78), text, font=f, fill=(255, 255, 255, 215))
    return img


def build(text: str, out: str, tag: str | None = None, max_w: int = 1060) -> None:
    img = title(background(), text, max_w)
    if tag:
        img = tagline(img, tag)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out, "JPEG", quality=92)
    print("OK", out)


if __name__ == "__main__":
    if not FONT_PATH:
        raise SystemExit("Нет шрифта Montserrat-Italic.ttf (положите в fonts/)")
    build("FROLIK SHOP", "assets/banner_main.jpg", max_w=1080)
    build("МАГАЗИН", "assets/banner_shop.jpg", max_w=900)
