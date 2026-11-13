"""Responses API с ограниченными инструментами; переписка не сохраняется."""

import asyncio
import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, StrictStr, ValidationError

from .common import IntegrationError, fetch_limited

INSTRUCTIONS = Path(__file__).with_name("assistant_prompt.txt").read_text(encoding="utf-8")


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: StrictStr = Field(min_length=1, max_length=2200)
    productIds: Any = None


class Conversation(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=24)
    locale: Any = "ru"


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
        ids = item.productIds if item.role == "assistant" and isinstance(item.productIds, list) else []
        messages.append({"role": item.role, "content": item.content.strip(),
                         "productIds": [value for value in ids if isinstance(value, str) and len(value) < 100][:3]})
    if total > 18000 or messages[-1]["role"] != "user":
        raise IntegrationError("Начните новый разговор: этот уже слишком длинный.", 400, "CONVERSATION_LIMIT")
    locale = conversation.locale if conversation.locale in ("ru", "kk", "en") else "ru"
    return messages, locale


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


SCHEMA = {"type": "object", "additionalProperties": False, "properties": {
    "text": {"type": "string", "maxLength": 500},
    "question": {"type": "string", "maxLength": 160},
    "choices": {"type": "array", "items": {"type": "string", "maxLength": 60}, "maxItems": 4},
    "product_ids": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
    "card_purpose": {"type": "string", "enum": ["options", "information", "none"]},
    "urgency": {"type": "string", "enum": ["routine", "consult", "urgent"]},
    "note": {"type": "string", "maxLength": 160}},
    "required": ["text", "question", "choices", "product_ids", "card_purpose", "urgency", "note"]}
TOOLS = [
    {"type": "function", "name": "search_catalog", "strict": True,
     "description": "Search the actual Kazakhstan pharmacy catalogue by medicine or active ingredient. Search remedy names, not a whole complaint. Results are not recommendations.",
     "parameters": {"type": "object", "properties": {"query": {"type": "string"}},
                    "required": ["query"], "additionalProperties": False}},
    {"type": "function", "name": "read_product", "strict": True,
     "description": "Read source information and dispensing status for a real catalogue ID, including previous cards. Read before suggesting cards; a missing instruction does not mean no contraindications.",
     "parameters": {"type": "object", "properties": {"id": {"type": "string"}},
                    "required": ["id"], "additionalProperties": False}},
]


def urgent_reply(locale):
    texts = {
        "ru": "Такие симптомы могут быть опасны. Позвоните 103 или 112 сейчас и опишите диспетчеру, что произошло и какое средство было принято. Не откладывайте помощь ради поиска лекарства; следуйте указаниям диспетчера.",
        "kk": "Бұл белгілер қауіпті болуы мүмкін. Қазір 103 немесе 112 нөміріне қоңырау шалып, не болғанын және қандай дәрі қабылданғанын айтыңыз. Дәрі іздеп, көмекті кешіктірмеңіз; диспетчердің нұсқауларын орындаңыз.",
        "en": "These symptoms may be dangerous. Call 103 or 112 now and tell the dispatcher what happened and what medicine was taken. Do not delay help to look for a medicine; follow the dispatcher’s instructions.",
    }
    return {"text": texts[locale], "choices": [], "productIds": [], "purpose": "none",
            "urgency": "urgent", "note": "", "sources": [], "provider": "openai"}


async def provider_request(payload, api_key, client=None):
    try:
        raw, _ = await fetch_limited("https://api.openai.com/v1/responses", method="POST",
                                     headers={"Authorization": f"Bearer {api_key}"}, json_body=payload,
                                     allowed_hosts={"api.openai.com"}, maximum=2 * 1024 * 1024,
                                     timeout=65, client=client)
    except IntegrationError as error:
        status = getattr(error, "upstream_status", None)
        if status in (401, 403):
            raise IntegrationError("Подключение помощника требует проверки. Сообщение осталось в чате.", 503, "PROVIDER_AUTH") from None
        if status == 429:
            raise IntegrationError("Лимит помощника временно исчерпан. Попробуйте позже.", 429, "PROVIDER_LIMIT") from None
        raise IntegrationError("Помощник сейчас не ответил. Попробуйте ещё раз.", 502, "PROVIDER_UNAVAILABLE") from None
    try:
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError()
        return result
    except ValueError:
        raise IntegrationError("Не удалось прочитать ответ помощника. Попробуйте ещё раз.", 502, "INVALID_REPLY") from None


def final_reply(parsed, known, reviewed, messages, locale):
    if (not isinstance(parsed, dict) or not isinstance(parsed.get("text"), str)
            or not parsed["text"].strip() or parsed.get("urgency") not in ("routine", "consult", "urgent")):
        raise IntegrationError("Помощник вернул неполный ответ.", 502, "INVALID_REPLY")
    if parsed["urgency"] == "urgent":
        return urgent_reply(locale)
    purpose = parsed.get("card_purpose")
    if purpose not in ("options", "information", "none"):
        purpose = "none"
    previous = {value for message in messages for value in message["productIds"]}
    ids = []
    for value in parsed.get("product_ids", []) if isinstance(parsed.get("product_ids"), list) else []:
        if isinstance(value, str) and value in known and value not in ids and (value in reviewed or value in previous):
            ids.append(value)
    ids = ids[:3]
    # Неизвестный Rx, ошибка инструкции или рецептурный товар запрещают OTC-рекомендацию.
    if purpose == "options" and any(not reviewed.get(value, {}).get("checked")
                                    or reviewed.get(value, {}).get("rx") is not False
                                    or known[value].get("rx") is True for value in ids):
        purpose = "information"
    text = parsed["text"].strip()
    question = parsed.get("question", "")
    if isinstance(question, str) and question.strip() and question.strip() not in text:
        text += "\n\n" + question.strip()[:240]
    choices = parsed.get("choices") if isinstance(parsed.get("choices"), list) else []
    choices = [value[:90] for value in choices if isinstance(value, str) and value.strip()
               and not re.search(r"[?？]|^\s*\d+[).]", value)][:4]
    note = parsed.get("note", "")
    if not isinstance(note, str) or re.match(r"^(перед при[её]мом|проверьте инструкцию|уточните у фармацевта)", note.strip(), re.I):
        note = ""
    return {"text": text[:700], "choices": choices, "productIds": [] if purpose == "none" else ids,
            "purpose": purpose, "urgency": parsed["urgency"], "note": note[:160],
            "sources": [{"id": value, "url": known[value].get("sourceUrl")} for value in ids], "provider": "openai"}


async def create_assistant_reply(body, catalog, api_key, read_details, model="gpt-5-mini", client=None):
    messages, locale = validate_conversation(body)
    if not api_key:
        raise IntegrationError("Помощник пока не подключён. Попробуйте позже.", 503, "NOT_CONFIGURED")
    known = {item["id"]: item for item in catalog}
    reviewed, reads = {}, {}
    conversation = []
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
                payload = {"model": model, "store": False, "include": ["reasoning.encrypted_content"],
                           "instructions": INSTRUCTIONS + "\nЯзык ответа: " + {"ru": "русский", "kk": "казахский", "en": "английский"}[locale] + ".",
                           "input": conversation, "max_output_tokens": 3200, "tools": TOOLS,
                           "tool_choice": "none" if turn == 3 or tool_count >= 5 else "auto",
                           "parallel_tool_calls": True,
                           "text": {"format": {"type": "json_schema", "name": "iriy_reply", "strict": True, "schema": SCHEMA}}}
                if model.startswith("gpt-5"):
                    payload["reasoning"] = {"effort": "low"}
                data = await provider_request(payload, api_key, client)
                if data.get("status") == "incomplete":
                    raise IntegrationError("Ответ не успел завершиться. Попробуйте ещё раз.", 502, "INCOMPLETE_REPLY")
                output = data.get("output") if isinstance(data.get("output"), list) else []
                calls = [item for item in output if isinstance(item, dict) and item.get("type") == "function_call"]
                if calls:
                    conversation.extend(output)
                    for call in calls:
                        tool_count += 1
                        result = {"error": "Unknown tool or invalid argument"}
                        try:
                            args = json.loads(call.get("arguments", ""))
                            if tool_count > 5:
                                result = {"error": "Tool budget reached; answer using existing information"}
                            elif call.get("name") == "search_catalog" and isinstance(args.get("query"), str):
                                rows = catalog_search(catalog, args["query"][:150])
                                details = await asyncio.gather(*(read_product(row["id"]) for row in rows[:2]))
                                result = {"results": rows, "details": details}
                            elif call.get("name") == "read_product" and isinstance(args.get("id"), str):
                                result = await read_product(args["id"])
                        except Exception:
                            result = {"error": "Source information unavailable. Do not invent instructions or claim the product was checked."}
                        conversation.append({"type": "function_call_output", "call_id": call.get("call_id", ""),
                                             "output": json.dumps(result, ensure_ascii=False)})
                    continue
                content = []
                for item in output:
                    if not isinstance(item, dict) or item.get("type") != "message":
                        continue
                    parts = item.get("content")
                    if not isinstance(parts, list):
                        raise IntegrationError("Не удалось прочитать ответ помощника. Попробуйте ещё раз.",
                                               502, "INVALID_REPLY")
                    content.extend(part for part in parts if isinstance(part, dict))
                text = "".join(str(part.get("text", "")) for part in content if part.get("type") == "output_text")
                try:
                    parsed = json.loads(text)
                except ValueError:
                    raise IntegrationError("Не удалось прочитать ответ помощника. Попробуйте ещё раз.", 502, "INVALID_REPLY") from None
                return final_reply(parsed, known, reviewed, messages, locale)
        raise IntegrationError("Помощник не успел завершить поиск. Уточните запрос и попробуйте ещё раз.", 502, "TOOL_LIMIT")
    except TimeoutError:
        raise IntegrationError("Ответ не успел завершиться. Попробуйте ещё раз.", 504, "TIMEOUT") from None
    finally:
        for task in reads.values():
            if not task.done():
                task.cancel()
        await asyncio.gather(*reads.values(), return_exceptions=True)
