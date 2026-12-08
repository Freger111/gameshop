"""Оформление Frolik Shop в стиле tuzshop: баннеры, меню 2×2, категории в 2 колонки.

Подключается к bot.py одной строкой:  from core import config, design, keyboards as kb, payments, ui_frolik as ui
Старый core/keyboards.py не трогаем — всё остальное (товары, оплата, админка) работает как раньше.
"""
from __future__ import annotations

import json
import os
import re

from core import config, keyboards as kb

# ---- ссылки/настройки (необязательно) -------------------------------------------
# Канал с отзывами: REVIEWS_URL=https://t.me/ваш_канал в .env. Если пусто — кнопка покажет заглушку.
REVIEWS_URL = getattr(config, "REVIEWS_URL", "") or os.getenv("REVIEWS_URL", "")

# Кастомные (премиум) эмодзи на кнопках и цвета кнопок. Хранятся в базе (настройки),
# меняются командами админа прямо в чате: /icon, /icons, /style (см. icon_help()).
# Иконки показываются, только если у владельца бота есть Telegram Premium.
ICONS: dict[str, str] = {}
STYLES: dict[str, str] = {}
DEFAULT_STYLES = {          # цвета по умолчанию: primary — синий, success — зелёный, danger — красный
    "shop": "primary", "buy": "success", "paid": "success", "admok": "success",
    "cancel": "danger", "admno": "danger",
}
DECOR = True                # выключается само, если Telegram отказался принимать иконки/цвета
_decor_fails = 0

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


# ---- премиум-эмодзи и цвета ------------------------------------------------------
_EXACT = {"profile": "profile", "reviews": "reviews", "support": "support", "search": "search",
          "cat_all": "all", "my": "my", "promo": "promo", "invite": "invite", "free": "free",
          "docs": "docs", "help": "help", "adm": "admin", "gal": "gallery"}
_LEAD = re.compile(r"^[^\w«\"(]+")
_TAIL = re.compile(r"[^\w»\".!?)]+$")


def _plain(text: str) -> str:
    """Текст кнопки без эмодзи по краям (чтобы иконка не дублировала смайлик)."""
    return _TAIL.sub("", _LEAD.sub("", text)).strip()


def key_for(btn: dict) -> str | None:
    """Определяет «ключ» кнопки — по нему подбираются иконка и цвет."""
    text = btn.get("text", "")
    cb = btn.get("callback_data")
    if not cb:
        return "reviews" if _plain(text).lower().startswith("отзывы") else None
    if cb == "catalog":
        return "shop" if _plain(text).lower().startswith("магазин") else "back"
    if cb == "menu":
        return "back" if text.startswith(("←", "◀")) or _plain(text).lower().startswith("назад") else "menu"
    if cb in _EXACT:
        return _EXACT[cb]
    if cb.startswith("cat:"):
        return cb[4:]
    return cb.split(":", 1)[0]


def load(db) -> None:
    """Читает иконки и цвета из базы (вызывается при старте и после /icon, /style)."""
    for target, name in ((ICONS, "ui_icons"), (STYLES, "ui_styles")):
        try:
            data = json.loads(db.get_setting(name) or "{}")
        except Exception:
            data = {}
        target.clear()
        target.update({str(k): str(v) for k, v in data.items()})


def _save(db, target: dict, name: str, key: str, value: str | None) -> None:
    if value:
        target[key] = value
    else:
        target.pop(key, None)
    db.set_setting(name, json.dumps(target, ensure_ascii=False))


def set_icon(db, key: str, emoji_id: str | None) -> None:
    _save(db, ICONS, "ui_icons", key, emoji_id)


def set_style(db, key: str, style: str | None) -> None:
    _save(db, STYLES, "ui_styles", key, style)


def decorate(markup: dict | None) -> dict | None:
    """Возвращает копию клавиатуры с иконками (icon_custom_emoji_id) и цветами (style)."""
    if not markup or not DECOR or "inline_keyboard" not in markup:
        return markup
    rows = []
    for row in markup["inline_keyboard"]:
        new_row = []
        for btn in row:
            btn = dict(btn)
            key = key_for(btn)
            if key:
                style = STYLES.get(key) or DEFAULT_STYLES.get(key)
                if style:
                    btn["style"] = style
                icon = ICONS.get(key)
                if icon:
                    btn["icon_custom_emoji_id"] = icon
                    btn["text"] = _plain(btn["text"]) or btn["text"]
            new_row.append(btn)
        rows.append(new_row)
    return {**markup, "inline_keyboard": rows}


def decor_failed() -> None:
    """Вызывается, когда сообщение с иконками не ушло, а без них ушло."""
    global DECOR, _decor_fails
    _decor_fails += 1
    if _decor_fails >= 2:
        DECOR = False


def icon_help() -> str:
    return (
        "🎨 <b>Премиум-эмодзи и цвета кнопок</b>\n\n"
        "<b>/icon ключ 🔥</b> — поставить иконку (вставьте премиум-эмодзи из панели эмодзи)\n"
        "<b>/icon ключ -</b> — убрать иконку\n"
        "<b>/style ключ success</b> — цвет: <code>primary</code> синий, <code>success</code> зелёный, "
        "<code>danger</code> красный, <code>-</code> убрать\n"
        "<b>/icons</b> — что настроено сейчас\n\n"
        "<b>Ключи:</b> shop, profile, reviews, support, back, search, all, my, promo, invite, "
        "free, docs, help, buy, card, crypto, paid, cancel, admok, admno, а для разделов — их название "
        "(например <code>Fortnite</code>).\n\n"
        "Иконки видны, только если у владельца бота есть Telegram Premium."
    )


def icons_overview() -> str:
    lines = ["🎨 <b>Сейчас настроено</b>", ""]
    keys = sorted(set(ICONS) | set(STYLES) | set(DEFAULT_STYLES))
    for k in keys:
        icon = f"иконка <code>{ICONS[k]}</code>" if k in ICONS else "без иконки"
        style = STYLES.get(k) or DEFAULT_STYLES.get(k) or "—"
        lines.append(f"• <b>{k}</b>: {icon}, цвет {style}")
    return "\n".join(lines)
