"""Инструмент FoxReload: поиск товаров поставщика и привязка к каталогу бота.

Примеры:
    python fox_tool.py search steam
    python fox_tool.py balance
    python fox_tool.py list
    python fox_tool.py link 5 product_01ky...
    python fox_tool.py unlink 5
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import config, foxreload  # noqa: E402
from core.storage import Storage  # noqa: E402


def cmd_search(query: str) -> None:
    items = foxreload.search(query, 15)
    if not items:
        print("ничего не найдено")
        return
    for p in items:
        price = p.get("price") or "—"
        print(f"{p.get('name')}\n  цена: {price} {p.get('currency', '')} · "
              f"в наличии: {p.get('quantity')} · id: {p.get('id')}")


def cmd_balance() -> None:
    print("балансы:", foxreload.balances())


def cmd_list() -> None:
    db = Storage(config.DB_PATH)
    for p in db.products(active_only=False):
        fox = p.get("fox_id") or ""
        mark = f"  [FoxReload: {fox}]" if fox else ""
        print(f"#{p['id']} {p['title']} — {p['price']} ₽{mark}")


def cmd_link(product_id: int, fox_id: str) -> None:
    db = Storage(config.DB_PATH)
    if not db.get_product(product_id):
        print("товар не найден")
        return
    db.set_fox_id(product_id, fox_id)
    print(f"товар #{product_id} привязан к FoxReload {fox_id}")


def cmd_unlink(product_id: int) -> None:
    db = Storage(config.DB_PATH)
    db.set_fox_id(product_id, "")
    print(f"товар #{product_id} отвязан от FoxReload")


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 1
    cmd = argv[1]
    if cmd == "search":
        cmd_search(argv[2] if len(argv) > 2 else "steam")
    elif cmd == "balance":
        cmd_balance()
    elif cmd == "list":
        cmd_list()
    elif cmd == "link":
        cmd_link(int(argv[2]), argv[3])
    elif cmd == "unlink":
        cmd_unlink(int(argv[2]))
    else:
        print("неизвестная команда:", cmd)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
