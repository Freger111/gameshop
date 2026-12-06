"""Каталог из products_seed.json: наполнение и синхронизация.

- seed_if_empty(db) — наполняет только пустую базу
- sync_seed(db)    — приводит каталог к seed: добавляет новые, обновляет
                     цены/описания/фото, удаляет лишние товары

Запуск вручную: python seed_products.py sync
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import config  # noqa: E402
from core.storage import Storage  # noqa: E402

SEED = Path(__file__).resolve().parent / "products_seed.json"


def _add(db: Storage, item: dict) -> int:
    pid = db.add_product(item["title"], item.get("description", ""), int(item["price"]),
                         category=item.get("category", "Разное"))
    items = item.get("items") or []
    if items:
        db.add_stock(pid, items)
    photo = item.get("photo") or ""
    if photo and (config.ROOT / photo).exists():
        db.set_photo(pid, "file:" + photo)
    if item.get("fox_id"):
        db.set_fox_id(pid, item["fox_id"])
    if item.get("funpay_id"):
        db.set_funpay_id(pid, item["funpay_id"])
    if item.get("byprice_key"):
        db.set_byprice_key(pid, item["byprice_key"])
    if item.get("instruction"):
        db.set_instruction(pid, item["instruction"])
    if not item.get("active", True):
        db.set_active(pid, False)
    return pid


def seed_if_empty(db: Storage) -> int:
    if db.products(active_only=False):
        return 0
    if not SEED.exists():
        return 0
    data = json.loads(SEED.read_text(encoding="utf-8"))
    for item in data:
        _add(db, item)
    return len(data)


def sync_seed(db: Storage) -> tuple[int, int, int]:
    """Возвращает (добавлено, обновлено, удалено)."""
    if not SEED.exists():
        return 0, 0, 0
    data = json.loads(SEED.read_text(encoding="utf-8"))
    titles = {item["title"] for item in data}
    existing = {p["title"]: p for p in db.products(active_only=False)}

    removed = 0
    for title, p in existing.items():
        if title not in titles:
            with db.lock:
                db.db.execute("DELETE FROM stock WHERE product_id = ?", (p["id"],))
                db.db.execute("DELETE FROM products WHERE id = ?", (p["id"],))
                db.db.commit()
            removed += 1

    added = updated = 0
    for item in data:
        p = existing.get(item["title"])
        if p:
            with db.lock:
                db.db.execute(
                    "UPDATE products SET description = ?, price = ?, category = ?, "
                    "fox_id = ?, funpay_id = ?, byprice_key = ?, instruction = ? WHERE id = ?",
                    (item.get("description", ""), int(item["price"]),
                     item.get("category", "Разное"), item.get("fox_id") or "",
                     item.get("funpay_id") or "", item.get("byprice_key") or "",
                     item.get("instruction") or "", p["id"]))
                db.db.commit()
            photo = item.get("photo") or ""
            if photo and (config.ROOT / photo).exists():
                db.set_photo(p["id"], "file:" + photo)
            updated += 1
        else:
            _add(db, item)
            added += 1
    return added, updated, removed


def main() -> int:
    db = Storage(config.DB_PATH)
    if "sync" in sys.argv:
        added, updated, removed = sync_seed(db)
        print(f"добавлено: {added} | обновлено: {updated} | удалено: {removed}")
    else:
        count = seed_if_empty(db)
        print(f"добавлено товаров: {count}" if count else "каталог уже заполнен — пропуск")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
