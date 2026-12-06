"""Показывает, в каком виде поставщики отдают цены и баланс (нужен для сравнения цен).

    python probe_suppliers.py

Ключи берутся из .env. Ничего не покупает и не меняет — только читает.
Результат (без ключей) можно скопировать и прислать.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from core import byprice, config, foxreload  # noqa: E402

SEED = json.loads((Path(__file__).parent / "products_seed.json").read_text(encoding="utf-8-sig"))


def show(title, fn):
    print(f"\n=== {title} ===")
    try:
        data = fn()
        print(json.dumps(data, ensure_ascii=False, indent=1)[:1800])
    except Exception as exc:
        print(f"ошибка: {type(exc).__name__}: {exc}")


if foxreload.ready():
    fox = next((p for p in SEED if p.get("fox_id")), None)
    show("FoxReload: балансы", foxreload.balances)
    if fox:
        show(f"FoxReload: товар «{fox['title']}» (наша цена {fox['price']} ₽)",
             lambda: foxreload.product(fox["fox_id"]))
else:
    print("FOXRELOAD_API_KEY не задан — пропускаю FoxReload")

if byprice.ready():
    show("ByPrice: кошелёк", byprice.wallet)
    show("ByPrice: первые 2 товара", lambda: byprice.products()[:2])
else:
    print("BYPRICE_API_TOKEN не задан — пропускаю ByPrice")
