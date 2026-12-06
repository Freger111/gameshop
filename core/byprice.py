"""ByPrice Store API — автоматическая покупка кодов активации.

Документация: https://287.bypriceactivate.pro/developers
База: https://287.bypriceactivate.pro/api/v1/store
Авторизация: Bearer <токен stk_...>

Схема: бот продаёт товар -> при оплате создаёт заказ в магазине ->
получает готовый код (и ссылку активации) -> выдаёт клиенту.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
import uuid

from . import config

BASE = "https://287.bypriceactivate.pro/api/v1/store"


def ready() -> bool:
    return bool(config.BYPRICE_API_TOKEN)


def _request(method: str, path: str, data: dict | None = None,
             idempotency: str | None = None) -> dict:
    headers = {
        "Authorization": "Bearer " + config.BYPRICE_API_TOKEN,
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "FrolikShop/1.0",
    }
    if idempotency:
        headers["Idempotency-Key"] = idempotency
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=40) as resp:
        return json.loads(resp.read().decode("utf-8"))


def products() -> list[dict]:
    data = _request("GET", "/products?limit=200")
    return data.get("data") or []


def product(product_key: str) -> dict:
    data = _request("GET", f"/products/{product_key}")
    return data.get("data") or {}


def wallet() -> dict:
    data = _request("GET", "/wallet")
    return data.get("data") or {}


def _delivery(order: dict) -> tuple[str, str]:
    for item in order.get("deliveries") or []:
        if item.get("code"):
            return item.get("code", ""), item.get("activation_url", "")
    return "", ""


def buy(product_key: str, quantity: int = 1, timeout: int = 120) -> tuple[str, str, str]:
    """Возвращает (статус, код, ссылка активации).

    статус: fulfilled / awaiting_stock / failed:<причина>
    """
    if not ready():
        return "failed:нет токена ByPrice", "", ""
    key = f"frolikshop-{product_key}-{uuid.uuid4().hex[:12]}"
    try:
        data = _request("POST", "/orders", {
            "items": [{"product_key": product_key, "quantity": quantity}],
            "allow_backorder": False,
        }, idempotency=key)
        order = data.get("data") or {}
        status = order.get("status", "")
        if status == "fulfilled":
            code, url = _delivery(order)
            if code:
                return "fulfilled", code, url
        # ждём выдачу
        public_id = order.get("public_id")
        deadline = time.time() + timeout
        while public_id and time.time() < deadline:
            time.sleep(4)
            check = _request("GET", f"/orders/{public_id}").get("data") or {}
            if check.get("status") == "fulfilled":
                code, url = _delivery(check)
                if code:
                    return "fulfilled", code, url
            if check.get("status") in ("cancelled", "manual_review"):
                return check.get("status", "failed"), "", ""
        return status or "pending", "", ""
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:200]
        return f"failed:HTTP {exc.code} {body}", "", ""
    except Exception as exc:
        return f"failed:{type(exc).__name__}: {exc}", "", ""


def check() -> tuple[bool, str]:
    if not ready():
        return False, "Токен ByPrice не задан (BYPRICE_API_TOKEN)"
    try:
        me = _request("GET", "/me").get("data") or {}
        bal = wallet().get("balance_micro", 0) / 1_000_000
        return True, f"OK · {me.get('email')} · баланс {bal:.2f} USDT"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}: токен не принят"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


if __name__ == "__main__":
    ok, msg = check()
    print(("✓ " if ok else "✗ ") + msg)
