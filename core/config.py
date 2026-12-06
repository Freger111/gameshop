"""Настройки магазина."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
ASSETS = ROOT / "assets"
DATA.mkdir(exist_ok=True)
ASSETS.mkdir(exist_ok=True)
DB_PATH = DATA / "shop.db"


def load_env() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env()

VERSION = "1.5-photos"   # меняется при каждом обновлении кода — видно в /version

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
ADMIN_IDS = {
    int(x) for x in os.environ.get("ADMIN_IDS", "").replace(";", ",").split(",")
    if x.strip().isdigit()
}

SHOP_NAME = os.environ.get("SHOP_NAME", "Frolik Shop")

# manual — оплата по реквизитам с подтверждением админом
# yookassa — автоматическая оплата картой/СБП через ЮKassa
# freekassa — автоматическая оплата картой/СБП через FreeKassa
PAYMENT_MODE = os.environ.get("PAYMENT_MODE", "manual").lower()

PAY_CARD = os.environ.get("PAY_CARD", "")
PAY_SBP = os.environ.get("PAY_SBP", "")          # телефон или ссылка СБП
PAY_NAME = os.environ.get("PAY_NAME", "")
PAY_NOTE = os.environ.get("PAY_NOTE", "В комментарии к переводу укажите номер заказа.")

YOOKASSA_SHOP_ID = os.environ.get("YOOKASSA_SHOP_ID", "")
YOOKASSA_SECRET = os.environ.get("YOOKASSA_SECRET", "")
RETURN_URL = os.environ.get("RETURN_URL", "")


# FoxReload — оптовый поставщик цифровых товаров (дропшиппинг по API)
FOXRELOAD_API_KEY = os.environ.get("FOXRELOAD_API_KEY", "")

# FunPay — второй поставщик (неофициальный клиент, golden_key)
FUNPAY_GOLDEN_KEY = os.environ.get("FUNPAY_GOLDEN_KEY", "")
FUNPAY_METHOD = os.environ.get("FUNPAY_METHOD", "21")

# Партнёрка Digiseller: продажа чужих цифровых товаров со своей витрины
DIGISELLER_SELLER_ID = os.environ.get("DIGISELLER_SELLER_ID", "")
DIGISELLER_API_KEY = os.environ.get("DIGISELLER_API_KEY", "")

MAX_ITEMS_PER_ADD = 500
ORDER_TTL_MINUTES = int(os.environ.get("ORDER_TTL_MINUTES", "120"))

# Бонусы: кэшбэк % от каждой покупки на бонусный счёт
CASHBACK_PERCENT = int(os.environ.get("CASHBACK_PERCENT", "5"))

# ByPrice — магазин кодов активации (Store API, Bearer-токен)
BYPRICE_API_TOKEN = os.environ.get("BYPRICE_API_TOKEN", "")

# Канал для автопубликации хороших отзывов (-100...) и ссылка для кнопки «Отзывы»
REVIEWS_CHANNEL_ID = os.environ.get("REVIEWS_CHANNEL_ID", "")
REVIEWS_URL = os.environ.get("REVIEWS_URL", "")
