"""Совместимые API справочника: реальные данные не связаны с учебным магазином."""

import os

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from starlette.responses import JSONResponse, Response

from app.catalog import medicine_dict
from app.database import get_db
from app.models import Medicine
from app.integrations.assistant import create_assistant_reply
from app.integrations.common import IntegrationError, RateLimit, check_origin, read_json, source_query, until_disconnect
from app.integrations.coursework import coursework_download
from app.integrations.pharmacies import search_pharmacies
from app.integrations.sources import medicine_details, medicine_image

router = APIRouter(prefix="/api", tags=["Реальный справочник"])
assistant_requests = RateLimit(12)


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


@router.get("/status")
def status():
    return json_response({"provider": "openstreetmap", "pricesConnected": False, "stockConnected": False})


@router.get("/pharmacies")
async def pharmacies(request: Request, db=Depends(get_db)):
    try:
        params = {name: request.query_params.get(name) for name in ("city", "lat", "lon", "radius")}
        result = await until_disconnect(request, search_pharmacies(db, **params), 85)
        return json_response(result)
    except Exception as error:
        return failure(error)


@router.get("/medicine-details")
async def details(request: Request, db=Depends(get_db)):
    try:
        result = await until_disconnect(request,
                                        medicine_details(source_query(request.query_params), catalogue(db)), 20)
        return json_response(result)
    except Exception as error:
        return failure(error)


@router.get("/image")
async def image(request: Request):
    try:
        raw, content_type = await until_disconnect(request, medicine_image(source_query(request.query_params)), 20)
        return Response(raw, media_type=content_type, headers={
            "Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff"})
    except Exception as error:
        return failure(error)


@router.get("/assistant")
def assistant_status():
    return json_response({"enabled": bool(os.getenv("OPENAI_API_KEY")), "provider": "openai"}, private=True)


@router.post("/assistant")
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

        reply = create_assistant_reply(body, items, os.getenv("OPENAI_API_KEY"), read_details,
                                       model=os.getenv("OPENAI_MODEL") or "gpt-5-mini")
        return json_response(await until_disconnect(request, reply, 75), private=True)
    except Exception as error:
        return failure(error, private=True)


@router.post("/coursework")
@router.api_route("/coursework", methods=["GET", "HEAD", "PUT", "PATCH", "DELETE", "OPTIONS"], include_in_schema=False)
async def coursework(request: Request):
    return await coursework_download(request)
