"""Обложки для товаров из products_seed.json (генерирует отсутствующие)."""
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))

from PIL import Image, ImageDraw, ImageFilter, ImageFont  # noqa: E402

OUT = BASE / "assets" / "design"
OUT.mkdir(parents=True, exist_ok=True)
FONT_DIRS = [BASE.parent / "vpn_bot" / "vpn_brand" / "fonts", BASE / "assets" / "fonts"]
BOLD = REG = None
for d in FONT_DIRS:
    if (d / "Unbounded.ttf").exists():
        BOLD, REG = d / "Unbounded.ttf", d / "Manrope.ttf"
        break


def font(size, bold=True):
    path = BOLD if bold else REG
    if path and Path(path).exists():
        try:
            return ImageFont.truetype(str(path), size)
        except Exception:
            pass
    return ImageFont.load_default()


def gradient(w, h):
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    top, bot = (12, 10, 24), (40, 22, 74)
    for y in range(h):
        t = y / max(1, h - 1)
        d.line([(0, y), (w, y)], fill=tuple(int(top[i] * (1 - t) + bot[i] * t) for i in range(3)))
    glow = Image.new("RGB", (w, h), (0, 0, 0))
    ImageDraw.Draw(glow).ellipse([w * 0.5, -h * 0.3, w * 1.2, h * 0.5], fill=(60, 30, 110))
    return Image.blend(img, glow.filter(ImageFilter.GaussianBlur(120)), 0.45)


ACCENTS = {
    "Подписки": (167, 139, 250),
    "Подарочные карты": (94, 234, 212),
    "Steam": (100, 160, 255),
    "Игровая валюта": (255, 200, 60),
    "Игры": (120, 220, 120),
}


def wrap(text, width=20):
    lines, cur = [], ""
    for w in text.split():
        if len(cur) + len(w) + 1 <= width:
            cur = (cur + " " + w).strip()
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def make(title, price, category, filename):
    size = 800
    img = gradient(size, size)
    d = ImageDraw.Draw(img)
    accent = ACCENTS.get(category, (167, 139, 250))
    d.rounded_rectangle([40, 40, size - 40, size - 40], radius=48,
                        outline=accent, width=5, fill=(20, 17, 36))
    lines = wrap(title)
    total = len(lines) * 62
    y = 200 - total // 2
    for line in lines:
        d.text((size // 2, y), line, font=font(48), fill=(245, 246, 252), anchor="mm")
        y += 62
    d.rounded_rectangle([170, 430, size - 170, 550], radius=30, fill=accent)
    d.text((size // 2, 490), f"{price} ₽", font=font(64), fill=(18, 14, 30), anchor="mm")
    d.text((size // 2, 640), "автовыдача", font=font(34, bold=False), fill=(94, 234, 212), anchor="mm")
    d.text((size // 2, 700), "после оплаты", font=font(34, bold=False), fill=(150, 155, 180), anchor="mm")
    img.save(OUT / filename)


seed = json.loads((BASE / "products_seed.json").read_text(encoding="utf-8"))
made = 0
for item in seed:
    photo = item.get("photo") or ""
    if not photo:
        continue
    path = BASE / photo
    if path.exists():
        continue
    make(item["title"], item["price"], item.get("category", "Разное"), path.name)
    made += 1
    print("обложка:", path.name)
print("сгенерировано:", made)
