"""Дизайн GameShop: аватар, баннер, обложки товаров."""
from __future__ import annotations

import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))

from PIL import Image, ImageDraw, ImageFilter  # noqa: E402

OUT = BASE / "assets" / "design"
OUT.mkdir(parents=True, exist_ok=True)

FONT_DIRS = [
    BASE.parent / "vpn_bot" / "vpn_brand" / "fonts",
    BASE / "assets" / "fonts",
]
BOLD = REG = None
for d in FONT_DIRS:
    if (d / "Unbounded.ttf").exists():
        BOLD = d / "Unbounded.ttf"
        REG = d / "Manrope.ttf"
        break

from PIL import ImageFont  # noqa: E402


def font(size: int, bold: bool = True):
    path = BOLD if bold else REG
    if path and Path(path).exists():
        try:
            return ImageFont.truetype(str(path), size)
        except Exception:
            pass
    return ImageFont.load_default()


BG_TOP = (12, 10, 24)
BG_BOT = (40, 22, 74)
ACC = (167, 139, 250)       # фиолетовый
CYAN = (94, 234, 212)       # бирюзовый
WHITE = (245, 246, 252)
GREY = (150, 155, 180)


def gradient(w: int, h: int, top=BG_TOP, bot=BG_BOT) -> Image.Image:
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(1, h - 1)
        col = tuple(int(top[i] * (1 - t) + bot[i] * t) for i in range(3))
        d.line([(0, y), (w, y)], fill=col)
    # мягкое свечение
    glow = Image.new("RGB", (w, h), (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([w * 0.55, -h * 0.3, w * 1.25, h * 0.55], fill=(60, 30, 110))
    glow = glow.filter(ImageFilter.GaussianBlur(120))
    img = Image.blend(img, glow, 0.45)
    return img


def avatar() -> Path:
    size = 512
    img = gradient(size, size)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([70, 70, size - 70, size - 70], radius=90,
                        outline=ACC, width=6)
    d.text((size // 2, size // 2 - 20), "GS", font=font(180), fill=WHITE, anchor="mm")
    d.text((size // 2, size // 2 + 110), "GameShop", font=font(40, bold=False),
           fill=CYAN, anchor="mm")
    out = OUT / "avatar.png"
    img.save(out)
    return out


def banner() -> Path:
    w, h = 1920, 1080
    img = gradient(w, h)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w, 14], fill=ACC)
    d.text((100, 110), "GameShop", font=font(110), fill=WHITE)
    d.text((104, 250), "цифровые игровые товары", font=font(46, bold=False), fill=CYAN)
    items = ["Steam пополнение", "Telegram Premium", "Discord Nitro",
             "Roblox Robux", "Fortnite V-Bucks"]
    y = 420
    for it in items:
        d.rounded_rectangle([100, y, 900, y + 92], radius=24,
                            fill=(26, 22, 44), outline=(70, 60, 110), width=2)
        d.ellipse([140, y + 32, 172, y + 64], fill=ACC)
        d.text((200, y + 20), it, font=font(44), fill=WHITE)
        y += 116
    d.rounded_rectangle([1020, 400, 1820, 640], radius=36, fill=ACC)
    d.text((1080, 436), "за 2 минуты", font=font(64), fill=(18, 14, 30))
    d.text((1082, 540), "автовыдача после оплаты", font=font(32, bold=False),
           fill=(18, 14, 30))
    d.text((1024, 700), "t.me/GameShop", font=font(56), fill=CYAN)
    out = OUT / "banner.png"
    img.save(out)
    return out


def cover(name: str, sub: str, price: str, accent, filename: str) -> Path:
    size = 800
    img = gradient(size, size)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([40, 40, size - 40, size - 40], radius=48,
                        outline=accent, width=5, fill=(20, 17, 36))
    d.text((size // 2, 220), name, font=font(58), fill=WHITE, anchor="mm")
    if sub:
        d.text((size // 2, 300), sub, font=font(40, bold=False), fill=CYAN, anchor="mm")
    d.rounded_rectangle([170, 400, size - 170, 520], radius=30, fill=accent)
    d.text((size // 2, 460), price, font=font(64), fill=(18, 14, 30), anchor="mm")
    d.text((size // 2, 620), "автовыдача", font=font(34, bold=False), fill=CYAN, anchor="mm")
    d.text((size // 2, 680), "после оплаты", font=font(34, bold=False), fill=GREY, anchor="mm")
    out = OUT / filename
    img.save(out)
    return out


def main() -> int:
    print("аватар:", avatar())
    print("баннер:", banner())
    covers = [
        ("Telegram Premium", "3 месяца", "1400 ₽", ACC, "cover_tg3.png"),
        ("Telegram Premium", "6 месяцев", "1850 ₽", ACC, "cover_tg6.png"),
        ("Telegram Premium", "12 месяцев", "3300 ₽", ACC, "cover_tg12.png"),
        ("Discord Nitro", "1 месяц", "900 ₽", (120, 140, 255), "cover_discord.png"),
        ("Roblox", "5000 Robux", "15000 ₽", (255, 90, 90), "cover_roblox.png"),
        ("Fortnite", "800 V-Bucks", "2700 ₽", (255, 200, 60), "cover_vbucks.png"),
        ("Steam", "пополнение 1000 ₽", "1250 ₽", (100, 160, 255), "cover_steam.png"),
    ]
    for name, sub, price, accent, filename in covers:
        print("обложка:", cover(name, sub, price, accent, filename))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
