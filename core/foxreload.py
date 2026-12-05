"""FoxReload API — автоматическая закупка цифровых товаров (дропшиппинг).

Документация: https://foxreload.com/ru/docs/api
База: https://public-api.foxreload.com
Авторизация: заголовок X-API-Key.

Схема: бот продаёт товар -> при оплате создаём заказ у FoxReload ->
оплачиваем с баланса -> опрашиваем статус -> получаем коды -> выдаём клиенту.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from . import config

BASE = "https://public-api.foxreload.com"


def ready() -> bool:
    return bool(config.FOXRELOAD_API_KEY)


def _request(method: str, path: str, data: dict | None = None) -> dict | list:
    headers = {
        "X-API-Key": config.FOXRELOAD_API_KEY,
        "X-Language": "ru",
        "X-Currency": "rub",
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "GameShop/1.0",
    }
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def balances() -> list:
    return _request("GET", "/api/access/me/balances/")


def categories(limit: int = 20) -> list:
    data = _request("GET", f"/api/categories/?limit={limit}")
    return data.get("items") if isinstance(data, dict) else (data or [])


def search(query: str, limit: int = 10) -> list:
    data = _request("GET", f"/api/products/search?query={urllib.parse.quote(query)}&limit={limit}")
    return data if isinstance(data, list) else (data.get("items") or [])


import urllib.parse  # noqa: E402


def product(product_id: str) -> dict:
    return _request("GET", f"/api/products/{product_id}")


def create_order(item_id: str, quantity: int = 1) -> dict:
    return _request("POST", "/api/orders/",
                    {"items": [{"itemId": item_id, "quantity": quantity}]})


def pay_order(order_id: str) -> dict:
    return _request("POST", f"/api/orders/{order_id}/pay", {"paymentProvider": None})


def order(order_id: str) -> dict:
    return _request("GET", f"/api/orders/{order_id}")


def order_codes(order_id: str) -> tuple[str, list[str]]:
    """Возвращает (status, коды)."""
    data = order(order_id)
    status = data.get("status", "unknown")
    codes: list[str] = []
    for item in data.get("items") or []:
        for code in item.get("externalData") or []:
            if code:
                codes.append(str(code))
    return status, codes


def buy(item_id: str, quantity: int = 1, timeout: int = 90) -> tuple[str, list[str]]:
    """Полный цикл: создать заказ -> оплатить -> дождаться кодов.

    Возвращает (status, коды). status: completed / pending / failed:<причина>.
    """
    if not ready():
        return "failed:нет ключа FoxReload", []
    try:
        created = create_order(item_id, quantity)
        oid = created.get("id")
        if not oid:
            return f"failed:{created}", []
        pay_order(oid)
        deadline = time.time() + timeout
        while time.time() < deadline:
            status, codes = order_codes(oid)
            if status == "completed" and len(codes) >= quantity:
                return "completed", codes
            if status in ("failed", "canceled", "cancelled"):
                return f"failed:{status}", codes
            time.sleep(3)
        return "pending", []
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:200]
        return f"failed:HTTP {exc.code} {body}", []
    except Exception as exc:
        return f"failed:{type(exc).__name__}: {exc}", []


def check() -> tuple[bool, str]:
    if not ready():
        return False, "Ключ FoxReload не задан в .env (FOXRELOAD_API_KEY)"
    try:
        bal = balances()
        return True, f"Связь есть. Балансы: {bal}"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}: ключ не принят"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


if __name__ == "__main__":
    ok, msg = check()
    print(("✓ " if ok else "✗ ") + msg)
