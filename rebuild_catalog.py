"""Пересборка каталога: удаляет старые товары и заливает новый список (с фото)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import config  # noqa: E402
from core.storage import Storage  # noqa: E402

SEED = Path(__file__).resolve().parent / "products_seed.json"

db = Storage(config.DB_PATH)
with db.lock:
    db.db.execute("DELETE FROM stock")
    db.db.execute("DELETE FROM products")
    db.db.commit()

data = json.loads(SEED.read_text(encoding="utf-8"))
for item in data:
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
    print(f"#{pid} {item['title']} — {item['price']} ₽"
          + ("  [фото]" if photo else "")
          + ("  [FoxReload]" if item.get("fox_id") else ""))
