"""Обложки товаров в неоновом стиле Frolik Shop (800×800).

    python make_covers_neon.py            # пересоздать все обложки из products_seed.json
    python make_covers_neon.py fn_vb1000  # только одну (часть имени файла)

Перезаписывает файлы из поля "photo" в products_seed.json. Нужны Pillow и numpy.
Шрифт — assets/fonts/Montserrat-Italic.ttf (лицензия OFL, лежит рядом).
"""
import json
import math
import random
import sys
from itertools import combinations
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

BASE = Path(__file__).resolve().parent
FONT = BASE / "assets" / "fonts" / "Montserrat-Italic.ttf"
S = 800
DARK = (58, 6, 74, 255)
PINK = (255, 45, 154)

ACCENTS = {
    "Fortnite": (150, 100, 255), "Telegram Premium": (40, 170, 255),
    "Discord Nitro": (110, 125, 255), "Подарочные карты": (50, 220, 185),
    "Steam": (70, 150, 255), "Roblox": (255, 70, 85), "PUBG": (255, 160, 40),
    "Brawl Stars": (255, 205, 40), "Free Fire": (255, 105, 45),
    "Mobile Legends": (65, 135, 255), "Valorant": (255, 70, 95),
    "Minecraft": (90, 210, 100),
}


def font(size: int, weight: int = 900) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(FONT), size)
    f.set_variation_by_axes([weight])
    return f


def background(accent, seed: int) -> Image.Image:
    a = np.array(accent, dtype=float)
    deep = np.array([34, 6, 62], dtype=float)
    mid = deep * 0.35 + a * 0.55
    yy, xx = np.mgrid[0:S, 0:S]
    t = (xx / S * 0.45 + yy / S * 0.55)[..., None]
    arr = deep + (mid - deep) * t
    img = Image.fromarray(arr.clip(0, 255).astype("uint8")).convert("RGBA")

    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((S * 0.1, S * 0.2, S * 0.9, S * 0.85), fill=tuple(accent) + (95,))
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(110)))

    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for k in range(0, S, 50):
        d.line((k, 0, k, S), fill=(255, 255, 255, 13))
        d.line((0, k, S, k), fill=(255, 255, 255, 13))
    rnd = random.Random(seed)
    for _ in range(40):
        x, y, r = rnd.randint(10, S - 10), rnd.randint(10, S - 10), rnd.randint(7, 16)
        col = (255, 255, 255, rnd.randint(26, 55))
        kind = rnd.choice("pcs")
        if kind == "p":
            d.line((x - r, y, x + r, y), fill=col, width=3)
            d.line((x, y - r, x, y + r), fill=col, width=3)
        elif kind == "c":
            d.ellipse((x - r, y - r, x + r, y + r), outline=col, width=3)
        else:
            pts = [(x + r * (1 if i % 2 == 0 else .45) * math.cos(math.pi / 5 * i - math.pi / 2),
                    y + r * (1 if i % 2 == 0 else .45) * math.sin(math.pi / 5 * i - math.pi / 2))
                   for i in range(10)]
            d.polygon(pts, outline=col)
    img = Image.alpha_composite(img, layer)

    vig = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(vig).rectangle((0, 0, S, S), outline=(10, 0, 25, 210), width=90)
    return Image.alpha_composite(img, vig.filter(ImageFilter.GaussianBlur(60)))


def best_split(text: str, f: ImageFont.FreeTypeFont, n: int, stroke: int) -> list[str]:
    """Делит текст на n строк так, чтобы самая широкая строка была как можно уже (без «сирот»)."""
    words = text.split()
    best, best_w = None, 1e9
    for cuts in combinations(range(1, len(words)), n - 1):
        idx = (0, *cuts, len(words))
        lines = [" ".join(words[idx[i]:idx[i + 1]]) for i in range(n)]
        width = max(f.getlength(x) for x in lines) + stroke * 2
        if width < best_w:
            best, best_w = lines, width
    return best or [text]


def fit_title(text: str, max_w: int = 660, max_h: int = 330):
    words = text.split()
    for size in range(108, 36, -4):
        f = font(size)
        stroke = max(5, size // 13)
        for n in range(1, min(3, len(words)) + 1):
            lines = best_split(text, f, n, stroke)
            width = max(f.getlength(x) for x in lines) + stroke * 2
            if width <= max_w and len(lines) * int(size * 1.12) <= max_h:
                return f, stroke, lines
    f = font(36)
    return f, 5, best_split(text, f, min(3, len(words)), 5)


def title_block(img: Image.Image, text: str, accent, cy: int) -> Image.Image:
    f, stroke, lines = fit_title(text)
    lh = int(f.size * 1.12)
    top = cy - len(lines) * lh // 2
    glow, shadow, main = (Image.new("RGBA", (S, S), (0, 0, 0, 0)) for _ in range(3))
    gd, sd, md = ImageDraw.Draw(glow), ImageDraw.Draw(shadow), ImageDraw.Draw(main)
    for i, line in enumerate(lines):
        box = f.getbbox(line, stroke_width=stroke)
        x = S // 2 - (box[0] + box[2]) // 2
        y = top + i * lh
        gd.text((x, y), line, font=f, fill=tuple(accent) + (255,), stroke_width=stroke + 6,
                stroke_fill=tuple(accent) + (255,))
        for k in range(1, 11):
            sd.text((x + k, y + k * 1.1), line, font=f, fill=DARK, stroke_width=stroke, stroke_fill=DARK)
        md.text((x, y), line, font=f, fill=(255, 255, 255, 255), stroke_width=stroke,
                stroke_fill=tuple(accent) + (255,))
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(24)))
    img = Image.alpha_composite(img, shadow)
    return Image.alpha_composite(img, main)


def centered(d: ImageDraw.ImageDraw, y: int, text: str, f, fill, **kw) -> None:
    w = d.textlength(text, font=f)
    d.text(((S - w) / 2, y), text, font=f, fill=fill, **kw)


def make(item: dict, index: int) -> Image.Image:
    accent = ACCENTS.get(item["category"], PINK)
    img = background(accent, seed=index + 3)
    d = ImageDraw.Draw(img, "RGBA")

    # плашка с названием магазина
    pf = font(27, 800)
    label = "FROLIK SHOP"
    w = d.textlength(label, font=pf) + 64
    d.rounded_rectangle(((S - w) / 2, 52, (S + w) / 2, 106), radius=27,
                        fill=(20, 4, 40, 170), outline=tuple(accent) + (255,), width=3)
    centered(d, 63, label, pf, (255, 255, 255, 255))

    img = title_block(img, item["title"], accent, cy=330)
    d = ImageDraw.Draw(img, "RGBA")

    # ценник
    price = f"{int(item['price']):,}".replace(",", " ") + " ₽"
    prf = font(78, 900)
    bw = max(360, d.textlength(price, font=prf) + 110)
    x0, x1, y0, y1 = (S - bw) / 2, (S + bw) / 2, 560, 690
    d.rounded_rectangle((x0 + 8, y0 + 10, x1 + 8, y1 + 10), radius=40, fill=DARK)
    d.rounded_rectangle((x0, y0, x1, y1), radius=40, fill=tuple(accent) + (255,),
                        outline=(255, 255, 255, 255), width=4)
    centered(d, y0 + 22, price, prf, (255, 255, 255, 255), stroke_width=5, stroke_fill=DARK)

    centered(d, 726, "автовыдача после оплаты", font(29, 700), (255, 255, 255, 215))
    return img.convert("RGB")


def main() -> None:
    seed = json.loads((BASE / "products_seed.json").read_text(encoding="utf-8-sig"))
    only = sys.argv[1] if len(sys.argv) > 1 else ""
    made = 0
    for i, item in enumerate(seed):
        photo = item.get("photo") or ""
        if not photo or only not in photo:
            continue
        out = BASE / photo
        out.parent.mkdir(parents=True, exist_ok=True)
        make(item, i).save(out, optimize=True)
        made += 1
        print("OK", photo)
    print(f"Готово: {made}")


if __name__ == "__main__":
    main()
