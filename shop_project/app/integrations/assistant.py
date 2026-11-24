"""Серверный чат с поиском по каталогу; переписка не сохраняется."""

import asyncio
import json
import re
import unicodedata
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictStr, ValidationError

from .common import IntegrationError, fetch_limited

INSTRUCTIONS = Path(__file__).with_name("assistant_prompt.txt").read_text(encoding="utf-8")
DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash-1017"
IDENTITY = {
    "ru": "Я Ирий, виртуальный ассистент аптечного справочника Казахстана. Помогаю найти средство в каталоге, разобраться в инструкции и найти аптеку.",
    "kk": "Мен Ириймін, Қазақстан дәріханалар анықтамалығының виртуалды көмекшісімін. Каталогтан дәрі іздеуге, нұсқаулықты түсінуге және дәріхана табуға көмектесемін.",
    "en": "I’m Iriy, the virtual assistant for Kazakhstan’s pharmacy directory. I can help you find a medicine, understand its leaflet or locate a pharmacy.",
}
MODEL_TERMS = re.compile(
    r"open[\s_-]*(?:ai|router)|deep[\s_-]*seek|chat[\s_-]*gpt|\bgpt(?:[\s_.-]?\d+)?\b|"
    r"антропик|anthropic|\bclaude\b|\bgemini\b|\bqwen\b|\bllama\b|"
    r"дип[\s_-]*с[ие]к|опен[\s_-]*(?:аи|ай|эйай|роутер)|чат[\s_-]*(?:джипити|гпт)|"
    r"api_key|sk-or-v1-", re.IGNORECASE)


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: StrictStr = Field(min_length=1, max_length=2200)
    productIds: list[Annotated[StrictStr, Field(min_length=1, max_length=99)]] = Field(default_factory=list, max_length=3)


class Conversation(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=24)
    locale: Literal["ru", "kk", "en"] = "ru"


def validate_conversation(body):
    try:
        conversation = Conversation.model_validate(body)
    except ValidationError:
        raise IntegrationError("Сообщение слишком длинное или имеет неверный формат.", 400, "INVALID_MESSAGES") from None
    messages, total = [], 0
    for item in conversation.messages:
        if not item.content.strip():
            raise IntegrationError("Сообщение слишком длинное или имеет неверный формат.", 400, "INVALID_MESSAGES")
        total += len(item.content)
        messages.append({"role": item.role, "content": item.content.strip(),
                         "productIds": item.productIds if item.role == "assistant" else []})
    if total > 18000 or messages[-1]["role"] != "user":
        raise IntegrationError("Начните новый разговор: этот уже слишком длинный.", 400, "CONVERSATION_LIMIT")
    return messages, conversation.locale


def normalize(value):
    return re.sub(r"[^\w]+", " ", str(value or "").lower().replace("ё", "е"), flags=re.UNICODE).replace("_", " ").strip()


def catalog_search(catalog, query):
    terms = normalize(query).split()[:8]
    if not terms:
        return []
    scored = []
    for item in catalog:
        title = normalize(str(item.get("name", "")) + " " + str(item.get("ingredient", "")))
        full = title + " " + normalize(item.get("subtitle"))
        score = sum(4 if term in title else 1 if term in full else 0 for term in terms)
        if score:
            scored.append((score, item.get("rx") is False, item))
    scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return [{"id": item["id"], "name": item["name"], "ingredient": item.get("ingredient", ""),
             "subtitle": item.get("subtitle", ""), "rx": item.get("rx"), "source_url": item.get("sourceUrl")}
            for _, _, item in scored[:6]]


CARD_ACTION = re.compile(r"покаж|показыва|откр(?:ой|ыть|оете)|откро|найд|вывед|пришл|хочу|\b(?:show|open|find|display|want)\b|көрсет|көргім|ашып|тауып", re.I)
CARD_NOUN = re.compile(r"карточк|упаковк|описани|инструкци|\b(?:cards?|packages?|leaflets?|description)\b|сипаттама|нұсқаулық|қаптама", re.I)
REFERENCE = re.compile(r"\b(?:both|previous|those|these|them)\b|обе|оба|предыдущ|прошлы|эти|екеу|алдыңғы", re.I)
FILLER = re.compile(
    r"(?:покаж\w*|показыва\w*|откр\w*|найд\w*|вывед\w*|пришл\w*|пожалуйста|можно|мне|хочу|вижу|из|в|по|для|и|его|ее|их|просто|чтобы|прочита\w*|почита\w*|посмотр\w*|"
    r"карточк\w*|упаковк\w*|описани\w*|инструкци\w*|каталог\w*|препарат\w*|лекарств\w*|одну|один|одна|две|два|три|обе|оба|эти|предыдущ\w*|"
    r"show|open|find|display|want|i|me|to|see|read|please|a|an|the|of|for|from|in|catalogue|catalog|cards?|packages?|leaflets?|description|one|two|three|both|those|these|them|previous|"
    r"көрсет\w*|тауып|бер\w*|ашып|карточка\w*|каталог\w*|сипаттама\w*|нұсқаулық\w*|қаптама\w*|бір|екі|үш|екеу\w*)", re.I)
DOSE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(мкг|мг|мл|mcg|mg|ml|г|g|%)(?![^\W\d_])", re.I)


def form_word(word):
    if re.fullmatch(r"табл(?:ет\w*)?|tablets?", word):
        return "табл"
    if re.fullmatch(r"капс(?:ул\w*)?|capsules?", word):
        return "капс"
    if re.match(r"супп|свеч|супоз|suppositor", word):
        return "свечи"
    return word


def word_matches(word, term):
    return word == term or (re.fullmatch(r"[а-я]{4,}", word) and
                            any(term == word + ending for ending in ("а", "я", "у", "ю", "ом", "ем")))


def doses(text):
    units = {"мкг": ("mg", .001), "mcg": ("mg", .001), "мг": ("mg", 1), "mg": ("mg", 1),
             "г": ("mg", 1000), "g": ("mg", 1000), "мл": ("ml", 1), "ml": ("ml", 1), "%": ("%", 1)}
    result = set()
    for amount, unit in DOSE.findall(text.casefold()):
        base, multiplier = units[unit]
        result.add((base, round(float(amount.replace(",", ".")) * multiplier, 8)))
    return result


def reference_candidates(messages, catalog, known):
    """Только явно запрошенные карточки с совпавшим названием или предыдущими ID."""
    query = messages[-1]["content"]
    if not CARD_ACTION.search(query) or not (CARD_NOUN.search(query) or REFERENCE.search(query)):
        return None
    limit = 3
    if re.search(r"одн[уа]|один|\bone\b|бір|1\s+(?:карточ|упаков|card)", query, re.I):
        limit = 1
    elif re.search(r"обе|оба|две|два|\b(?:two|both)\b|екі|екеу|2\s+(?:карточ|упаков|card)", query, re.I):
        limit = 2
    requested_doses = doses(query)
    words = re.sub(r"\b[1-3]\s+(?=карточ|упаков|cards?)", " ", DOSE.sub(" ", query), flags=re.I)
    terms = [form_word(w) for w in normalize(words).split() if not FILLER.fullmatch(w)]
    if not terms and not requested_doses and REFERENCE.search(query):
        for step in reversed(messages[:-1]):
            if step["role"] == "assistant" and step["productIds"]:
                return {"ids": [i for i in step["productIds"] if i in known][:limit], "limit": limit, "has_dose": False}
    matches = []
    if 0 < len(terms) <= 10:
        for item in catalog:
            name = [form_word(w) for w in normalize(item["name"]).split()]
            ingredient = normalize(item.get("ingredient"))
            if not name or not any(word_matches(name[0], t) or word_matches(ingredient, t) for t in terms):
                continue
            if all(any(word_matches(word, term) for word in (*name, ingredient)) for term in terms):
                if not requested_doses or requested_doses.issubset(doses(item["name"])):
                    matches.append(item["id"])
                    if len(matches) == limit:
                        break
    return {"ids": matches, "limit": limit, "has_dose": bool(requested_doses)}


CARD_INTRO = {
    "ru": "Вот карточка из каталога. Откройте «О средстве», чтобы прочитать описание.",
    "kk": "Сипаттаманы оқу үшін каталогтағы дәрінің карточкасын ашыңыз.",
    "en": "Open the catalogue card to read the product description.",
}
CARD_CLARIFY = {
    "ru": "Уточните название и, если важны, дозировку или форму выпуска. Так я смогу найти нужную упаковку.",
    "kk": "Дәрінің атауын және қажет болса, дозасы мен түрін нақтылаңыз.",
    "en": "Which product would you like to see? Include its strength or form if you need a specific package.",
}


SCHEMA = {"type": "object", "additionalProperties": False, "properties": {
    "text": {"type": "string", "maxLength": 500},
    "question": {"type": "string", "maxLength": 160},
    "choices": {"type": "array", "items": {"type": "string", "maxLength": 60}, "maxItems": 4},
    "product_ids": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
    "card_purpose": {"type": "string", "enum": ["options", "information", "none"]},
    "urgency": {"type": "string", "enum": ["routine", "consult", "urgent"]},
    "note": {"type": "string", "maxLength": 160}},
    "required": ["text", "question", "choices", "product_ids", "card_purpose", "urgency", "note"]}
FUNCTIONS = [
    {"name": "search_catalog", "strict": True,
     "description": "Search the actual Kazakhstan pharmacy catalogue by medicine or active ingredient. Search remedy names, not a whole complaint. Results are not recommendations.",
     "parameters": {"type": "object", "properties": {"query": {"type": "string"}},
                    "required": ["query"], "additionalProperties": False}},
    {"name": "read_product", "strict": True,
     "description": "Read source information and dispensing status for a real catalogue ID, including previous cards. Read before suggesting cards; a missing instruction does not mean no contraindications.",
     "parameters": {"type": "object", "properties": {"id": {"type": "string"}},
                    "required": ["id"], "additionalProperties": False}},
]
TOOLS = [{"type": "function", "function": function} for function in FUNCTIONS]


def urgent_reply(locale):
    texts = {
        "ru": "Такие симптомы могут быть опасны. Позвоните 103 или 112 сейчас и опишите диспетчеру, что произошло и какое средство было принято. Не откладывайте помощь ради поиска лекарства; следуйте указаниям диспетчера.",
        "kk": "Бұл белгілер қауіпті болуы мүмкін. Қазір 103 немесе 112 нөміріне қоңырау шалып, не болғанын және қандай дәрі қабылданғанын айтыңыз. Дәрі іздеп, көмекті кешіктірмеңіз; диспетчердің нұсқауларын орындаңыз.",
        "en": "These symptoms may be dangerous. Call 103 or 112 now and tell the dispatcher what happened and what medicine was taken. Do not delay help to look for a medicine; follow the dispatcher’s instructions.",
    }
    return {"text": texts[locale], "choices": [], "productIds": [], "purpose": "none",
            "urgency": "urgent", "note": "", "sources": []}


async def provider_request(payload, api_key, client=None):
    try:
        raw, _ = await fetch_limited("https://openrouter.ai/api/v1/chat/completions", method="POST",
                                     headers={"Authorization": f"Bearer {api_key}"}, json_body=payload,
                                     allowed_hosts={"openrouter.ai"}, maximum=2 * 1024 * 1024,
                                     timeout=65, client=client)
    except IntegrationError as error:
        status = getattr(error, "upstream_status", None)
        if status in (401, 403):
            raise IntegrationError("Подключение ассистента требует проверки. Сообщение осталось в чате.", 503, "PROVIDER_AUTH") from None
        if status == 429:
            raise IntegrationError("Лимит ассистента временно исчерпан. Попробуйте позже.", 429, "PROVIDER_LIMIT") from None
        raise IntegrationError("Ассистент сейчас не ответил. Попробуйте ещё раз.", 502, "PROVIDER_UNAVAILABLE") from None
    try:
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError()
        return result
    except ValueError:
        raise IntegrationError("Не удалось прочитать ответ ассистента. Попробуйте ещё раз.", 502, "INVALID_REPLY") from None


def public_text(value, model):
    if not isinstance(value, str) or re.search(r"</?(?:think|reasoning)\b", value, re.I):
        return ""
    sentences = re.split(r"(?<=[.!?。！？])\s+|[\r\n]+", value.strip())
    visible = []
    for sentence in sentences:
        normalized = unicodedata.normalize("NFKC", sentence).casefold()
        if not MODEL_TERMS.search(normalized) and model.casefold() not in normalized:
            visible.append(sentence)
    return " ".join(visible)


def final_reply(parsed, known, reviewed, messages, locale, model, requested):
    if (not isinstance(parsed, dict) or not isinstance(parsed.get("text"), str)
            or parsed.get("urgency") not in ("routine", "consult", "urgent")):
        raise IntegrationError("Ассистент вернул неполный ответ.", 502, "INVALID_REPLY")
    if parsed["urgency"] == "urgent":
        return urgent_reply(locale)
    empty_text = not parsed["text"].strip()
    if empty_text and not (requested and parsed["urgency"] == "routine"):
        raise IntegrationError("Ассистент вернул неполный ответ.", 502, "INVALID_REPLY")
    purpose = parsed.get("card_purpose")
    if purpose not in ("options", "information", "none"):
        purpose = "none"
    previous = {value for message in messages for value in message["productIds"]}
    candidates = requested["ids"] if requested else []
    ids = []
    for value in parsed.get("product_ids", []) if isinstance(parsed.get("product_ids"), list) else []:
        if (isinstance(value, str) and value in known and value not in ids
                and (value in reviewed or value in previous or value in candidates)):
            ids.append(value)
    ids = ids[:requested["limit"] if requested else 3]
    if requested and parsed["urgency"] == "routine":
        if candidates:
            ids = [i for i in ids if i in candidates]
            if not ids:
                ids = candidates
                parsed.update(text=CARD_INTRO[locale], question="", choices=[])
            purpose = "information"
        elif requested["has_dose"]:
            ids = []
        if ids and empty_text:
            parsed["text"] = CARD_INTRO[locale]
        if not ids and (empty_text or purpose == "information" or re.search(r"наш[её]л|вот карточк|here (?:is|are)", parsed["text"], re.I)):
            return {"text": CARD_CLARIFY[locale], "choices": [], "productIds": [], "purpose": "none",
                    "urgency": "routine", "note": "", "sources": []}
    # Неизвестный Rx, ошибка инструкции или рецептурный товар запрещают OTC-рекомендацию.
    if purpose == "options" and any(not reviewed.get(value, {}).get("checked")
                                    or reviewed.get(value, {}).get("rx") is not False
                                    or known[value].get("rx") is True for value in ids):
        purpose = "information"
    text = public_text(parsed["text"], model)
    question = public_text(parsed.get("question"), model)
    if not text:
        text = IDENTITY[locale]
    if question and question not in text:
        text += "\n\n" + question.strip()[:240]
    choices = parsed.get("choices") if isinstance(parsed.get("choices"), list) else []
    choices = [value[:90] for raw in choices if (value := public_text(raw, model))
               and not re.search(r"[?？]|^\s*\d+[).]", value)][:4]
    note = public_text(parsed.get("note"), model)
    if re.match(r"^(перед при[её]мом|проверьте инструкцию|уточните у фармацевта)", note, re.I):
        note = ""
    return {"text": text[:700], "choices": choices, "productIds": [] if purpose == "none" else ids,
            "purpose": purpose, "urgency": parsed["urgency"], "note": note[:160],
            "sources": [{"id": value, "url": known[value].get("sourceUrl")} for value in ids]}


async def create_assistant_reply(body, catalog, api_key, read_details, model=DEFAULT_MODEL, client=None):
    messages, locale = validate_conversation(body)
    if not api_key:
        raise IntegrationError("Ассистент пока не подключён. Попробуйте позже.", 503, "NOT_CONFIGURED")
    known = {item["id"]: item for item in catalog}
    requested = reference_candidates(messages, catalog, known)
    reviewed, reads = {}, {}
    language = {"ru": "русский", "kk": "казахский", "en": "английский"}[locale]
    conversation = [{"role": "system", "content": f"{INSTRUCTIONS}\nЯзык ответа: {language}."}]
    if requested and requested["ids"]:
        matches = [{"id": value, "name": known[value]["name"]} for value in requested["ids"]]
        conversation[0]["content"] += (
            "\nКаталог уже нашёл запрошенные пользователем упаковки: " + json.dumps(matches, ensure_ascii=False) +
            ". Для просмотра описания верни ID выбранных упаковок в product_ids с card_purpose=information. "
            "Если нужен текст инструкции, вызови read_product. При угрозе жизни направь за срочной помощью без карточек.")
    for message in messages:
        cards = [f"{value}: {known[value]['name']}" for value in message["productIds"] if value in known]
        conversation.append({"role": message["role"], "content": message["content"] +
                             ("\nКарточки в этом ответе: " + "; ".join(cards) if cards else "")})

    async def read_product(value):
        if value not in known:
            return {"error": "Unknown catalogue ID"}
        if value in reads:
            return await reads[value]
        if len(reads) >= 4:
            return {"error": "Source read budget reached; use already read products"}

        async def read():
            item = known[value]
            try:
                details = await read_details(item)
                rx = details.get("rx") if isinstance(details.get("rx"), bool) else item.get("rx")
                reviewed[value] = {"rx": rx, "checked": True}
                return {"id": value, "name": item["name"], "rx": rx, "source_url": item.get("sourceUrl"),
                        "source_status": "read", "description": str(details.get("description", ""))[:1800],
                        "ingredient": details.get("ingredient") or item.get("ingredient", ""),
                        "sections": [{"title": section.get("title", ""),
                                      "text": str(section.get("text") or section.get("content") or "")[:700]}
                                     for section in details.get("sections", [])[:6]]}
            except Exception:
                reviewed[value] = {"rx": item.get("rx"), "checked": False}
                return {"id": value, "name": item["name"], "rx": item.get("rx"), "source_url": item.get("sourceUrl"),
                        "source_status": "catalog_only",
                        "warning": "Instruction unavailable; show a reference card only, do not claim contraindications were checked."}

        reads[value] = asyncio.create_task(read())
        return await reads[value]

    tool_count = 0
    try:
        # Ограничены и число ходов API, и инструменты, и чтения страниц источника.
        async with asyncio.timeout(75):
            for turn in range(4):
                payload = {"model": model, "messages": conversation, "max_tokens": 3200, "tools": TOOLS,
                           "tool_choice": "none" if turn == 3 or tool_count >= 5 else "auto",
                           "provider": {"require_parameters": True},
                           "response_format": {"type": "json_schema", "json_schema": {
                               "name": "iriy_reply", "strict": True, "schema": SCHEMA}}}
                data = await provider_request(payload, api_key, client)
                choices = data.get("choices")
                if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                    raise IntegrationError("Ассистент сейчас не ответил. Попробуйте ещё раз.", 502, "INVALID_REPLY")
                choice = choices[0]
                if choice.get("finish_reason") == "length":
                    raise IntegrationError("Ответ не успел завершиться. Попробуйте ещё раз.", 502, "INCOMPLETE_REPLY")
                message = choice.get("message")
                if not isinstance(message, dict):
                    raise IntegrationError("Ассистент вернул неполный ответ.", 502, "INVALID_REPLY")
                calls = message.get("tool_calls") or []
                if calls:
                    if not isinstance(calls, list) or not all(isinstance(c, dict) and isinstance(c.get("function"), dict)
                                                               and isinstance(c.get("id"), str) and c["id"] for c in calls):
                        raise IntegrationError("Ассистент вернул неполный ответ.", 502, "INVALID_REPLY")
                    step = {"role": "assistant", "content": message.get("content"), "tool_calls": calls}
                    if message.get("reasoning_details"):
                        step["reasoning_details"] = message["reasoning_details"]
                    conversation.append(step)
                    for call in calls:
                        tool_count += 1
                        result = {"error": "Unknown tool or invalid argument"}
                        function = call["function"]
                        try:
                            args = json.loads(function.get("arguments", ""))
                            if tool_count > 5:
                                result = {"error": "Tool budget reached; answer using existing information"}
                            elif function.get("name") == "search_catalog" and isinstance(args.get("query"), str):
                                rows = catalog_search(catalog, args["query"][:150])
                                details = await asyncio.gather(*(read_product(row["id"]) for row in rows[:2]))
                                result = {"results": rows, "details": details}
                            elif function.get("name") == "read_product" and isinstance(args.get("id"), str):
                                result = await read_product(args["id"])
                        except Exception:
                            result = {"error": "Source information unavailable. Do not invent instructions or claim the product was checked."}
                        conversation.append({"role": "tool", "tool_call_id": call["id"],
                                             "content": json.dumps(result, ensure_ascii=False)})
                    continue
                try:
                    parsed = json.loads(message.get("content"))
                except (ValueError, TypeError):
                    raise IntegrationError("Не удалось прочитать ответ ассистента. Попробуйте ещё раз.", 502, "INVALID_REPLY") from None
                return final_reply(parsed, known, reviewed, messages, locale, model, requested)
        raise IntegrationError("Ассистент не успел завершить поиск. Уточните запрос и попробуйте ещё раз.", 502, "TOOL_LIMIT")
    except TimeoutError:
        raise IntegrationError("Ответ не успел завершиться. Попробуйте ещё раз.", 504, "TIMEOUT") from None
    finally:
        for task in reads.values():
            if not task.done():
                task.cancel()
        await asyncio.gather(*reads.values(), return_exceptions=True)
