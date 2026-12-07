"""CryptoBot (Crypto Pay) — приём крипты с автоподтверждением.

Документация: https://help.crypt.bot/crypto-pay-api
База: https://pay.crypt.bot/api
Авторизация: заголовок Crypto-Pay-API-Token.

Схема: бот создаёт счёт в крипте (USDT/TON/BTC), покупатель оплачивает,
бот опрашивает статус (без вебхука — работает на любом хостинге) и при
статусе paid запускает автовыдачу.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

from . import config

BASE = "https://pay.crypt.bot/api"


def ready() -> bool:
    return bool(config.CRYPTOBOT_TOKEN)


def _headers() -> dict:
    return {
        "Crypto-Pay-API-Token": config.CRYPTOBOT_TOKEN,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def create_invoice(amount: str, asset: str, description: str,
                   payload: str = "", expires_in: int = 1800) -> dict:
    """Создаёт счёт. amount — строка в единицах актива (например '1.5')."""
    body = json.dumps({
        "asset": asset,
        "amount": amount,
        "description": description[:1024],
        "expires_in": expires_in,
        "allow_anonymous": False,
        "payload": payload,
    }).encode()
    req = urllib.request.Request(BASE + "/createInvoice", data=body,
                                 headers=_headers(), method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if not data.get("ok"):
        raise RuntimeError(str(data.get("error") or data))
    return data["result"]


def invoice_status(invoice_id: int) -> str:
    """Возвращает статус: active / paid / expired / unknown."""
    req = urllib.request.Request(
        BASE + f"/getInvoices?invoice_ids={invoice_id}", headers=_headers())
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    items = (data.get("result") or {}).get("items") or []
    if not items:
        return "unknown"
    return items[0].get("status", "unknown")


def check() -> tuple[bool, str]:
    if not ready():
        return False, "Токен CryptoBot не задан (CRYPTOBOT_TOKEN)"
    try:
        req = urllib.request.Request(
            BASE + "/getMe", headers=_headers())
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        app = (data.get("result") or {}).get("name", "")
        return True, f"OK · приложение: {app}"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}: токен не принят"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


if __name__ == "__main__":
    ok, msg = check()
    print(("✓ " if ok else "✗ ") + msg)
