"""Аватарка бота Frolik Shop (640×640). Запуск: python make_avatar.py → assets/avatar_frolik.png
Использует фон и шрифт из make_banners.py. Загрузить в Telegram: @BotFather → /setuserpic.
"""
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import make_banners as mb

S = 640
mb.W = mb.H = S
PINK = mb.PINK


def font(size: int, weight: int = 900) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(mb.FONT_PATH, size)
    f.set_variation_by_axes([weight])
    return f


def neon_text(img, text, f, cx, cy, stroke, depth=10):
    box = f.getbbox(text, stroke_width=stroke)
    x = cx - (box[0] + box[2]) // 2
    y = cy - (box[1] + box[3]) // 2
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(glow).text((x, y), text, font=f, fill=PINK + (255,),
                              stroke_width=stroke + 5, stroke_fill=PINK + (255,))
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(22)))
    sh = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    for i in range(1, depth + 1):
        sd.text((x + i, y + i * 1.1), text, font=f, fill=(58, 6, 74, 255),
                stroke_width=stroke, stroke_fill=(58, 6, 74, 255))
    img = Image.alpha_composite(img, sh)
    top = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(top).text((x, y), text, font=f, fill=(255, 255, 255, 255),
                             stroke_width=stroke, stroke_fill=PINK + (255,))
    return Image.alpha_composite(img, top)


img = mb.background()
# кольцо в безопасной зоне (Telegram обрезает аватар в круг)
ring = Image.new("RGBA", (S, S), (0, 0, 0, 0))
ImageDraw.Draw(ring).ellipse((34, 34, S - 34, S - 34), outline=PINK + (150,), width=6)
img = Image.alpha_composite(img, ring.filter(ImageFilter.GaussianBlur(1.2)))

img = neon_text(img, "F", font(400), S // 2 - 6, S // 2 - 40, stroke=17, depth=14)
img = neon_text(img, "SHOP", font(92), S // 2, S - 135, stroke=7, depth=6)

out = "assets/avatar_frolik.png"
img.convert("RGB").save(out)
print("OK", out)
