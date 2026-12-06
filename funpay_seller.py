"""Бот-продавец FunPay: автовыдача кодов + поднятие лотов.

Работает по cookie golden_key (как и клиент FunPay).

Что делает:
  1. Раз в N секунд смотрит чаты FunPay.
  2. Находит оплаченные заказы ("Покупатель ... оплатил заказ #XXXX").
  3. Достаёт код из склада (funpay_stock.json) и отправляет покупателю.
  4. Помнит выданные заказы (funpay_state.json), чтобы не выдать дважды.
  5. Раз в 4 часа поднимает лоты.

Запуск:  python funpay_seller.py
Склад:   funpay_stock.json
    {
      "fortnite": ["КОД-1", "КОД-2"],
      "vbucks":   ["КОД-3"]
    }
Ключевое слово из текста заказа ищется в названиях склада.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://funpay.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
ROOT = Path(__file__).resolve().parent
STOCK_FILE = ROOT / "funpay_stock.json"
STATE_FILE = ROOT / "funpay_state.json"
POLL_SECONDS = 30
RAISE_SECONDS = 4 * 3600
# твой ник на FunPay — чтобы не выдавать коды по своим же покупкам
OWN_NICK = "fanfroloffg"


class FunPaySeller:
    def __init__(self, golden_key: str):
        self.key = golden_key
        self.cookie = "golden_key=" + golden_key
        self.csrf = ""

    def _headers(self, referer: str = "") -> dict:
        h = {"User-Agent": UA, "Accept-Language": "ru-RU,ru;q=0.9",
             "Cookie": self.cookie}
        if referer:
            h["Referer"] = referer
        if self.csrf:
            h["csrf-token"] = self.csrf
            h["X-CSRF-Token"] = self.csrf
        return h

    def get(self, url: str) -> str:
        return urllib.request.urlopen(
            urllib.request.Request(url, headers=self._headers()), timeout=30
        ).read().decode("utf-8", "replace")

    def load_csrf(self) -> str:
        html = self.get(BASE + "/")
        m = re.search(r'&quot;csrf-token&quot;:&quot;([a-z0-9]+)&quot;', html) or \
            re.search(r'"csrf-token":"([a-z0-9]+)"', html)
        self.csrf = m.group(1) if m else ""
        return self.csrf

    # ---------------------------------------------------------------- чаты
    def chats(self) -> list[dict]:
        html = self.get(BASE + "/chat/")
        out = []
        for m in re.finditer(r'data-id="(\d+)"[^>]*>(.*?)</a>', html, re.S):
            text = re.sub(r"<[^>]+>", " ", m.group(2))
            text = re.sub(r"\s+", " ", text).strip()
            out.append({"node": m.group(1), "text": text})
        return out

    def chat_html(self, node: str) -> str:
        return self.get(f"{BASE}/chat/?node={node}")

    def chat_texts(self, node: str) -> list[str]:
        html = self.chat_html(node)
        blocks = re.findall(r'class="chat-msg-text"[^>]*>(.*?)</div>', html, re.S)
        return [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", b)).strip() for b in blocks]

    def send_message(self, node: str, text: str) -> bool:
        if not self.csrf:
            self.load_csrf()
        data = urllib.parse.urlencode({"node": node, "content": text}).encode()
        req = urllib.request.Request(
            BASE + "/chat/message", data=data,
            headers={**self._headers(f"{BASE}/chat/?node={node}"),
                     "Content-Type": "application/x-www-form-urlencoded"})
        try:
            resp = urllib.request.urlopen(req, timeout=30)
            body = resp.read().decode("utf-8", "replace")
            return resp.status == 200 and '"error":0' in body.replace(" ", "")
        except Exception:
            return False

    # ---------------------------------------------------------------- лоты
    def raise_lots(self) -> int:
        html = self.get(BASE + "/lots/")
        ids = sorted(set(re.findall(r'data-lot-id="(\d+)"', html) or
                         re.findall(r"/lots/offer\?id=(\d+)", html)))
        raised = 0
        for lot in ids[:50]:
            try:
                data = urllib.parse.urlencode({"lot_id": lot}).encode()
                req = urllib.request.Request(
                    BASE + "/lots/raise", data=data,
                    headers={**self._headers(BASE + "/lots/"),
                             "Content-Type": "application/x-www-form-urlencoded"})
                urllib.request.urlopen(req, timeout=20).read()
                raised += 1
            except Exception:
                pass
        return raised

    # ---------------------------------------------------------------- склад
    @staticmethod
    def load_json(path: Path, default):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default

    @staticmethod
    def save_json(path: Path, data) -> None:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def take_code(self, order_text: str) -> str | None:
        """Достаёт и сразу удаляет код из склада по ключевому слову."""
        stock = self.load_json(STOCK_FILE, {})

        def norm(t: str) -> str:
            return re.sub(r"[^a-zа-я0-9]", "", t.lower())

        low = norm(order_text)
        for key in stock:
            if key.startswith("_"):
                continue
            if norm(key) and norm(key) in low and stock[key]:
                code = stock[key].pop(0)
                self.save_json(STOCK_FILE, stock)
                return code
        return None

    # ---------------------------------------------------------------- цикл
    def poll_once(self) -> int:
        state = self.load_json(STATE_FILE, {"done": []})
        done = set(state.get("done") or [])
        sent = 0
        for chat in self.chats():
            node = chat["node"]
            texts = self.chat_texts(node)
            for text in texts:
                m = re.search(r"оплатил\s+заказ\s+#([A-Z0-9]+)", text, re.I)
                if not m:
                    continue
                order_id = m.group(1)
                # пропускаем чаты, где покупатель — это ты сам
                if f"покупатель {OWN_NICK}".lower() in text.lower():
                    continue
                if order_id in done:
                    continue
                code = self.take_code(text)
                if not code:
                    print(f"⚠️ заказ {order_id}: нет кода в складе")
                    done.add(order_id)
                    continue
                ok = self.send_message(
                    node,
                    f"✅ Заказ #{order_id} выполнен.\n\n{code}\n\n"
                    f"Спасибо за покупку!")
                if ok:
                    print(f"✅ заказ {order_id}: код выдан")
                    done.add(order_id)
                    sent += 1
                else:
                    print(f"❌ заказ {order_id}: не удалось отправить")
        state["done"] = sorted(done)[-500:]
        self.save_json(STATE_FILE, state)
        return sent

    def run(self) -> None:
        if not self.load_csrf():
            print("⚠️ Не удалось получить csrf — проверь golden_key")
        print("Бот-продавец FunPay запущен")
        last_raise = 0
        while True:
            try:
                self.poll_once()
                if time.time() - last_raise > RAISE_SECONDS:
                    n = self.raise_lots()
                    print(f"⬆️ поднято лотов: {n}")
                    last_raise = time.time()
            except Exception as exc:
                print("ошибка:", exc)
            time.sleep(POLL_SECONDS)


def main() -> int:
    import os
    key = os.environ.get("FUNPAY_GOLDEN_KEY", "")
    if not key:
        env = ROOT / ".env"
        if env.exists():
            for line in env.read_text(encoding="utf-8").splitlines():
                if line.startswith("FUNPAY_GOLDEN_KEY="):
                    key = line.split("=", 1)[1].strip()
    if not key:
        print("Нет FUNPAY_GOLDEN_KEY в .env")
        return 1
    if not STOCK_FILE.exists():
        STOCK_FILE.write_text(json.dumps({"fortnite": [], "vbucks": []},
                                         ensure_ascii=False, indent=2), encoding="utf-8")
        print("создан шаблон склада:", STOCK_FILE.name)
    FunPaySeller(key).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
