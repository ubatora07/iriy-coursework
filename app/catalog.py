"""Чтение реального справочника из SQLite. Учебные цены здесь не используются."""
import re
from math import ceil

from fastapi import HTTPException
from sqlalchemy import select

from .models import Medicine
from .product_descriptions import public_medicine_record

LETTER = r"[^\W\d_]"
TOPICS = [
    (rf"насм(?:о(?:р{LETTER}*)?)?|сопл{LETTER}*|ринит{LETTER}*|заложенн{LETTER}*(?: нос{LETTER}*)?|заложен{LETTER}* нос{LETTER}*|нос{LETTER}* заложен{LETTER}*|не дышит нос|течет (?:из )?нос{LETTER}*|runny nose|blocked nose|stuffy nose|nasal congestion|rhinitis|мұрыннан су ағу|мұрын(?:ның)? бітел{LETTER}*|мұрным бітел{LETTER}*", ["europharma-2459", "europharma-2470", "europharma-329"]),
    (rf"головн{LETTER}* бол{LETTER}*|болит голова|голова болит|бол{LETTER}* в голове|headache|head hurts|басым ауырады|бас ауыруы|бас ауруы", ["europharma-4126", "europharma-10204"]),
    (rf"температур{LETTER}*|жаропонижающ{LETTER}*|fever|high temperature|temperature|дене қызуы|қызу", ["europharma-4126", "europharma-10204"]),
    (rf"аллер{LETTER}*|поллиноз{LETTER}*|антигистамин{LETTER}*|allergy|allergies|antihistamine", ["europharma-5210"]),
    (rf"болит горло|горло болит|бол{LETTER}* в горле|першит(?: в горле)?|першени{LETTER}*|горло|sore throat|throat pain|тамағым ауырады|тамақ(?:тың)? ауыруы|тамақ ауруы", ["europharma-7990"]),
    (rf"кашель|кашл{LETTER}*|муколитик{LETTER}*|cough|coughing|жөтел{LETTER}*", ["europharma-2331"]),
    (rf"простуд{LETTER}*|common cold|cold|суық тию", ["europharma-2459", "europharma-2470", "europharma-329", "europharma-4126", "europharma-10204", "europharma-7990"]),
]
FILLER = set("у меня мне нам нас я мы есть от для при средство средства лекарство лекарства препарат препараты что можно поможет нужно найти пожалуйста и или i have a my am please find for medicine remedy with the and or мен менде маған дәрі дәрілер үшін".split())


def normalize(value):
    return re.sub(r"[^\w]+|_", " ", str(value).casefold().replace("ё", "е")).strip()


def keyword_intent(query):
    ids, spans = set(), []
    for pattern, products in TOPICS:
        for found in re.finditer(r"(?:^|\s)(?:" + pattern + r")(?=\s|$)", query):
            if re.search(r"(?:^|\s)(?:нет|без|не|no|without|not)$", query[:found.start()].rstrip()):
                continue
            ids.update(products)
            spans.append(found.span())
    rest = "".join(" " if any(start <= index < end for start, end in spans) else char for index, char in enumerate(query))
    return ids, [token for token in rest.split() if token not in FILLER]


def medicine_dict(medicine):
    return public_medicine_record(medicine.data)


def get_medicine(db, identifier):
    row = db.get(Medicine, identifier)
    if not row:
        raise HTTPException(404, "Средство не найдено в справочнике")
    return row


def search_medicines(db, q="", category="all", page=1, page_size=24, prescription="all",
                     photos_only=False, favorite_ids=None, sort="source"):
    # Проверяемые исходные записи остаются в SQLite; браузер получает только свою страницу.
    statement = select(Medicine).order_by(Medicine.position)
    if category != "all":
        statement = statement.where(Medicine.category == category)
    if favorite_ids is not None:
        statement = statement.where(Medicine.id.in_(favorite_ids))
    query = normalize(q)
    tokens = query.split()
    keyword_ids, remaining = keyword_intent(query)
    results = []
    for medicine in db.scalars(statement):
        item = medicine_dict(medicine)
        if prescription == "rx" and item.get("rx") is not True:
            continue
        if prescription == "otc" and item.get("rx") is not False:
            continue
        if photos_only and not item.get("imageUrl"):
            continue
        text = normalize(" ".join(str(item.get(field) or "") for field in ("name", "subtitle", "ingredient", "manufacturer")))
        matches_name = all(token in text for token in tokens)
        matches_topic = item["id"] in keyword_ids and item.get("rx") is not True and all(token in text for token in remaining)
        if tokens and not (matches_name or matches_topic):
            continue
        results.append(item)
    if sort == "name":
        results.sort(key=lambda item: [(0, int(part)) if part.isdigit() else (1, part) for part in re.split(r"(\d+)", item["name"].casefold())])
    total = len(results)
    pages = max(1, ceil(total / page_size))
    page = min(page, pages)
    start = (page - 1) * page_size
    return {"items": results[start:start + page_size], "total": total, "page": page,
            "page_size": page_size, "pages": pages}
