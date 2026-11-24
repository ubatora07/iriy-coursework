"""Читаем только известные источники Europharma; HTML не исполняется."""

import asyncio
import hashlib
import json
import re
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from bs4 import BeautifulSoup

from app.config import BASE_DIR
from app.product_descriptions import reviewed_product
from .common import IntegrationError, fetch_limited

CACHE_DIR = Path(BASE_DIR) / ".cache" / "sources-python"


def source_url(value, image=False):
    try:
        parsed = urlsplit(value if isinstance(value, str) else "")
        host = "st.europharma.kz" if image else "europharma.kz"
        if (parsed.scheme != "https" or parsed.hostname != host or parsed.username
                or parsed.password or parsed.port not in (None, 443)
                or (image and not parsed.path.startswith("/cache/product/"))):
            raise ValueError()
        return urlunsplit(("https", host, parsed.path or "/", parsed.query, parsed.fragment))
    except (ValueError, TypeError):
        raise IntegrationError("Этот источник не поддерживается.", 400, "INVALID_SOURCE") from None


def clean(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def find_product(value):
    if isinstance(value, list):
        return next((found for item in value if (found := find_product(item))), None)
    if not isinstance(value, dict):
        return None
    types = value.get("@type", [])
    if isinstance(types, str):
        types = [types]
    if any(kind in ("Product", "Drug") for kind in types):
        return value
    return find_product(value.get("@graph"))


def parse_medicine_details(html, url):
    source_url(url)
    soup = BeautifulSoup(html, "html.parser")
    product = None
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            product = product or find_product(json.loads(script.get_text()))
        except (ValueError, TypeError):
            continue
    if not product or not product.get("name"):
        raise IntegrationError("На странице нет подтверждённых сведений о товаре.")
    ingredient = clean(product.get("activeIngredient") or product.get("nonProprietaryName"))
    producer = product.get("manufacturer") or product.get("brand") or {}
    manufacturer = clean(producer.get("name")) if isinstance(producer, dict) else ""
    status = re.split(r"[/#]", clean(product.get("prescriptionStatus")))[-1].lower()
    rx = True if status == "prescriptiononly" else False if status in ("otc", "overthecounter") else None
    fields = {}
    titles = {"лекарственная форма", "фармакотерапевтическая группа", "показания к применению",
              "условия отпуска из аптек", "описание"}
    for label in soup.select("p > strong, p > b"):
        title = clean(label.get_text()).rstrip(":.")
        if title.lower() not in titles:
            continue
        paragraph = label.find_parent("p")
        content = clean(paragraph.get_text()).replace(title, "", 1).lstrip(": ")
        following = paragraph.find_next_sibling()
        while not content and following and following.name == "p" and not following.select("strong,b"):
            content = clean(following.get_text())
            following = following.find_next_sibling()
        if content:
            fields.setdefault(title.lower(), content)
    dispensing = fields.get("условия отпуска из аптек", "")
    prefix = r"^(?:(?:препарат\s+)?отпускается\s+)?"
    if re.search(prefix + r"без\s+рецепта(?:[.\s]|$)", dispensing, re.I):
        rx = False
    elif re.search(prefix + r"по\s+рецепту(?:[.\s]|$)", dispensing, re.I):
        rx = True
    form = fields.get("лекарственная форма", "")
    group = fields.get("фармакотерапевтическая группа") or clean(product.get("category"))
    facts = [clean(product["name"])]
    for title, value, limit in [("Форма выпуска", form, 160), ("Действующее вещество", ingredient, 2000),
                                ("Группа в источнике", group, 220), ("Производитель", manufacturer, 2000)]:
        if value:
            facts.append(f"{title}: {value[:limit]}")
    sections = []
    if form:
        sections.append({"title": "Форма выпуска", "text": form[:160]})
    indication = fields.get("показания к применению", "").split()
    if indication:
        # Полная инструкция остаётся у источника; возвращаем короткий фрагмент.
        sections.append({"title": "Показания — короткий фрагмент источника",
                         "text": " ".join(indication[:25]) + ("…" if len(indication) > 25 else "")})
    if rx is not None:
        sections.append({"title": "Условия отпуска", "text": "По рецепту. Назначение и рецепт оформляет врач."
                         if rx else "Без рецепта по данным источника."})
    result = {"description": ".\n\n".join(facts).replace("..", "."), "rx": rx, "sourceUrl": url,
              "sourceName": "Europharma Казахстан", "sections": sections}
    if ingredient:
        result["ingredient"] = ingredient
    if manufacturer:
        result["manufacturer"] = manufacturer
    if re.search(r"инструкция по (?:медицинскому )?применению|показания к применению|условия отпуска из аптек",
                 soup.get_text(), re.I):
        result["instructionUrl"] = url
    return result


def cache_key(url):
    return hashlib.sha256(url.encode()).hexdigest()


async def read_cache(key, age):
    try:
        saved = json.loads(await asyncio.to_thread((CACHE_DIR / f"{key}.json").read_text, encoding="utf-8"))
        if time.time() - saved["savedAt"] < age:
            return saved["data"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


async def write_cache(key, data):
    try:
        await asyncio.to_thread(CACHE_DIR.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread((CACHE_DIR / f"{key}.json").write_text,
                                json.dumps({"savedAt": time.time(), "data": data}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass  # Кэш необязателен: при read-only запуске возвращаем живой ответ.


async def medicine_details(url, catalog, client=None):
    url = source_url(url)
    item = next((item for item in catalog if item.get("sourceUrl") == url), None)
    if item is None:
        raise IntegrationError("Товара с такой ссылкой нет в импортированном каталоге.", 404, "UNKNOWN_PRODUCT")
    review = reviewed_product(item)
    if review and review.get("sourceConflict"):
        # У источника смешаны сведения. Даже закэшированный старый ответ с OTC здесь неприменим.
        return {"description": review["description"], "rx": None, "instructionUrl": None, "sections": [],
                "sourceUrl": url, "sourceName": item.get("sourceName") or "Europharma Казахстан"}
    key = cache_key(url)
    saved = await read_cache(key, 7 * 86400)
    if saved is not None:
        return saved
    raw, _ = await fetch_limited(url, allowed_hosts={"europharma.kz"}, client=client)
    html = raw.decode("utf-8", errors="replace")
    if "\ufffd" in html:
        html = raw.decode("cp1251", errors="replace")
    result = parse_medicine_details(html, url)
    await write_cache(key, result)
    return result


async def medicine_image(url, client=None):
    url = source_url(url, image=True)
    key = cache_key(url) + "-image"
    saved = await read_cache(key, 30 * 86400)
    image_file = CACHE_DIR / f"{key}.bin"
    if saved and re.match(r"^image/(jpeg|png|webp|gif)(?:;|$)", saved.get("type", ""), re.I):
        try:
            return await asyncio.to_thread(image_file.read_bytes), saved["type"]
        except OSError:
            pass
    raw, content_type = await fetch_limited(url, allowed_hosts={"st.europharma.kz"}, client=client)
    if content_type.startswith("application/octet-stream") and raw.startswith(b"\xff\xd8\xff"):
        content_type = "image/jpeg"
    if not re.match(r"^image/(jpeg|png|webp|gif)(?:;|$)", content_type, re.I):
        raise IntegrationError("Источник не вернул изображение упаковки.")
    try:
        await asyncio.to_thread(CACHE_DIR.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(image_file.write_bytes, raw)
        await write_cache(key, {"type": content_type})
    except OSError:
        pass
    return raw, content_type
