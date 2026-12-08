"""Frolik Shop — магазин цифровых товаров с автовыдачей.

Цены в рублях, оплата по реквизитам с подтверждением админом
или через ЮKassa (если заданы ключи).

Запуск:       python bot.py
Самопроверка: python bot.py --selftest   (без токена и без сети)
"""
from __future__ import annotations

import gzip
import json
import os
import sys
import threading
import time
import traceback
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import config, design, keyboards as kb, payments, ui_frolik as ui  # noqa: E402
from core.storage import (STATUS_AWAITING, STATUS_CANCELED, STATUS_NO_STOCK,  # noqa: E402
                          STATUS_PAID, STATUS_PENDING, Storage)


# ---------------------------------------------------------------- Telegram API
def _multipart(fields: dict, files: dict) -> tuple[bytes, str]:
    boundary = "----shop" + uuid.uuid4().hex
    parts: list[bytes] = []
    for key, value in fields.items():
        if value is None:
            continue
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False)
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"'
                     f"\r\n\r\n{value}\r\n".encode("utf-8"))
    for key, (filename, data, mime) in files.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"; '
                     f'filename="{filename}"\r\nContent-Type: {mime}\r\n\r\n'.encode("utf-8"))
        parts.append(data)
        parts.append(b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


class Telegram:
    def __init__(self, token: str, transport=None):
        self.token = token
        self.transport = transport
        self.base = f"https://api.telegram.org/bot{token}"

    def call(self, method: str, files: dict | None = None, **params) -> dict:
        if self.transport is not None:
            return self.transport(method, params, files)
        import ssl
        import urllib.error
        import urllib.request

        url = f"{self.base}/{method}"
        params = {k: v for k, v in params.items() if v is not None}
        last_error: Exception | None = None
        for attempt in range(4):
            try:
                if files:
                    body, ctype = _multipart(params, files)
                    req = urllib.request.Request(url, data=body,
                                                 headers={"Content-Type": ctype})
                else:
                    req = urllib.request.Request(
                        url, data=json.dumps(params, ensure_ascii=False).encode("utf-8"),
                        headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=60) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except (urllib.error.URLError, ssl.SSLError, TimeoutError, ConnectionError) as exc:
                last_error = exc
                time.sleep(0.6 * (attempt + 1))
        raise last_error if last_error else RuntimeError("telegram call failed")


# ---------------------------------------------------------------- магазин
class ShopBot:
    def __init__(self, tg: Telegram, db: Storage, admins: set[int] | None = None):
        self.tg = tg
        self.db = db
        self.admins = admins or set()
        self.wizards: dict[int, dict] = {}
        self.awaiting_promo: set[int] = set()
        self.awaiting_search: set[int] = set()
        self.awaiting_support: set[int] = set()
        self.awaiting_photo: dict[int, int] = {}
        self.pending_broadcast: dict[int, str] = {}
        self.username = ""
        self.offset = 0
        ui.load(db)

    # ---------- отправка ----------
    def _send(self, method: str, params: dict, markup: dict | None, files: dict | None = None) -> dict:
        """Отправка с иконками/цветами кнопок; если Telegram их не принял — шлём обычные кнопки."""
        fancy = ui.decorate(markup)
        if fancy is not None and fancy != markup:
            try:
                return self.tg.call(method, files=files, reply_markup=fancy, **params)
            except Exception:
                result = self.tg.call(method, files=files, reply_markup=markup, **params)
                ui.decor_failed()
                return result
        return self.tg.call(method, files=files, reply_markup=markup, **params)

    def say(self, chat_id: int, text: str, markup: dict | None = None) -> dict:
        return self._send("sendMessage",
                          dict(chat_id=chat_id, text=text[:4000], parse_mode="HTML",
                               disable_web_page_preview=True), markup)

    def say_photo(self, chat_id: int, photo, caption: str, markup: dict | None = None) -> dict:
        params = dict(chat_id=chat_id, caption=caption[:1000], parse_mode="HTML")
        if isinstance(photo, bytes):
            return self._send("sendPhoto", params, markup,
                              files={"photo": ("cover.jpg", photo, "image/jpeg")})
        return self._send("sendPhoto", {**params, "photo": photo}, markup)

    def send_banner(self, chat_id: int, caption: str, markup: dict) -> None:
        # версия баннера: меняем её, когда обновляем оформление,
        # чтобы старый file_id не залипал в кэше Telegram
        key = "banner_file_id_v4"
        file_id = self.db.get_setting(key)
        if file_id:
            try:
                self.say_photo(chat_id, file_id, caption, markup)
                return
            except Exception:
                pass
        try:
            result = self.say_photo(chat_id, design.banner(config.SHOP_NAME), caption, markup)
            photo = ((result.get("result") or {}).get("photo") or [])
            if photo:
                self.db.set_setting(key, photo[-1]["file_id"])
        except Exception:
            self.say(chat_id, caption, markup)

    def send_screen(self, chat_id: int, key: str, filename: str, caption: str, markup: dict) -> None:
        """Экран с баннером (как в tuzshop): file_id кэшируется, файл берётся из assets/."""
        setting = f"screen_{key}_v1"
        file_id = self.db.get_setting(setting)
        if file_id:
            try:
                self.say_photo(chat_id, file_id, caption, markup)
                return
            except Exception:
                pass
        path = config.ROOT / "assets" / filename
        try:
            result = self.say_photo(chat_id, path.read_bytes(), caption, markup)
            photo = ((result.get("result") or {}).get("photo") or [])
            if photo:
                self.db.set_setting(setting, photo[-1]["file_id"])
        except Exception:
            self.say(chat_id, caption, markup)

    def send_product_card(self, chat_id: int, product: dict, caption: str, markup: dict) -> None:
        photo = (product.get("photo") or "").strip()
        if photo:
            try:
                if photo.startswith("file:"):
                    path = config.ROOT / photo[5:]
                    if path.exists():
                        self.say_photo(chat_id, path.read_bytes(), caption, markup)
                        return
                else:
                    self.say_photo(chat_id, photo, caption, markup)
                    return
            except Exception:
                pass
        cover = product.get("cover") or ""
        if cover and "/" not in cover and len(cover) > 20:
            try:
                self.say_photo(chat_id, cover, caption, markup)
                return
            except Exception:
                pass
        try:
            result = self.say_photo(chat_id, design.cover(product["title"], product["id"]),
                                    caption, markup)
            photo = ((result.get("result") or {}).get("photo") or [])
            if photo:
                self.db.set_cover(product["id"], photo[-1]["file_id"])
        except Exception:
            self.say(chat_id, caption, markup)

    def show_gallery(self, chat_id: int, category: str | None = None) -> None:
        """Показывает товары картинками: фото, обложка или просто подпись."""
        products = self.db.products(category=category)[:10]
        if not products:
            self.say(chat_id, "В этом разделе пока пусто.", kb.back("catalog", "← Разделы"))
            return
        self.say(chat_id, "🖼 <b>Галерея</b>\n\nЛистайте и выбирайте 👇")
        for p in products:
            caption = f"<b>{p['title']}</b>\n💰 {kb.money(p['price'])}"
            try:
                self.send_product_card(
                    chat_id, p, caption,
                    {"inline_keyboard": [[
                        {"text": f"💳 Купить за {kb.money(p['price'])}",
                         "callback_data": f"buy:{p['id']}"},
                        {"text": "Подробнее", "callback_data": f"p:{p['id']}"},
                    ]]})
            except Exception:
                continue

    def send_document(self, chat_id: int, rel_path: str, caption: str) -> bool:
        """Отдаёт файл из папки проекта (цифровой товар)."""
        path = config.ROOT / rel_path
        if not path.exists():
            self.say(chat_id, "⚠️ Файл товара не найден — напишите администратору.")
            return False
        data = path.read_bytes()
        mime = "application/zip" if path.suffix == ".zip" else "application/octet-stream"
        self.tg.call("sendDocument", files={"document": (path.name, data, mime)},
                     chat_id=chat_id, caption=caption[:1000], parse_mode="HTML")
        return True

    def deliver_to_user(self, user_id: int, order_id: int, title: str, item: str) -> None:
        """Выдаёт товар: файл — документом, иначе — текстом."""
        if item.startswith("file:"):
            self.send_document(
                user_id, item[5:],
                f"🎉 <b>Заказ #{order_id}</b>\n\n"
                f"{title}\n\n"
                f"В архиве — оверлеи, экраны, алерты, звуки и инструкция (guide.html).\n"
                f"Файл всегда доступен в «Мои покупки».")
        else:
            self.say(user_id,
                     f"🎉 <b>Заказ #{order_id} выдан</b>\n\n"
                     f"Товар: {title}\n\n"
                     f"<code>{item}</code>\n\n"
                     f"Сохраните это сообщение.", kb.back("my", "📦 Мои покупки"))
        # инструкция по товару
        try:
            order = self.db.order(order_id)
            product = self.db.get_product(order["product_id"]) if order else None
            instruction = (product or {}).get("instruction") or ""
            if instruction:
                self.say(user_id, instruction)
        except Exception:
            pass
        try:
            self.say(user_id, "⭐ Оцените покупку — это поможет другим:", kb.rating(order_id))
        except Exception:
            pass

    def do_search(self, chat_id: int, query: str) -> None:
        q = (query or "").strip().lower()
        if len(q) < 2:
            self.say(chat_id, "Введите минимум 2 символа.")
            return
        found = [p for p in self.db.products(active_only=False)
                 if q in p["title"].lower()
                 or q in (p.get("description") or "").lower()
                 or q in p.get("category", "").lower()]
        if not found:
            self.say(chat_id,
                     f"🔍 По запросу «{query}» ничего не найдено.\n"
                     f"Попробуйте: вбаксы, отряд, pubg, telegram, discord.",
                     kb.back("catalog", "← Каталог"))
            return
        self.say(chat_id, f"🔍 Найдено: {len(found)}\nВыберите товар 👇", kb.catalog(found))

    def save_rating(self, chat_id: int, user_id: int, order_id: int, rating: int) -> None:
        order = self.db.order(order_id)
        if not order or order["user_id"] != user_id:
            self.say(chat_id, "Заказ не найден.")
            return
        if 1 <= rating <= 5:
            self.db.add_review(order_id, user_id, order["product_id"], rating)
            self.say(chat_id, f"Спасибо за оценку! {'⭐' * rating}",
                     kb.back("menu", "← Меню"))
            if rating >= 4:
                self.post_review(order, rating)

    def post_review(self, order: dict, rating: int) -> None:
        """Хорошие оценки (4–5 ⭐) анонимно публикуются в канал отзывов."""
        channel = getattr(config, "REVIEWS_CHANNEL_ID", "")
        if not channel:
            return
        try:
            title = (self.db.get_product(order["product_id"]) or {}).get("title", "товар")
            self.say(channel, f"{'⭐' * rating}\n<b>Новый отзыв</b>\n\nПокупка: {title}\n"
                              f"Оценка: {rating}/5\n\n🛍 {config.SHOP_NAME}")
        except Exception:
            pass

    def pay_referral(self, order: dict) -> None:
        """Начисляет пригласившему 15% от суммы заказа."""
        # кэшбэк покупателю
        try:
            cash = int(order.get("price") or 0) * config.CASHBACK_PERCENT // 100
            if cash > 0:
                self.db.add_bonus(order["user_id"], cash)
        except Exception:
            pass
        buyer = self.db.get_user(order["user_id"])
        ref = buyer.get("ref_id")
        if not ref or ref == order["user_id"]:
            return
        reward = max(1, round(order["price"] * 0.15))
        balance = self.db.add_balance(ref, reward)
        product = self.db.get_product(order["product_id"])
        try:
            self.say(ref,
                     f"💸 Ваш друг купил «{product.get('title', 'товар')}».\n"
                     f"Вам начислено <b>{kb.money(reward)}</b> бонусами.\n"
                     f"Всего бонусов: <b>{kb.money(balance)}</b> — ими можно оплачивать заказы.")
        except Exception:
            pass

    def is_admin(self, user_id: int) -> bool:
        return user_id in self.admins

    def notify_admins(self, text: str, markup: dict | None = None) -> None:
        for admin in self.admins:
            try:
                self.say(admin, text, markup)
            except Exception:
                pass

    def _log_visit(self, user_id: int, username: str, text: str) -> None:
        if self.tg.transport is not None:
            return  # в самотестах не мусорим в реальный лог
        try:
            path = Path("data/visits.log")
            path.parent.mkdir(exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} id={user_id} "
                        f"@{username or '-'} :: {text[:60]}\n")
        except Exception:
            pass

    # ---------- вход ----------
    def handle_update(self, update: dict) -> None:
        try:
            if "callback_query" in update:
                self.on_callback(update["callback_query"])
            elif "pre_checkout_query" in update:
                self.tg.call("answerPreCheckoutQuery",
                             pre_checkout_query_id=update["pre_checkout_query"].get("id"),
                             ok=True)
            elif "message" in update:
                self.on_message(update["message"])
        except Exception:
            Path("data/error.log").write_text(traceback.format_exc(), encoding="utf-8")

    def on_message(self, msg: dict) -> None:
        chat_id = msg["chat"]["id"]
        frm = msg.get("from") or {}
        user_id = frm.get("id", chat_id)
        text = (msg.get("text") or "").strip()
        self._log_visit(user_id, frm.get("username", ""), text)

        args = text.split(maxsplit=1)
        payload = args[1].strip() if len(args) > 1 else ""

        if "photo" in msg and user_id in self.awaiting_photo:
            product_id = self.awaiting_photo.pop(user_id)
            file_id = msg["photo"][-1]["file_id"]
            self.db.set_photo(product_id, file_id)
            product = self.db.get_product(product_id)
            self.say(chat_id, f"✅ Фото сохранено для товара <b>{product.get('title', product_id)}</b>.")
            return

        if text in ("/backup", "/stats") and self.is_admin(user_id):
            self.admin_action(chat_id, user_id, text[1:])
            return

        if text.startswith("/broadcast") and self.is_admin(user_id):
            self.start_broadcast(chat_id, user_id, payload)
            return

        if text.startswith(("/icon", "/style")) and self.is_admin(user_id):
            self.icon_command(chat_id, msg, text)
            return

        if user_id in self.wizards and text and not text.startswith("/"):
            self.wizard_step(chat_id, user_id, text)
            return

        if text.startswith("/start"):
            ref_id = None
            source = ""
            if payload.startswith("ref_") and payload[4:].isdigit():
                ref_id = int(payload[4:])
            elif payload.startswith("src_"):
                source = payload[4:]
            user = self.db.ensure_user(user_id, ref_id=ref_id, source=source)
            caption = ui.WELCOME.format(shop=config.SHOP_NAME)
            try:
                today = self.db.today_sales()
                if today:
                    caption += f"\n\n🔥 Сегодня уже купили {today} раз(а)"
            except Exception:
                pass
            if ref_id and ref_id != user_id:
                caption += "\n\n🎁 Вы пришли по приглашению — другу начислим бонус с покупки."
            self.send_screen(chat_id, "main", "banner_main.jpg", caption,
                             ui.main_menu(self.is_admin(user_id)))
            return

        user = self.db.ensure_user(user_id)

        if user_id in self.awaiting_search and text and not text.startswith("/"):
            self.awaiting_search.discard(user_id)
            self.do_search(chat_id, text)
            return
        if user_id in self.awaiting_support and text and not text.startswith("/"):
            self.awaiting_support.discard(user_id)
            self.notify_admins(f"💬 <b>Поддержка</b> от {user_id}:\n{text}")
            self.say(chat_id, "✅ Сообщение отправлено. Ответим в ближайшее время.", kb.back())
            return
        if user_id in self.awaiting_promo and text and not text.startswith("/"):
            self.awaiting_promo.discard(user_id)
            self.apply_promo(chat_id, user_id, text)
        elif text.startswith("/promo"):
            code = payload.strip()
            if code:
                self.apply_promo(chat_id, user_id, code)
            else:
                self.awaiting_promo.add(user_id)
                self.say(chat_id, "Введите промокод одним сообщением.")
        elif text.startswith("/invite"):
            self.show_invite(chat_id, user_id)
        elif text.startswith("/free"):
            self.send_document(
                chat_id, "assets/free_pack.zip",
                "🎁 <b>Бесплатный мини-пак</b>\n\n"
                "Внутри: рамка для стрима, плашка с ником и звук алерта.\n"
                "Инструкция — в файле «КАК_ПОДКЛЮЧИТЬ.txt».\n\n"
                "Полные паки — в /catalog")
        elif text.startswith("/ad"):
            path = config.ROOT / "assets" / "obs_bot_ad.gif"
            if path.exists():
                self.tg.call("sendAnimation",
                             files={"animation": (path.name, path.read_bytes(), "image/gif")},
                             chat_id=chat_id,
                             caption="📺 Рекламный виджет для OBS (760×180, прозрачные углы).\n"
                                     "OBS → Источники → Медиа → этот файл → «Зациклить».\n"
                                     "HTML-версия: assets/widgets/bot_ad.html")
            else:
                self.say(chat_id, "GIF не найден.")
        elif text.startswith("/reel"):
            path = config.ROOT / "marketing" / "carousel" / "reel.mp4"
            if path.exists():
                self.tg.call("sendVideo",
                             files={"video": (path.name, path.read_bytes(), "video/mp4")},
                             chat_id=chat_id,
                             caption="🎬 Готовый ролик для TikTok (9 секунд, 1080×1920).\n"
                                     "Сохраните в галерею и загрузите в TikTok.")
            else:
                self.say(chat_id, "Ролик не найден.")
        elif text.startswith("/slides"):
            sent = 0
            for i in (1, 2, 3):
                path = config.ROOT / "marketing" / "carousel" / f"slide_{i}.jpg"
                if path.exists():
                    self.tg.call("sendPhoto",
                                 files={"photo": (path.name, path.read_bytes(), "image/jpeg")},
                                 chat_id=chat_id, caption=f"Слайд {i}/3 — сохраните в галерею")
                    sent += 1
            if not sent:
                self.say(chat_id, "Слайды не найдены.")
        elif text.startswith("/id"):
            self.say(chat_id, f"Ваш Telegram ID: <code>{user_id}</code>")
        elif text.startswith("/version"):
            products = self.db.products(active_only=False)
            with_photo = sum(1 for p in products if (p.get("photo") or "").strip())
            self.say(chat_id,
                     f"⚙️ Версия: <b>{config.VERSION}</b>\n"
                     f"Товаров: {len(products)}, с фото: {with_photo}\n"
                     f"Категорий: {len(self.db.categories())}")
        elif text.startswith("/catalog"):
            self.show_catalog(chat_id)
        elif text.startswith("/my"):
            self.show_purchases(chat_id, user_id)
        elif text.startswith("/help"):
            self.say(chat_id, self._help_text(), kb.back())
        elif text.startswith("/admin"):
            self.show_admin(chat_id, user_id)
        else:
            self.say(chat_id, "Выберите раздел 👇", ui.main_menu(self.is_admin(user_id)))

    def icon_command(self, chat_id: int, msg: dict, text: str) -> None:
        """/icon ключ <премиум-эмодзи> · /icon ключ - · /style ключ цвет · /icons"""
        if text.startswith("/icons"):
            self.say(chat_id, ui.icons_overview())
            return
        is_style = text.startswith("/style")
        head = "/style" if is_style else "/icon"
        entities = [e for e in (msg.get("entities") or []) if e.get("type") == "custom_emoji"]
        if not is_style and entities:
            first = entities[0]
            raw = text.encode("utf-16-le")
            key = raw[:first["offset"] * 2].decode("utf-16-le")[len(head):].strip()
            emoji_id = first["custom_emoji_id"]
            if not key:
                self.say(chat_id, f"ID этого эмодзи: <code>{emoji_id}</code>\n"
                                  f"Чтобы поставить на кнопку: <code>/icon ключ</code> + эмодзи.")
                return
            ui.set_icon(self.db, key, emoji_id)
            self.say(chat_id, f"✅ Иконка для <b>{key}</b> сохранена. Откройте меню (/start) и проверьте.")
            return
        parts = text.split(maxsplit=2)
        if len(parts) >= 3 and parts[2].strip() == "-":
            (ui.set_style if is_style else ui.set_icon)(self.db, parts[1], None)
            self.say(chat_id, f"✅ Для <b>{parts[1]}</b> настройка убрана.")
            return
        if is_style and len(parts) == 3 and parts[2].strip() in ("primary", "success", "danger"):
            ui.set_style(self.db, parts[1], parts[2].strip())
            self.say(chat_id, f"✅ Кнопка <b>{parts[1]}</b> теперь {parts[2].strip()}.")
            return
        self.say(chat_id, ui.icon_help())

    def start_broadcast(self, chat_id: int, user_id: int, text: str) -> None:
        """/broadcast текст — показывает превью и просит подтвердить."""
        if not text:
            self.say(chat_id, "📣 <b>Рассылка</b>\n\nНапишите: <code>/broadcast ваш текст</code>\n"
                              "Поддерживается HTML: &lt;b&gt;жирный&lt;/b&gt;, &lt;i&gt;курсив&lt;/i&gt;.")
            return
        count = len(self.db.all_user_ids())
        self.pending_broadcast[user_id] = text
        self.say(chat_id, f"📣 <b>Предпросмотр</b> (получателей: {count})\n\n{text}",
                 {"inline_keyboard": [[
                     {"text": "✅ Отправить всем", "callback_data": "bc:go"},
                     {"text": "❌ Отмена", "callback_data": "bc:no"}]]})

    def run_broadcast(self, admin_chat: int, text: str) -> None:
        sent = failed = 0
        for uid in self.db.all_user_ids():
            try:
                self.say(uid, text)
                sent += 1
            except Exception:
                failed += 1
            time.sleep(0.06)      # лимит Telegram — около 30 сообщений в секунду
        self.say(admin_chat, f"📣 Рассылка завершена: доставлено {sent}, не доставлено {failed} "
                             f"(обычно это те, кто заблокировал бота).")

    def apply_promo(self, chat_id: int, user_id: int, code: str) -> None:
        ok, result = self.db.activate_promo(user_id, code)
        if ok:
            self.say(chat_id,
                     f"🎉 Промокод активирован: скидка <b>{result}%</b>\n"
                     f"Применится к следующей покупке.", ui.main_menu(self.is_admin(user_id)))
        else:
            self.say(chat_id, f"⚠️ {result}", ui.main_menu(self.is_admin(user_id)))

    def show_invite(self, chat_id: int, user_id: int) -> None:
        link = f"https://t.me/{self.username}?start=ref_{user_id}" if self.username \
            else f"/start ref_{user_id}"
        user = self.db.get_user(user_id)
        self.say(chat_id,
                 f"👥 <b>Приглашайте друзей</b>\n\n"
                 f"За каждую покупку друга вы получаете <b>15%</b> от суммы "
                 f"на бонусный счёт. Бонусами можно оплачивать свои заказы.\n\n"
                 f"Ваша ссылка:\n<code>{link}</code>\n\n"
                 f"Бонусов на счету: <b>{kb.money(user.get('balance', 0))}</b>",
                 ui.main_menu(self.is_admin(user_id)))

    def _help_text(self) -> str:
        admin = next(iter(self.admins), "")
        return kb.HELP.format(admin=f"@{admin}" if admin else "напишите в этот чат")

    # ---------- кнопки ----------
    def on_callback(self, cq: dict) -> None:
        data = cq.get("data", "")
        msg = cq.get("message") or {}
        chat_id = (msg.get("chat") or {}).get("id")
        frm = cq.get("from") or {}
        user_id = frm.get("id", chat_id)
        self.tg.call("answerCallbackQuery", callback_query_id=cq.get("id"))
        if chat_id is None:
            return
        # убираем сообщение с кнопками, чтобы не копился мусор в чате
        try:
            self.tg.call("deleteMessage", chat_id=chat_id,
                         message_id=msg.get("message_id"))
        except Exception:
            pass

        if data == "menu":
            self.send_screen(chat_id, "main", "banner_main.jpg", "Главное меню 👇",
                             ui.main_menu(self.is_admin(user_id)))
        elif data in ("bc:go", "bc:no"):
            text = self.pending_broadcast.pop(user_id, "")
            if not self.is_admin(user_id) or not text:
                self.say(chat_id, "Рассылка не найдена. Начните заново: /broadcast текст")
            elif data == "bc:no":
                self.say(chat_id, "Рассылка отменена.")
            else:
                self.say(chat_id, "📣 Отправляю… сообщу, когда закончу.")
                threading.Thread(target=self.run_broadcast, args=(chat_id, text),
                                 daemon=True).start()
        elif data == "profile":
            self.show_profile(chat_id, user_id)
        elif data == "reviews":
            self.say(chat_id, "⭐ <b>Отзывы</b>\n\nСкоро здесь появится канал с отзывами покупателей.",
                     ui.back_to_menu())
        elif data == "catalog":
            self.show_categories(chat_id)
        elif data.startswith("cat:"):
            self.show_catalog(chat_id, data[4:])
        elif data == "cat_all":
            self.show_catalog(chat_id, None)
        elif data == "gal":
            self.show_gallery(chat_id, None)
        elif data == "help":
            self.say(chat_id, self._help_text(), kb.back())
        elif data == "search":
            self.awaiting_search.add(user_id)
            self.say(chat_id, "🔍 Напишите название товара:\nнапример — вбаксы, отряд, telegram, pubg, discord")
        elif data == "support":
            self.awaiting_support.add(user_id)
            self.say(chat_id, "💬 Напишите ваш вопрос одним сообщением — передадим администратору.")
        elif data == "docs":
            self.say(chat_id, "📄 <b>Документы магазина</b>\n\nВыберите документ:", kb.docs_menu())
        elif data.startswith("doc:"):
            from core import docs as docs_mod
            if data[4:] == "offer":
                self.say(chat_id, docs_mod.OFFER, kb.docs_menu())
            else:
                self.say(chat_id, docs_mod.PRIVACY, kb.docs_menu())
        elif data.startswith("rate:"):
            parts = data.split(":")
            self.save_rating(chat_id, user_id, int(parts[1]), int(parts[2]))
        elif data == "my":
            self.show_purchases(chat_id, user_id)
        elif data == "promo":
            self.awaiting_promo.add(user_id)
            self.say(chat_id, "🎁 Введите промокод одним сообщением.")
        elif data == "invite":
            self.show_invite(chat_id, user_id)
        elif data == "free":
            self.send_document(
                chat_id, "assets/free_pack.zip",
                "🎁 <b>Бесплатный мини-пак</b>\n\n"
                "Внутри: рамка для стрима, плашка с ником и звук алерта.\n"
                "Инструкция — в файле «КАК_ПОДКЛЮЧИТЬ.txt».\n\n"
                "Полные паки — в /catalog")
        elif data.startswith("p:"):
            self.show_product(chat_id, int(data.split(":")[1]))
        elif data.startswith("buy:"):
            self.start_purchase(chat_id, user_id, int(data.split(":")[1]))
        elif data.startswith("paid:"):
            self.mark_paid(chat_id, user_id, int(data.split(":")[1]))
        elif data.startswith("cancel:"):
            self.cancel_order(chat_id, user_id, int(data.split(":")[1]))
        elif data.startswith("crypto:"):
            self.start_crypto(chat_id, int(data.split(":")[1]))
        elif data.startswith("cryptocheck:"):
            self.check_crypto(chat_id, int(data.split(":")[1]))
        elif data.startswith("card:"):
            self.show_card_payment(chat_id, int(data.split(":")[1]))
        elif data == "adm":
            self.show_admin(chat_id, user_id)
        elif data.startswith("adm:"):
            self.admin_action(chat_id, user_id, data[4:])
        elif data.startswith("admok:"):
            self.confirm_payment(chat_id, user_id, int(data.split(":")[1]))
        elif data.startswith("admno:"):
            self.reject_payment(chat_id, user_id, int(data.split(":")[1]))

    # ---------- витрина ----------
    def show_categories(self, chat_id: int) -> None:
        categories = self.db.categories()
        if not categories:
            self.say(chat_id, "🛍 Каталог пока пуст — заходите позже.", kb.back())
            return
        self.send_screen(chat_id, "shop", "banner_shop.jpg", "Выберите категорию",
                         ui.categories(categories))

    def show_catalog(self, chat_id: int, category: str | None = None) -> None:
        products = self.db.products(category=category)
        if not products:
            self.say(chat_id, "В этом разделе пока пусто.", kb.back("catalog", "← Разделы"))
            return
        title = f"🛍 <b>{category}</b>" if category else "🛍 <b>Все товары</b>"
        self.say(chat_id, title + "\n\nВыберите товар 👇", kb.catalog(products))

    def show_product(self, chat_id: int, product_id: int) -> None:
        p = self.db.get_product(product_id)
        if not p or not p.get("active"):
            self.say(chat_id, "Товар не найден.", kb.back("catalog", "← Каталог"))
            return
        left = self.db.stock_left(product_id)
        lines = [f"<b>{p['title']}</b>", ""]
        if p["description"]:
            lines += [p["description"], ""]
        lines += ["━━━━━━━━━━━━━━",
                  f"💰 <b>{kb.money(p['price'])}</b>"]
        try:
            rating, count = self.db.product_rating(product_id)
            if count:
                lines.append(f"⭐ {rating} · {count} отзыв(ов)")
        except Exception:
            pass
        if self.db.is_file_product(product_id):
            lines.append("📎 Цифровой товар · файл, выдача сразу")
        elif p.get("fox_id") or p.get("funpay_id"):
            lines.append("✅ В наличии · мгновенная выдача")
        else:
            lines.append(f"📦 В наличии: <b>{left}</b> шт.")
        self.send_product_card(chat_id, p, "\n".join(lines), kb.product_card({**p, "left": left}))

    # ---------- покупка ----------
    def start_purchase(self, chat_id: int, user_id: int, product_id: int) -> None:
        p = self.db.get_product(product_id)
        if not p or not p.get("active"):
            self.say(chat_id, "Товар недоступен.", kb.back("catalog", "← Каталог"))
            return
        # дропшиппинг: наличие не зависит от локального склада
        if not (p.get("fox_id") or p.get("funpay_id")) and self.db.stock_left(product_id) <= 0:
            self.say(chat_id, "😔 Этот товар закончился. Загляните позже.",
                     kb.back("catalog", "← Каталог"))
            return
        user = self.db.ensure_user(user_id)
        base = int(p["price"])
        percent = int(user.get("discount") or 0) if user.get("discount_uses") else 0
        discount = round(base * percent / 100) if percent else 0
        after_discount = base - discount
        bonus = min(int(user.get("balance") or 0), after_discount)
        total = after_discount - bonus

        order_id = self.db.create_order(user_id, product_id, total, base, discount, bonus)
        if percent:
            self.db.clear_discount(user_id)
        if bonus:
            self.db.spend_balance(user_id, bonus)

        breakdown = ""
        if discount or bonus:
            parts = [f"Цена: {kb.money(base)}"]
            if discount:
                parts.append(f"Промокод −{percent}%: −{kb.money(discount)}")
            if bonus:
                parts.append(f"Бонусы: −{kb.money(bonus)}")
            parts.append(f"<b>К оплате: {kb.money(total)}</b>")
            breakdown = "\n".join(parts) + "\n\n"

        # выбор способа оплаты
        sum_line = breakdown if breakdown else f"Сумма: <b>{kb.money(total)}</b>\n"
        rows = []
        from core import cryptobot
        if cryptobot.ready():
            rows.append([{"text": "🪙 Оплатить криптой (USDT)", "callback_data": f"crypto:{order_id}"}])
        rows.append([{"text": "💳 Перевести на карту / СБП", "callback_data": f"card:{order_id}"}])
        rows.append([{"text": "← Отменить", "callback_data": f"cancel:{order_id}"}])
        self.say(chat_id,
                 f"🧾 <b>Заказ #{order_id}</b>\n\nТовар: {p['title']}\n{sum_line}"
                 f"Выберите способ оплаты 👇",
                 {"inline_keyboard": rows})

    def show_card_payment(self, chat_id: int, order_id: int) -> None:
        """Реквизиты для перевода на карту/СБП (ручная оплата)."""
        order = self.db.order(order_id)
        if not order:
            self.say(chat_id, "Заказ не найден.")
            return
        product = self.db.get_product(order["product_id"]) or {}
        title = product.get("title", "товар")
        lines = [f"🧾 <b>Заказ #{order_id}</b>", "",
                 f"Товар: {title}",
                 f"Сумма: <b>{kb.money(order['price'])}</b>", ""]
        if config.PAY_SBP:
            lines.append(f"📱 СБП: <code>{config.PAY_SBP}</code>")
        if config.PAY_CARD:
            lines.append(f"💳 Карта: <code>{config.PAY_CARD}</code>")
        if config.PAY_NAME:
            lines.append(f"👤 Получатель: {config.PAY_NAME}")
        if not (config.PAY_SBP or config.PAY_CARD):
            lines.append("⚠️ Реквизиты не настроены — напишите администратору.")
        lines += ["", config.PAY_NOTE,
                  "", "После перевода нажмите кнопку ниже 👇"]
        self.say(chat_id, "\n".join(lines), kb.pay_manual(order_id))

    def start_crypto(self, chat_id: int, order_id: int) -> None:
        """Создаёт счёт CryptoBot и показывает кнопку оплаты."""
        from core import cryptobot
        order = self.db.order(order_id)
        if not order:
            self.say(chat_id, "Заказ не найден.")
            return
        if order["status"] != STATUS_PENDING:
            self.say(chat_id, "Заказ уже обработан.")
            return
        amount = max(0.01, round(order["price"] / config.USDT_RUB_RATE, 2))
        try:
            inv = cryptobot.create_invoice(
                f"{amount:.2f}", config.CRYPTOBOT_ASSET,
                f"Заказ #{order_id} · {config.SHOP_NAME}",
                payload=str(order_id))
        except Exception as exc:
            self.say(chat_id, f"⚠️ Не удалось создать счёт: {exc}")
            return
        self.db.set_status(order_id, STATUS_PENDING,
                           charge_id=f"cryptobot:{inv['invoice_id']}")
        url = inv.get("pay_url") or inv.get("mini_app_invoice_url") or ""
        self.say(chat_id,
                 f"🪙 <b>Заказ #{order_id}</b>\n\n"
                 f"К оплате: <b>{amount:.2f} {config.CRYPTOBOT_ASSET}</b>\n"
                 f"(≈ {kb.money(order['price'])})\n\n"
                 f"Нажмите «Оплатить» — после оплаты товар придёт автоматически.",
                 kb.crypto_pay(url, order_id))

    def check_crypto(self, chat_id: int, order_id: int) -> None:
        """Проверяет оплату CryptoBot по кнопке."""
        from core import cryptobot
        order = self.db.order(order_id)
        if not order:
            self.say(chat_id, "Заказ не найден.")
            return
        if order["status"] == STATUS_PAID:
            self.say(chat_id, "Заказ уже оплачен и выдан.")
            return
        charge = order.get("charge_id") or ""
        if not charge.startswith("cryptobot:"):
            return
        invoice_id = int(charge.split(":", 1)[1])
        try:
            status = cryptobot.invoice_status(invoice_id)
        except Exception:
            self.say(chat_id, "⚠️ Не удалось проверить оплату. Нажмите ещё раз.", kb.crypto_check(order_id))
            return
        if status == "paid":
            self.auto_fulfill(order_id)
        else:
            self.say(chat_id, "⏳ Оплата ещё не поступила. Нажмите «Проверить оплату».",
                     kb.crypto_check(order_id))

    def crypto_poll_loop(self) -> None:
        """Фоновый опрос неоплаченных счетов CryptoBot."""
        from core import cryptobot
        while True:
            try:
                for order in self.db.crypto_pending_orders():
                    charge = order.get("charge_id") or ""
                    if not charge.startswith("cryptobot:"):
                        continue
                    invoice_id = int(charge.split(":", 1)[1])
                    if cryptobot.invoice_status(invoice_id) == "paid":
                        self.auto_fulfill(order["id"])
            except Exception:
                pass
            time.sleep(20)

    def mark_paid(self, chat_id: int, user_id: int, order_id: int) -> None:
        order = self.db.order(order_id)
        if not order or order["user_id"] != user_id:
            self.say(chat_id, "Заказ не найден.")
            return
        if order["status"] == STATUS_PAID:
            self.say(chat_id, "Этот заказ уже оплачен и выдан.")
            return
        if order["status"] == STATUS_AWAITING:
            self.say(chat_id, "Уже проверяю оплату — скоро пришлю товар.")
            return
        if order["status"] == STATUS_CANCELED:
            self.say(chat_id, "Заказ отменён. Создайте новый.", kb.back("catalog", "← Каталог"))
            return
        self.db.set_status(order_id, STATUS_AWAITING)
        self.say(chat_id, "✅ Принял. Проверяю оплату — товар придёт в этот чат.")
        product = self.db.get_product(order["product_id"])
        self.notify_admins(
            f"💸 <b>Оплата заявлена</b>\n\n"
            f"Заказ: #{order_id}\n"
            f"Товар: {product.get('title', '—')}\n"
            f"Сумма: <b>{kb.money(order['price'])}</b>\n"
            f"Покупатель: {user_id}",
            kb.admin_confirm(order_id))

    def confirm_payment(self, chat_id: int, admin_id: int, order_id: int) -> None:
        if not self.is_admin(admin_id):
            return
        order = self.db.order(order_id)
        if not order:
            self.say(chat_id, "Заказ не найден.")
            return
        product = self.db.get_product(order["product_id"]) or {}
        # ByPrice: админ подтвердил — покупаем код в фоне
        if product.get("byprice_key"):
            self.say(chat_id, f"⏳ Заказ #{order_id}: покупаю код на ByPrice...")
            threading.Thread(target=self._byprice_fulfill,
                             args=(order_id, order, product), daemon=True).start()
            return
        # FunPay: админ подтвердил оплату — покупаем лот в фоне
        if product.get("funpay_id"):
            self.say(chat_id, f"⏳ Заказ #{order_id}: закупаю на FunPay...")
            threading.Thread(target=self._funpay_fulfill,
                             args=(order_id, order, product), daemon=True).start()
            return
        # дропшиппинг FoxReload: закупаем код у поставщика
        if product.get("fox_id"):
            from core import foxreload
            status, codes = foxreload.buy(product["fox_id"], 1)
            if status == "completed" and codes:
                item = "\n".join(codes)
                self.db.set_status(order_id, STATUS_PAID)
                self.say(chat_id, f"✅ Заказ #{order_id} выдан (FoxReload).")
                try:
                    self.deliver_to_user(order["user_id"], order_id,
                                         product.get("title", ""), item)
                    self.pay_referral(order)
                except Exception:
                    pass
            else:
                self.say(chat_id, f"⚠️ FoxReload: {status}. Заказ #{order_id} — проверьте вручную.")
                try:
                    self.say(order["user_id"], "⚠️ Товар задерживается. Администратор свяжется с вами.")
                except Exception:
                    pass
            return
        result = self.db.deliver(order_id, charge_id=f"manual:{admin_id}:{int(time.time())}")
        if result is None:
            self.say(chat_id, "Этот заказ уже обработан.")
            return
        item, title, status = result
        if status == STATUS_NO_STOCK:
            self.say(chat_id, f"⚠️ По заказу #{order_id} нет товара на складе — пополните и повторите.")
            try:
                self.say(order["user_id"], "⚠️ Оплата получена, но товар закончился. "
                                           "Администратор свяжется с вами.")
            except Exception:
                pass
            return
        self.say(chat_id, f"✅ Заказ #{order_id} выдан.")
        try:
            self.deliver_to_user(order["user_id"], order_id, title, item)
            self.pay_referral(order)
        except Exception:
            pass

    def auto_fulfill(self, order_id: int) -> None:
        """Оплата подтверждена (FreeKassa/CryptoBot) — закупаем и выдаём товар."""
        order = self.db.order(order_id)
        if not order or order["status"] == STATUS_PAID:
            return
        product = self.db.get_product(order["product_id"]) or {}
        # ByPrice: покупаем код активации
        if product.get("byprice_key"):
            threading.Thread(target=self._byprice_fulfill,
                             args=(order_id, order, product), daemon=True).start()
            return
        # 0) FunPay: закупаем лот в фоне (продавец может отвечать долго)
        if product.get("funpay_id"):
            threading.Thread(target=self._funpay_fulfill,
                             args=(order_id, order, product), daemon=True).start()
            return
        # 1) дропшиппинг FoxReload: покупаем код на деньги клиента
        if product.get("fox_id"):
            from core import foxreload
            status, codes = foxreload.buy(product["fox_id"], 1)
            if status == "completed" and codes:
                self.db.set_status(order_id, STATUS_PAID)
                try:
                    self.deliver_to_user(order["user_id"], order_id,
                                         product.get("title", ""), "\n".join(codes))
                    self.pay_referral(order)
                except Exception:
                    pass
                self.notify_admins(f"💰 Автопродажа #{order_id}: {product.get('title')} "
                                   f"(FoxReload)")
                return
            self.db.set_status(order_id, STATUS_AWAITING)
            self.notify_admins(f"⚠️ Заказ #{order_id} оплачен, FoxReload: {status}")
            return
        # 2) обычный склад
        result = self.db.deliver(order_id, charge_id=f"freekassa:{order_id}")
        if result is None:
            return
        item, title, status = result
        if status == STATUS_NO_STOCK:
            self.notify_admins(f"⚠️ Заказ #{order_id} оплачен, но нет на складе")
            return
        try:
            self.deliver_to_user(order["user_id"], order_id, title, item)
            self.pay_referral(order)
        except Exception:
            pass

    def _byprice_fulfill(self, order_id: int, order: dict, product: dict) -> None:
        """Покупка кода в ByPrice и выдача клиенту."""
        from core import byprice
        try:
            status, code, url = byprice.buy(product["byprice_key"], 1)
            if status == "fulfilled" and code:
                text = code
                if url:
                    text += f"\n\n🔗 Ссылка активации:\n{url}"
                self.db.set_status(order_id, STATUS_PAID)
                try:
                    self.deliver_to_user(order["user_id"], order_id,
                                         product.get("title", ""), text)
                    self.pay_referral(order)
                except Exception:
                    pass
                self.notify_admins(f"💰 ByPrice-продажа #{order_id}: {product.get('title')}")
            else:
                self.db.set_status(order_id, STATUS_AWAITING)
                self.notify_admins(f"⚠️ ByPrice не выдал заказ #{order_id}: {status}")
        except Exception as exc:
            self.db.set_status(order_id, STATUS_AWAITING)
            self.notify_admins(f"⚠️ ByPrice ошибка #{order_id}: {str(exc)[:120]}")

    def _funpay_fulfill(self, order_id: int, order: dict, product: dict) -> None:
        """Покупка лота на FunPay и выдача кода из чата с продавцом."""
        from core import funpay
        try:
            fp = funpay.FunPay(config.FUNPAY_GOLDEN_KEY)
            ok, info = fp.buy(product["funpay_id"], config.FUNPAY_METHOD, 1)
            if not ok:
                self.db.set_status(order_id, STATUS_AWAITING)
                self.notify_admins(f"⚠️ FunPay не купил заказ #{order_id}: {str(info)[:120]}")
                return
            node = fp.last_chat_node()
            codes = fp.wait_code(node, timeout=900) if node else []
            if codes:
                self.db.set_status(order_id, STATUS_PAID)
                try:
                    self.deliver_to_user(order["user_id"], order_id,
                                         product.get("title", ""), "\n".join(codes))
                    self.pay_referral(order)
                except Exception:
                    pass
                self.notify_admins(f"💰 FunPay-продажа #{order_id}: {product.get('title')}")
            else:
                self.db.set_status(order_id, STATUS_AWAITING)
                self.notify_admins(f"⚠️ Заказ #{order_id} оплачен, FunPay ждёт выдачи — "
                                   f"проверь чат вручную")
        except Exception as exc:
            self.db.set_status(order_id, STATUS_AWAITING)
            self.notify_admins(f"⚠️ FunPay ошибка #{order_id}: {str(exc)[:120]}")

    def reject_payment(self, chat_id: int, admin_id: int, order_id: int) -> None:
        if not self.is_admin(admin_id):
            return
        order = self.db.order(order_id)
        if not order:
            return
        self.db.set_status(order_id, STATUS_CANCELED)
        self.say(chat_id, f"Заказ #{order_id} отклонён.")
        try:
            self.say(order["user_id"],
                     f"❌ Заказ #{order_id} не подтверждён.\n"
                     f"Если вы оплатили — напишите администратору.")
        except Exception:
            pass

    def cancel_order(self, chat_id: int, user_id: int, order_id: int) -> None:
        order = self.db.order(order_id)
        if order and order["user_id"] == user_id and order["status"] == STATUS_PENDING:
            self.db.set_status(order_id, STATUS_CANCELED)
        self.say(chat_id, "Заказ отменён.", kb.back("catalog", "← Каталог"))

    def _watch_payment(self, order_id: int, user_id: int) -> None:
        """Ждёт подтверждения оплаты в ЮKassa и выдаёт товар."""
        deadline = time.time() + config.ORDER_TTL_MINUTES * 60
        while time.time() < deadline:
            st = payments.payment_status(f"order-{order_id}")
            if st == "succeeded":
                result = self.db.deliver(order_id, charge_id=f"yookassa:{order_id}")
                if result:
                    item, title, status = result
                    if status == STATUS_PAID:
                        try:
                            self.deliver_to_user(user_id, order_id, title, item)
                            self.pay_referral(self.db.order(order_id))
                        except Exception:
                            pass
                        self.notify_admins(f"💰 Оплата получена: заказ #{order_id}")
                return
            if st == "canceled":
                self.db.set_status(order_id, STATUS_CANCELED)
                return
            time.sleep(5)

    def show_profile(self, chat_id: int, user_id: int) -> None:
        user = self.db.get_user(user_id) or {}
        try:
            bought = sum(1 for r in self.db.purchases(user_id) if r["status"] == STATUS_PAID)
        except Exception:
            bought = 0
        lines = ["🪪 <b>Профиль</b>", "",
                 f"🆔 ID: <code>{user_id}</code>",
                 f"🛒 Покупок: <b>{bought}</b>",
                 f"💰 Бонусы: <b>{kb.money(user.get('balance', 0))}</b>"]
        if user.get("discount"):
            lines.append(f"🎟 Скидка по промокоду: <b>{user['discount']}%</b>")
        self.say(chat_id, "\n".join(lines), ui.profile_menu())

    # ---------- история ----------
    def show_purchases(self, chat_id: int, user_id: int) -> None:
        rows = self.db.purchases(user_id)
        if not rows:
            self.say(chat_id, "Покупок пока нет.", kb.back("catalog", "← Каталог"))
            return
        lines = ["📦 <b>Мои покупки</b>", ""]
        for r in rows:
            when = time.strftime("%d.%m %H:%M", time.localtime(r["created_at"]))
            payload = r.get("payload") or ""
            if r["status"] == STATUS_PAID and payload.startswith("file:"):
                lines.append(f"• <b>{r['title']}</b> — 📎 файл отправлен в чат\n  <i>{when}</i>")
            elif r["status"] == STATUS_PAID and payload:
                lines.append(f"• <b>{r['title']}</b> — <code>{payload}</code>\n  <i>{when}</i>")
            else:
                lines.append(f"• {r['title']} — ожидает выдачи ({when})")
        self.say(chat_id, "\n".join(lines), kb.back())

    # ---------- админка ----------
    def show_admin(self, chat_id: int, user_id: int) -> None:
        if not self.is_admin(user_id):
            self.say(chat_id, "Раздел только для администратора.")
            return
        self.say(chat_id, "⚙️ <b>Админ-панель</b>", kb.admin_panel())

    def admin_action(self, chat_id: int, user_id: int, action: str) -> None:
        if not self.is_admin(user_id):
            return
        if action == "add":
            self.wizards[user_id] = {"step": "title", "draft": {}}
            self.say(chat_id, "1/4. Название товара:")
        elif action == "topup":
            products = self.db.products(active_only=False)
            if not products:
                self.say(chat_id, "Сначала добавьте товар.", kb.admin_panel())
                return
            self.say(chat_id, "Выберите товар:", kb.products_picker(products, "adm:stock"))
        elif action == "photos":
            products = self.db.products(active_only=False)
            if not products:
                self.say(chat_id, "Сначала добавьте товар.", kb.admin_panel())
                return
            self.say(chat_id, "Выберите товар, чтобы задать ему фото:",
                     kb.products_picker(products, "adm:setphoto"))
        elif action.startswith("setphoto:"):
            product_id = int(action.split(":")[1])
            product = self.db.get_product(product_id)
            self.awaiting_photo[user_id] = product_id
            self.say(chat_id,
                     f"Пришлите фото для товара <b>{product.get('title', product_id)}</b> — "
                     f"обычным фото (не файлом). Оно будет в карточке и в галерее.")
        elif action == "orders":
            self.show_orders(chat_id)
        elif action == "stats":
            s = self.db.stats()
            r = self.db.stats_report()
            lines = ["📊 <b>Статистика</b>", "",
                     "<b>Выручка и продажи</b>"]
            for key, label in (("day", "24 часа"), ("week", "7 дней"), ("month", "30 дней")):
                p = r[key]
                lines.append(f"• {label}: <b>{kb.money(p['revenue'])}</b> · {p['orders']} прод. "
                             f"· +{p['new_users']} польз.")
            lines.append(f"• Всего: <b>{kb.money(s['revenue'])}</b> · {s['orders']} прод. "
                         f"· {s['buyers']} покупателей")
            if r["top"]:
                lines += ["", "<b>Топ товаров за 30 дней</b>"]
                lines += [f"{i}. {t['title']} — {t['c']} шт. ({kb.money(t['s'])})"
                          for i, t in enumerate(r["top"], 1)]
            avg, cnt = r["rating"]
            lines += ["", f"👥 Пользователей: {r['users_total']}",
                      f"⭐ Средняя оценка: {avg:.1f} ({cnt} отз.)" if cnt else "⭐ Оценок пока нет",
                      f"📦 Товаров: {s['products']} · на складе: {s['stock']} шт.",
                      f"⏳ Ждут подтверждения: {s['awaiting']}"]
            self.say(chat_id, "\n".join(lines), kb.admin_panel())
        elif action == "backup":
            self.send_backup([chat_id])
        elif action.startswith("stock:"):
            product_id = int(action.split(":")[1])
            p = self.db.get_product(product_id)
            self.wizards[user_id] = {"step": "stock", "draft": {"product_id": product_id}}
            self.say(chat_id,
                     f"Пришлите позиции для «{p.get('title', product_id)}» — по одной в строке.\n"
                     f"Сейчас на складе: {self.db.stock_left(product_id)} шт.")

    def show_orders(self, chat_id: int) -> None:
        rows = self.db.recent_orders(15)
        if not rows:
            self.say(chat_id, "Заказов пока нет.", kb.admin_panel())
            return
        labels = {STATUS_PENDING: "ждёт оплаты", STATUS_AWAITING: "ждут проверки",
                  STATUS_PAID: "выдан", STATUS_NO_STOCK: "нет на складе",
                  STATUS_CANCELED: "отменён"}
        lines = ["🧾 <b>Последние заказы</b>", ""]
        for r in rows:
            when = time.strftime("%d.%m %H:%M", time.localtime(r["created_at"]))
            lines.append(f"#{r['id']} · {r['title']} · {kb.money(r['price'])} · "
                         f"{labels.get(r['status'], r['status'])} · {when}")
        self.say(chat_id, "\n".join(lines), kb.admin_panel())

    def wizard_step(self, chat_id: int, user_id: int, text: str) -> None:
        wiz = self.wizards.get(user_id)
        if not wiz:
            return
        step, draft = wiz["step"], wiz["draft"]

        if step == "title":
            draft["title"] = text[:60]
            wiz["step"] = "price"
            self.say(chat_id, "2/4. Цена в рублях (целое число):")
        elif step == "price":
            if not text.isdigit() or int(text) <= 0:
                self.say(chat_id, "Нужно число больше нуля. Повторите цену:")
                return
            draft["price"] = int(text)
            wiz["step"] = "desc"
            self.say(chat_id, "3/4. Описание (или «-», чтобы пропустить):")
        elif step == "desc":
            draft["description"] = "" if text.strip() == "-" else text[:500]
            wiz["step"] = "stock"
            self.say(chat_id, "4/4. Позиции склада — по одной в строке, или «-».")
        elif step == "stock":
            product_id = draft.get("product_id")
            if product_id is None:
                product_id = self.db.add_product(draft["title"], draft["description"],
                                                 draft["price"])
            items = [line.strip() for line in text.splitlines() if line.strip()]
            if items and items != ["-"]:
                self.db.add_stock(product_id, items[:config.MAX_ITEMS_PER_ADD])
            self.wizards.pop(user_id, None)
            p = self.db.get_product(product_id)
            self.say(chat_id,
                     f"✅ Товар добавлен: <b>{p['title']}</b>\n"
                     f"Цена: {kb.money(p['price'])}\n"
                     f"На складе: {self.db.stock_left(product_id)} шт.",
                     kb.admin_panel())

    # ---------- цикл ----------
    def make_backup(self) -> Path:
        """Делает сжатую копию базы в data/backups/, хранит последние 7."""
        folder = Path(self.db.path).parent / "backups"
        folder.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M", time.localtime())
        raw = folder / f"shop-{stamp}.db"
        self.db.backup_to(raw)
        packed = folder / f"shop-{stamp}.db.gz"
        with open(raw, "rb") as src, gzip.open(packed, "wb", compresslevel=6) as dst:
            dst.write(src.read())
        raw.unlink(missing_ok=True)
        for old in sorted(folder.glob("shop-*.db.gz"))[:-7]:
            old.unlink(missing_ok=True)
        return packed

    def send_backup(self, chat_ids) -> None:
        try:
            path = self.make_backup()
            data = path.read_bytes()
        except Exception as exc:
            for chat in chat_ids:
                self.say(chat, f"❌ Не удалось сделать бэкап: {exc}")
            return
        size = f"{len(data) / 1024:.0f} КБ"
        for chat in chat_ids:
            try:
                self.tg.call("sendDocument", chat_id=chat, files={
                    "document": (path.name, data, "application/gzip")},
                    caption=f"💾 Бэкап базы · {size}\nХранить в надёжном месте: внутри ключи и данные "
                            f"покупателей. Для восстановления распакуйте и положите как data/shop.db.")
            except Exception:
                pass
        self.db.set_setting("last_backup", str(int(time.time())))

    def backup_loop(self) -> None:
        hours = getattr(config, "BACKUP_HOURS", 24)
        if hours <= 0 or not self.admins:
            return
        while True:
            try:
                last = int(self.db.get_setting("last_backup") or 0)
                if time.time() - last >= hours * 3600:
                    self.send_backup(sorted(self.admins))
            except Exception:
                pass
            time.sleep(1800)

    def poll_forever(self) -> None:
        threading.Thread(target=self.backup_loop, daemon=True).start()
        try:
            self.username = (self.tg.call("getMe").get("result") or {}).get("username", "")
        except Exception:
            pass
        try:
            self.tg.call("setMyCommands", commands=[
                {"command": "start", "description": "Магазин"},
                {"command": "catalog", "description": "Каталог"},
                {"command": "promo", "description": "Промокод"},
                {"command": "invite", "description": "Пригласить друга"},
                {"command": "my", "description": "Мои покупки"},
                {"command": "help", "description": "Помощь"},
            ])
        except Exception:
            pass
        while True:
            try:
                data = self.tg.call("getUpdates", offset=self.offset, timeout=30,
                                    allowed_updates=["message", "callback_query",
                                                     "pre_checkout_query"])
                for update in data.get("result", []):
                    self.offset = update["update_id"] + 1
                    self.handle_update(update)
            except KeyboardInterrupt:
                return
            except Exception:
                time.sleep(3)


# ---------------------------------------------------------------- самопроверка
class FakeTransport:
    def __init__(self):
        self.calls: list[tuple[str, dict, dict | None]] = []
        self._id = 0

    def __call__(self, method: str, params: dict, files: dict | None) -> dict:
        self.calls.append((method, params, files))
        self._id += 1
        if method == "sendPhoto":
            return {"ok": True, "result": {"message_id": self._id,
                                           "photo": [{"file_id": f"FILE{self._id}"}]}}
        return {"ok": True, "result": {"message_id": self._id}}

    def last_text(self) -> str:
        for method, params, _ in reversed(self.calls):
            if method in ("sendMessage", "sendPhoto"):
                return params.get("text") or params.get("caption") or ""
        return ""

    def has_text(self, needle: str) -> bool:
        return any(needle in ((c[1].get("text") or "") + (c[1].get("caption") or ""))
                   for c in self.calls if c[0] in ("sendMessage", "sendPhoto"))

    def last_markup(self) -> dict:
        for method, params, _ in reversed(self.calls):
            if method in ("sendMessage", "sendPhoto"):
                return params.get("reply_markup") or {}
        return {}

    def markup_with(self, needle: str) -> dict:
        for method, params, _ in reversed(self.calls):
            markup = params.get("reply_markup") or {}
            text = json.dumps(markup, ensure_ascii=False)
            if needle in text:
                return markup
        return {}

    def count(self, method: str) -> int:
        return len([c for c in self.calls if c[0] == method])


def selftest() -> int:
    import tempfile

    # самопроверка всегда идёт в ручном режиме (независимо от .env)
    config.PAYMENT_MODE = "manual"

    ok = True

    def check(name: str, condition: bool) -> None:
        nonlocal ok
        print(("  ✓ " if condition else "  ✗ ") + name)
        ok = ok and condition

    db = Storage(Path(tempfile.mkdtemp()) / "shop.db")
    tg = Telegram("test", transport=FakeTransport())
    bot = ShopBot(tg, db, admins={1})
    t = tg.transport

    def msg(user: int, text: str) -> None:
        bot.handle_update({"message": {"chat": {"id": user}, "from": {"id": user},
                                       "text": text}})

    def cb(user: int, data: str) -> None:
        bot.handle_update({"callback_query": {"id": "x", "data": data,
                                              "message": {"chat": {"id": user}},
                                              "from": {"id": user}}})

    print("1. Приветствие с баннером")
    msg(42, "/start")
    check("баннер отправлен", t.count("sendPhoto") >= 1)
    check("текст с названием магазина", config.SHOP_NAME in t.last_text() or
          "магазин" in t.last_text().lower())

    print("2. Админ добавляет товар (цена в рублях)")
    msg(1, "/admin")
    cb(1, "adm:add")
    msg(1, "Ключ на 30 дней")
    msg(1, "500")
    msg(1, "Доступ к закрытому чату")
    msg(1, "KEY-AAAA-1111\nKEY-BBBB-2222")
    products = db.products()
    check("товар создан", len(products) == 1)
    check("цена в рублях", products and products[0]["price"] == 500)
    check("на складе 2 позиции", products and products[0]["left"] == 2)

    print("2b. Каталог: разделы и все товары")
    cb(42, "catalog")
    check("раздел «Разное» в меню",
          "Разное" in json.dumps(t.last_markup(), ensure_ascii=False))
    cb(42, "cat_all")
    check("видны все товары",
          "Ключ на 30 дней" in json.dumps(t.last_markup(), ensure_ascii=False))

    print("3. Карточка товара с обложкой")
    pid = products[0]["id"]
    cb(42, f"p:{pid}")
    check("карточка с фото", t.count("sendPhoto") >= 2)
    check("цена в ₽", "500" in t.last_text() and "₽" in t.last_text())

    print("4. Покупка: рубли и реквизиты")
    cb(42, f"buy:{pid}")
    check("показан номер заказа", "#1" in t.last_text() or "Заказ #1" in t.last_text())
    check("сумма в рублях", "500" in t.last_text() and "₽" in t.last_text())
    cb(42, "card:1")
    check("есть кнопка «Я оплатил»", "Я оплатил" in json.dumps(t.last_markup(), ensure_ascii=False))

    print("5. Клиент нажал «оплатил» → админу уходит подтверждение")
    cb(42, "paid:1")
    check("клиенту сказано «проверяю»", t.has_text("Проверяю") or t.has_text("Принял"))
    check("админу пришли кнопки", bool(t.markup_with("admok:1")))

    print("6. Админ подтверждает — товар выдаётся")
    cb(1, "admok:1")
    check("покупателю выдан код", t.has_text("KEY-AAAA-1111"))
    check("склад уменьшился", db.stock_left(pid) == 1)
    check("статус paid", db.order(1)["status"] == STATUS_PAID)
    check("выручка учтена", db.stats()["revenue"] == 500)

    print("7. Повторное подтверждение не выдаёт второй товар")
    cb(1, "admok:1")
    check("склад не изменился", db.stock_left(pid) == 1)

    print("8. Отклонение заказа")
    cb(42, f"buy:{pid}")
    cb(42, "card:2")
    cb(42, "paid:2")
    cb(1, "admno:2")
    check("заказ отменён", db.order(2)["status"] == STATUS_CANCELED)
    check("покупателю сообщили", t.has_text("не подтверждён"))

    print("9. Мои покупки и статистика")
    cb(42, "my")
    check("покупка видна", t.has_text("KEY-AAAA-1111"))
    msg(1, "/admin")
    cb(1, "adm:stats")
    check("статистика в рублях", "500" in t.last_text() and "₽" in t.last_text())

    print("10. Распродажа и запрет покупки без остатка")
    cb(42, f"buy:{pid}")
    cb(42, "card:3")
    cb(42, "paid:3")
    cb(1, "admok:3")
    check("склад пуст", db.stock_left(pid) == 0)
    before = t.count("sendMessage")
    cb(42, f"buy:{pid}")
    check("покупка не началась", t.count("sendMessage") > before)
    check("сообщение «закончился»", "закончился" in t.last_text().lower())

    print("11. Доступ в админку")
    cb(42, "adm")
    check("закрыто для обычных", "только для администратора" in t.last_text().lower())

    print("12. Цифровой товар-файл")
    fid = db.add_product("OBS-пак", "Оверлеи и звуки", 690)
    test_zip = config.ROOT / "data" / "_selftest_pack.zip"
    test_zip.parent.mkdir(exist_ok=True)
    test_zip.write_bytes(b"PK\x05\x06" + b"\x00" * 18)
    db.add_stock(fid, ["file:data/_selftest_pack.zip"])
    cb(42, f"buy:{fid}")
    cb(42, "card:4")
    cb(42, "paid:4")
    cb(1, "admok:4")
    check("файл отправлен документом", t.count("sendDocument") >= 1)
    check("склад не сожжён (файл многоразовый)", db.stock_left(fid) == 1)
    check("заказ оплачен", db.order(4)["status"] == STATUS_PAID)
    test_zip.unlink(missing_ok=True)

    print("13. Промокод, реферал, источники")
    db.add_promo("TEST30", 30, 5)
    msg(42, "/promo TEST30")
    check("промокод активирован", db.get_user(42)["discount"] == 30)
    cb(42, f"buy:{fid}")
    discounted = db.recent_orders(1)[0]
    check("скидка применена к заказу", discounted["discount"] == 207)
    cb(42, f"card:{discounted['id']}")
    cb(42, f"paid:{discounted['id']}")
    cb(1, f"admok:{discounted['id']}")
    check("заказ со скидкой выдан", db.order(discounted["id"])["status"] == STATUS_PAID)
    check("промокод сгорел после покупки", db.get_user(42)["discount"] == 0)

    msg(77, "/start ref_42")
    check("реферер записан", db.get_user(77)["ref_id"] == 42)
    cb(77, f"buy:{fid}")
    referred = db.recent_orders(1)[0]
    cb(77, f"card:{referred['id']}")
    cb(77, f"paid:{referred['id']}")
    cb(1, f"admok:{referred['id']}")
    check("пригласившему начислен бонус", db.get_user(42)["balance"] >= 100)

    msg(88, "/start src_tiktok")
    sources = {r["src"]: r for r in db.stats_by_source()}
    check("метка источника tiktok учтена", "tiktok" in sources)

    print("14. Карточка с фото и галерея")
    db.set_photo(pid, "file:assets/preview_pack.jpg")
    before_photo = t.count("sendPhoto")
    cb(42, f"p:{pid}")
    check("карточка ушла с фото", t.count("sendPhoto") > before_photo)
    before_gallery = t.count("sendPhoto")
    cb(42, "gal")
    check("галерея присылает картинки", t.count("sendPhoto") - before_gallery >= 2)

    print("15. Премиум-эмодзи и цветные кнопки")
    cmd_text = "/icon shop 🔥"
    bot.handle_update({"message": {"chat": {"id": 1}, "from": {"id": 1}, "text": cmd_text,
                                   "entities": [{"type": "custom_emoji", "offset": 11, "length": 2,
                                                 "custom_emoji_id": "5368324170671202286"}]}})
    cb(42, "menu")
    shown = json.dumps(t.last_markup(), ensure_ascii=False)
    check("иконка попала на кнопку «Магазин»", "5368324170671202286" in shown)
    check("у кнопки магазина есть цвет", '"style": "primary"' in shown)
    msg(1, "/icon shop -")
    cb(42, "menu")
    check("иконка убирается",
          "5368324170671202286" not in json.dumps(t.last_markup(), ensure_ascii=False))
    cb(42, f"buy:{fid}")
    new_order = db.recent_orders(1)[0]["id"]
    cb(42, f"card:{new_order}")
    check("«Я оплатил» зелёная",
          '"style": "success"' in json.dumps(t.last_markup(), ensure_ascii=False))

    print("16. Рассылка и отзывы в канал")
    before = t.count("sendMessage")
    msg(1, "/broadcast Тест рассылки")
    check("админ видит предпросмотр", t.has_text("Предпросмотр"))
    msg(42, "/broadcast взлом")
    check("обычный пользователь не может", not t.has_text("взлом") or "взлом" not in t.last_text())
    cb(1, "bc:go")
    time.sleep(1.0)
    check("рассылка дошла пользователям", t.has_text("Тест рассылки"))
    config.REVIEWS_CHANNEL_ID = "-100777"
    cb(42, "rate:1:5")
    check("5⭐ отзыв ушёл в канал",
          any(p.get("chat_id") == "-100777" for _, p, _ in t.calls))
    n_ch = sum(1 for _, p, _ in t.calls if p.get("chat_id") == "-100777")
    cb(42, "rate:1:2")
    check("2⭐ отзыв в канал не уходит",
          sum(1 for _, p, _ in t.calls if p.get("chat_id") == "-100777") == n_ch)
    config.REVIEWS_CHANNEL_ID = ""

    print("17. Бэкап и расширенная статистика")
    docs_before = t.count("sendDocument")
    msg(1, "/backup")
    check("бэкап отправлен админу", t.count("sendDocument") == docs_before + 1)
    name, blob, _mime = [c for c in t.calls if c[0] == "sendDocument"][-1][2]["document"]
    check("файл бэкапа — gzip с базой SQLite",
          name.endswith(".db.gz") and gzip.decompress(blob).startswith(b"SQLite format 3"))
    msg(42, "/backup")
    check("обычному пользователю бэкап недоступен", t.count("sendDocument") == docs_before + 1)
    msg(1, "/stats")
    check("статистика по периодам", "7 дней" in t.last_text() and "Топ товаров" in t.last_text())
    check("в админке есть кнопка бэкапа", bool(t.markup_with("adm:backup")))

    print("\nИтог:", "всё работает" if ok else "есть ошибки")
    return 0 if ok else 1


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        code = selftest()
        os._exit(code)
    if not config.BOT_TOKEN:
        print("Нет BOT_TOKEN. Заполните .env или запустите: python bot.py --selftest")
        raise SystemExit(1)
    db = Storage(config.DB_PATH)
    try:
        from seed_products import sync_seed
        added, updated, removed = sync_seed(db)
        if added or updated or removed:
            print(f"каталог синхронизирован: +{added} ~{updated} -{removed}")
    except Exception as exc:
        print("seed:", exc)
    bot = ShopBot(Telegram(config.BOT_TOKEN), db, config.ADMIN_IDS)
    # вебхук FreeKassa (если заданы ключи)
    from core import payments
    if payments.freekassa_ready():
        from core import fk_server
        fk_server.start(bot)
    # фоновый опрос счетов CryptoBot
    from core import cryptobot
    if cryptobot.ready():
        threading.Thread(target=bot.crypto_poll_loop, daemon=True).start()
        print("CryptoBot: опрос счетов включён")
    print("Магазин запущен. Ctrl+C — остановить.")
    bot.poll_forever()
