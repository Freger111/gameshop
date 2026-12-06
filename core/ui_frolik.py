"""Оформление Frolik Shop в стиле tuzshop: баннеры, меню 2×2, категории в 2 колонки.

Подключается к bot.py одной строкой:  from core import config, design, keyboards as kb, payments, ui_frolik as ui
Старый core/keyboards.py не трогаем — всё остальное (товары, оплата, админка) работает как раньше.
"""
from __future__ import annotations

import os

from core import config, keyboards as kb

# ---- ссылки/настройки (необязательно) -------------------------------------------
# Канал с отзывами: REVIEWS_URL=https://t.me/ваш_канал в .env. Если пусто — кнопка покажет заглушку.
REVIEWS_URL = getattr(config, "REVIEWS_URL", "") or os.getenv("REVIEWS_URL", "")

# Кастомные эмодзи-иконки на кнопках (Bot API 9.4). Работают, только если у владельца бота
# есть Telegram Premium (или у бота куплены доп. юзернеймы на Fragment). Иначе поле игнорируется
# и кнопка просто остаётся с обычным эмодзи в тексте. Заполните ID сами: {"магазин": "5368324170671202286"}
ICONS: dict[str, str] = {}

# Обычные эмодзи для категорий (по ключевому слову в названии)
CATEGORY_EMOJI = [
    ("fortnite", "🎯"), ("gta", "🚗"), ("roblox", "🧱"), ("valorant", "🔫"),
    ("brawl", "🥊"), ("clash", "⚔️"), ("spotify", "🎧"), ("chatgpt", "🤖"),
    ("claude", "🤖"), ("epic", "🎮"), ("steam", "💨"), ("playstation", "🕹"),
    ("звезд", "⭐"), ("премиум", "💜"), ("pubg", "🪖"), ("discord", "💬"),
    ("telegram", "✈️"), ("разное", "🛍"), ("obs", "📺"), ("пак", "🎁"),
]

WELCOME = "👋 Добро пожаловать в <b>{shop}</b>!\nВыберите раздел ниже 👇"


# ---- примитивы -----------------------------------------------------------------
def _btn(text: str, *, cb: str | None = None, url: str | None = None, icon: str = "") -> dict:
    b: dict = {"text": text}
    if url:
        b["url"] = url
    else:
        b["callback_data"] = cb or "menu"
    icon_id = ICONS.get(icon)
    if icon_id:
        b["icon_custom_emoji_id"] = icon_id
    return b


def _rows(buttons: list[dict], per_row: int = 2) -> list[list[dict]]:
    return [buttons[i:i + per_row] for i in range(0, len(buttons), per_row)]


def _emoji_for(name: str) -> str:
    low = name.lower()
    for key, emoji in CATEGORY_EMOJI:
        if key in low:
            return emoji
    return "🛍"


def _category_name(item) -> str:
    """db.categories() может вернуть строки, кортежи или словари — берём название."""
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        for key in ("category", "name", "title"):
            if item.get(key):
                return str(item[key])
    if isinstance(item, (tuple, list)) and item:
        return str(item[0])
    return str(item)


# ---- клавиатуры ----------------------------------------------------------------
def main_menu(is_admin: bool = False) -> dict:
    reviews = (_btn("Отзывы ⭐", url=REVIEWS_URL, icon="reviews") if REVIEWS_URL
               else _btn("Отзывы ⭐", cb="reviews", icon="reviews"))
    rows = [
        [_btn("Магазин 🔥", cb="catalog", icon="shop"), _btn("Профиль 🪪", cb="profile", icon="profile")],
        [reviews, _btn("Поддержка 👮", cb="support", icon="support")],
    ]
    if is_admin:
        rows.append([_btn("⚙️ Админ-панель", cb="adm")])
    return {"inline_keyboard": rows}


def categories(items: list) -> dict:
    """Категории в 2 колонки + «Поиск», «Все товары» и «Назад» — как в tuzshop.
    Порядок и значки берём из keyboards.py, чтобы популярные разделы шли первыми."""
    order = getattr(kb, "CATEGORY_ORDER", [])
    icons = getattr(kb, "CATEGORY_ICONS", {})

    def rank(item) -> int:
        name = _category_name(item)
        return order.index(name) if name in order else 99

    buttons = []
    for item in sorted(items, key=rank):
        name = _category_name(item)
        icon = icons.get(name) or _emoji_for(name)
        buttons.append(_btn(f"{icon} {name}", cb=f"cat:{name}"[:64]))
    rows = _rows(buttons, 2)
    rows.append([_btn("🔍 Поиск", cb="search"), _btn("📋 Все товары", cb="cat_all")])
    rows.append([_btn("Назад", cb="menu")])
    return {"inline_keyboard": rows}


def profile_menu() -> dict:
    return {"inline_keyboard": [
        [_btn("📦 Мои покупки", cb="my"), _btn("🎁 Промокод", cb="promo")],
        [_btn("👥 Пригласить друзей", cb="invite"), _btn("🎁 Бесплатный пак", cb="free")],
        [_btn("📄 Документы", cb="docs"), _btn("❓ Помощь", cb="help")],
        [_btn("Назад", cb="menu")],
    ]}


def back_to_menu() -> dict:
    return {"inline_keyboard": [[_btn("Назад", cb="menu")]]}
