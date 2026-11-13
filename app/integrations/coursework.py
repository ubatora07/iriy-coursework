"""Пароль защищает HTTP-скачивание; приватный файл никогда не отдаётся статикой."""

import asyncio
import base64
import hashlib
import hmac
import json
from pathlib import Path
from urllib.parse import quote

from starlette.responses import JSONResponse, Response
from pydantic import BaseModel, Field, StrictStr, ValidationError

from app.config import BASE_DIR
from .common import IntegrationError, RateLimit, check_origin, read_json

DOCUMENT_FILE = Path(BASE_DIR) / "private_data" / "coursework.json"
attempts = RateLimit(6)
HEADERS = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff", "Vary": "Origin"}


class DownloadInput(BaseModel):
    # Пробелы пароля сохраняются. При неверной форме ответа не раскрываем введённое значение.
    password: StrictStr = Field(min_length=1, max_length=128)


def fail(code, status):
    return JSONResponse({"code": code}, status_code=status, headers=HEADERS)


async def coursework_download(request, document_file=None):
    if request.method != "POST":
        return Response(status_code=405, headers={**HEADERS, "Allow": "POST"})
    try:
        check_origin(request)
    except IntegrationError:
        return fail("INVALID_ORIGIN", 403)
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        return fail("INVALID_REQUEST", 415)
    try:
        if int(request.headers.get("content-length", "0")) > 1024:
            return fail("INVALID_REQUEST", 413)
    except ValueError:
        return fail("INVALID_REQUEST", 400)
    identity = request.client.host if request.client else "local"
    if not attempts.allow(identity):
        return fail("TOO_MANY_ATTEMPTS", 429)
    try:
        body = await read_json(request, 1024)
        password = DownloadInput.model_validate(body).password
    except ValidationError:
        return fail("WRONG_PASSWORD", 401)
    except IntegrationError as error:
        return fail("INVALID_REQUEST", error.status)
    try:
        source = Path(document_file) if document_file is not None else DOCUMENT_FILE
        document = json.loads(await asyncio.to_thread(source.read_text, encoding="utf-8-sig"))
        # Сравниваем проверочное значение постоянным по времени способом.
        derived = await asyncio.to_thread(hashlib.pbkdf2_hmac, "sha256", password.encode(),
                                          document["salt"].encode(), document["iterations"], 32)
        expected = bytes.fromhex(document["verifier"])
        if not hmac.compare_digest(derived, expected):
            return fail("WRONG_PASSWORD", 401)
        raw = base64.b64decode(document["base64"], validate=True)
        filename = quote(document["filename"], safe="")
        headers = {**HEADERS, "Content-Disposition": "attachment; filename=\"coursework-krasko-pavel.docx\"; filename*=UTF-8''" + filename}
        return Response(raw, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document", headers=headers)
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        return fail("DOWNLOAD_UNAVAILABLE", 503)
