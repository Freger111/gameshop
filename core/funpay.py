"""FunPay — покупка лотов для дропшиппинга (неофициальный клиент).

Авторизация: cookie golden_key. Работает через сессию (PHPSESSID),
поэтому GET и POST идут через один opener с cookiejar.

Схема покупки:
  1. GET /lots/offer?id=<offer>  -> csrf_token + price_guard
  2. POST /orders/new (preview=1, method, amount) -> страница подтверждения
     (там новый csrf_token, gate, price_guard)
  3. POST /orders/new (без preview) -> создаётся заказ, списание с баланса
  4. Продавец пишет код в чат -> читаем чат -> забираем код

ВНИМАНИЕ: FunPay не даёт официального API. Автоматизация может нарушать
правила площадки. Используйте на свой риск.
"""
from __future__ import annotations

import http.cookiejar
import re
import time
import urllib.parse
import urllib.request

BASE = "https://funpay.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")


class FunPay:
    def __init__(self, golden_key: str):
        self.golden_key = golden_key
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar))
        self.opener.addheaders = [("User-Agent", UA),
                                  ("Accept-Language", "ru-RU,ru;q=0.9")]
        self.jar.set_cookie(http.cookiejar.Cookie(
            0, "golden_key", golden_key, None, False, ".funpay.com", True,
            False, "/", True, False, None, False, None, None, {}))

    # ---------------------------------------------------------------- http
    def _get(self, url: str) -> str:
        return self.opener.open(url, timeout=30).read().decode("utf-8", "replace")

    def _post(self, url: str, data: dict) -> tuple[int, str]:
        body = urllib.parse.urlencode(data).encode()
        req = urllib.request.Request(url, data=body, headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Referer": BASE + "/lots/offer",
        })
        try:
            resp = self.opener.open(req, timeout=30)
            return resp.status, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace")

    # ---------------------------------------------------------------- auth
    def logged_in(self) -> bool:
        html = self._get(BASE + "/")
        return "user-link" in html and "Выйти" in html

    def balance(self) -> str:
        html = self._get(BASE + "/account/balance")
        m = re.search(r'class="balance-value[^"]*"[^>]*>\s*([\d\s]+[,\.]?\d*)', html)
        return m.group(1).strip() if m else "?"

    # ---------------------------------------------------------------- лот
    def lot(self, offer_id: str) -> dict:
        html = self._get(f"{BASE}/lots/offer?id={offer_id}")
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', html)
        guard = re.search(r'name="price_guard" value="([^"]+)"', html)
        title = re.search(r"<title>(.*?)</title>", html, re.S)
        return {
            "csrf": csrf.group(1) if csrf else "",
            "guard": guard.group(1) if guard else "",
            "title": title.group(1).strip() if title else "",
            "html": html,
        }

    def _confirm_form(self, html: str) -> dict:
        m = re.search(
            r'<form[^>]*action=""[^>]*>(.*?)</form>', html, re.S)
        inner = m.group(1) if m else html
        fields = dict(re.findall(r'<input[^>]*name="([^"]+)"[^>]*value="([^"]*)"', inner))
        return fields

    def preview(self, offer_id: str, method: str = "21", amount: int = 1) -> dict:
        lot = self.lot(offer_id)
        code, body = self._post(BASE + "/orders/new", {
            "csrf_token": lot["csrf"], "type": "lot", "preview": "1",
            "offer_id": offer_id, "price_guard": lot["guard"],
            "method": method, "amount": str(amount),
        })
        return {"status": code, "body": body, "lot": lot}

    def buy(self, offer_id: str, method: str = "21", amount: int = 1,
            player: str = "") -> tuple[bool, str]:
        """Создаёт заказ. Возвращает (успех, описание)."""
        preview = self.preview(offer_id, method, amount)
        if preview["status"] != 200 or "Подтверждение заказа" not in preview["body"]:
            return False, f"preview failed: HTTP {preview['status']}"
        fields = self._confirm_form(preview["body"])
        fields.setdefault("player", player)
        code, body = self._post(BASE + "/orders/new", fields)
        if code != 200:
            return False, f"order failed: HTTP {code}"
        low = body.lower()
        if "ошибка" in low and "заказ" not in low:
            return False, "ошибка при заказе"
        return True, body

    # ---------------------------------------------------------------- чаты
    def orders(self) -> list[dict]:
        html = self._get(BASE + "/orders/trade")
        out = []
        for m in re.finditer(r'href="([^"]*/orders/([^"/]+))"[^>]*>(.*?)</a>', html, re.S):
            out.append({"url": m.group(1), "id": m.group(2)})
        return out

    def chat_messages(self, node: str) -> list[str]:
        html = self._get(f"{BASE}/chat/?node={node}")
        msgs = re.findall(
            r'<div[^>]*class="[^"]*chat-msg-text[^"]*"[^>]*>(.*?)</div>', html, re.S)
        return [re.sub(r"<[^>]+>", " ", m).strip() for m in msgs]

    def last_chat_node(self) -> str:
        """ID чата последнего заказа (после покупки)."""
        try:
            html = self._get(BASE + "/orders/trade")
        except Exception:
            return ""
        nodes = re.findall(r'/chat/\?node=([A-Za-z0-9\-_]+)', html)
        return nodes[0] if nodes else ""

    def wait_code(self, node: str, timeout: int = 600, poll: int = 10) -> list[str]:
        """Ждёт сообщения продавца и возвращает строки, похожие на код."""
        deadline = time.time() + timeout
        seen: list[str] = []
        while time.time() < deadline:
            try:
                for text in self.chat_messages(node):
                    if text not in seen:
                        seen.append(text)
                codes = [t for t in seen if re.search(r"[A-Za-z0-9]{4,}", t) and len(t) < 200]
                if codes:
                    return codes
            except Exception:
                pass
            time.sleep(poll)
        return []
