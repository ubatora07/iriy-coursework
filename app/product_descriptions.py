"""Сверенные описания конкретных упаковок. Исходные снимки Europharma сохраняются."""
import json
from functools import lru_cache

from .config import DATA_DIR


@lru_cache(maxsize=1)
def descriptions():
    path = DATA_DIR / "imports" / "training-descriptions.json"
    return json.loads(path.read_text(encoding="utf-8"))


def reviewed_product(record):
    entry = descriptions().get(record.get("id"))
    if entry and entry["sourceUrl"] == record.get("sourceUrl"):
        return entry
    return None


def public_medicine_record(snapshot):
    """Показываем сверенные сведения, сохраняя исходный снимок в SQLite."""
    record = dict(snapshot)
    review = reviewed_product(record)
    if review:
        record["description"] = review["description"]
        if review.get("sourceConflict"):
            record.update(rx=None, sourcePrescriptionStatus=None, instructionUrl=None)
    return record
