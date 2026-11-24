"""Совместимые API справочника: реальные данные не связаны с учебным магазином."""

import os

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from starlette.responses import JSONResponse, Response

from app.catalog import medicine_dict
from app.database import get_db
from app.models import Medicine
from app.integrations.assistant import DEFAULT_MODEL, Conversation, create_assistant_reply
from app.integrations.common import IntegrationError, RateLimit, SourceQuery, check_origin, read_json, source_query, until_disconnect
from app.integrations.contracts import AssistantReply, AssistantStatus, DirectoryStatus, MedicineDetails, PharmacyDirectory, ReferenceError
from app.integrations.pharmacies import PharmacyQuery, search_pharmacies
from app.integrations.sources import medicine_details, medicine_image

router = APIRouter(prefix="/api", tags=["Реальный справочник"])
assistant_requests = RateLimit(12)


def query_spec(model, examples):
    """Те же Pydantic-поля, которые интеграция проверяет перед обращением к источнику."""
    schema = model.model_json_schema()
    params = []
    for name, field in schema["properties"].items():
        param = {"in": "query", "name": name, "required": name in schema.get("required", []), "schema": field}
        if name in examples:
            param["example"] = examples[name]
        params.append(param)
    return {"parameters": params}


# Тело читается ограниченным потоком до разбора JSON. Встраиваем ту же модель
# в OpenAPI, чтобы Swagger отправлял обычное сообщение без изменения лимита байтов.
conversation_schema = Conversation.model_json_schema()
conversation_schema["properties"]["messages"]["items"] = conversation_schema.pop("$defs")["ChatMessage"]
conversation_body = {"requestBody": {"required": True, "content": {"application/json": {
    "schema": conversation_schema,
    "example": {"messages": [{"role": "user", "content": "Как найти аптеку на карте?"}], "locale": "ru"},
}}}}


def error_responses(*statuses):
    return {status: {"model": ReferenceError} for status in statuses}


def json_response(data, status=200, private=False):
    return JSONResponse(data, status_code=status, headers={
        "Cache-Control": "private, no-store" if private else "no-cache",
        "X-Content-Type-Options": "nosniff"})


def failure(error, private=False):
    if isinstance(error, IntegrationError):
        return json_response({"error": str(error), "code": error.code}, error.status, private)
    # Технический ответ провайдера и ключ не попадают в текст ошибки браузера.
    return json_response({"error": "Источник временно недоступен. Попробуйте ещё раз.",
                          "code": "UPSTREAM_ERROR"}, 502, private)


def catalogue(db):
    return [medicine_dict(item) for item in db.scalars(select(Medicine).order_by(Medicine.position))]


@router.get("/status", response_model=DirectoryStatus, summary="Состояние источников справочника")
def status():
    return json_response({"provider": "openstreetmap", "pricesConnected": False, "stockConnected": False})


@router.get("/pharmacies", response_model=PharmacyDirectory, summary="Найти аптеки города",
            openapi_extra=query_spec(PharmacyQuery, {"city": "Кокшетау"}),
            responses=error_responses(400, 404, 499, 502, 504))
async def pharmacies(request: Request, db=Depends(get_db)):
    try:
        params = {name: request.query_params.get(name) for name in ("city", "lat", "lon", "radius")}
        result = await until_disconnect(request, search_pharmacies(db, **params), 85)
        return json_response(result)
    except Exception as error:
        return failure(error)


@router.get("/medicine-details", response_model=MedicineDetails, summary="Сведения о лекарстве по ссылке из каталога",
            openapi_extra=query_spec(SourceQuery, {"url": "https://europharma.kz/paratsetamol-05-g-no-10-tabl"}),
            responses=error_responses(400, 404, 499, 502, 504))
async def details(request: Request, db=Depends(get_db)):
    try:
        result = await until_disconnect(request,
                                        medicine_details(source_query(request.query_params), catalogue(db)), 20)
        return json_response(result)
    except Exception as error:
        return failure(error)


@router.get("/image", response_class=Response, summary="Изображение упаковки по ссылке из каталога",
            openapi_extra=query_spec(SourceQuery, {"url": "https://st.europharma.kz/cache/product/4126/x800_3190.jpeg"}),
            responses={200: {"content": {f"image/{kind}": {"schema": {"type": "string", "format": "binary"}}
                                         for kind in ("jpeg", "png", "webp", "gif")}},
                       **error_responses(400, 499, 502, 504)})
async def image(request: Request):
    try:
        raw, content_type = await until_disconnect(request, medicine_image(source_query(request.query_params)), 20)
        return Response(raw, media_type=content_type, headers={
            "Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff"})
    except Exception as error:
        return failure(error)


@router.get("/assistant", response_model=AssistantStatus, summary="Состояние подключения ассистента")
def assistant_status():
    return json_response({"enabled": bool(os.getenv("OPENROUTER_API_KEY"))}, private=True)


@router.post("/assistant", response_model=AssistantReply, summary="Отправить вопрос ассистенту",
             openapi_extra=conversation_body, responses=error_responses(400, 403, 413, 415, 429, 499, 502, 503, 504))
async def assistant(request: Request, db=Depends(get_db)):
    try:
        check_origin(request)
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            raise IntegrationError("Ожидается JSON.", 415, "INVALID_REQUEST")
        identity = request.client.host if request.client else "local"
        if not assistant_requests.allow(identity):
            raise IntegrationError("Слишком много сообщений. Подождите минуту.", 429, "RATE_LIMIT")
        body = await read_json(request, 26000)
        items = catalogue(db)

        async def read_details(item):
            return await medicine_details(item.get("sourceUrl"), items)

        reply = create_assistant_reply(body, items, os.getenv("OPENROUTER_API_KEY"), read_details,
                                       model=os.getenv("OPENROUTER_MODEL") or DEFAULT_MODEL)
        return json_response(await until_disconnect(request, reply, 75), private=True)
    except Exception as error:
        return failure(error, private=True)
