"""Общие ограничения HTTP: размер, время, отмена и число запросов."""

import asyncio
import json
import time
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, Field, StrictStr, ValidationError


class IntegrationError(Exception):
    def __init__(self, message, status=502, code="UPSTREAM_ERROR"):
        super().__init__(message)
        self.status = status
        self.code = code


class SourceQuery(BaseModel):
    """Сначала проверяем форму URL через Pydantic, затем — разрешённый источник."""
    url: StrictStr = Field(min_length=1, max_length=2048)


def source_query(params):
    try:
        return SourceQuery.model_validate(dict(params)).url
    except ValidationError:
        raise IntegrationError("Этот источник не поддерживается.", 400, "INVALID_SOURCE") from None


class RateLimit:
    """Счётчики живут в памяти процесса и удаляются через минуту."""

    def __init__(self, limit):
        self.limit = limit
        self.entries = {}

    def allow(self, identity):
        now = time.monotonic()
        self.entries = {key: value for key, value in self.entries.items()
                        if now - value[0] < 60}
        start, count = self.entries.get(identity, (now, 0))
        if count >= self.limit or (identity not in self.entries and len(self.entries) >= 2000):
            return False
        self.entries[identity] = (start, count + 1)
        return True


def check_origin(request):
    # Origin берём из браузерного заголовка, адрес назначения — из самого запроса.
    origin = request.headers.get("origin")
    destination = f"{request.url.scheme}://{request.url.netloc}"
    if origin and origin != destination:
        raise IntegrationError("Недопустимый источник запроса.", 403, "INVALID_ORIGIN")


async def read_json(request, maximum):
    """Считаем байты до декодирования, в том числе при chunked-запросе."""
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise IntegrationError("Ожидается JSON.", 415, "INVALID_REQUEST")
    chunks = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > maximum:
            raise IntegrationError("Сообщение слишком длинное.", 413, "BODY_TOO_LARGE")
        chunks.append(chunk)
    try:
        return json.loads(b"".join(chunks))
    except (ValueError, UnicodeError):
        raise IntegrationError("Некорректный JSON.", 400, "INVALID_REQUEST") from None


async def fetch_limited(url, *, maximum=5 * 1024 * 1024, timeout=18,
                        method="GET", headers=None, data=None, json_body=None,
                        client=None, allowed_hosts=()):
    """Редирект запрещён: проверенный хост не может перенаправить на другой."""
    parsed = urlsplit(str(url))
    if (parsed.scheme != "https" or parsed.hostname not in allowed_hosts
            or parsed.username or parsed.password or parsed.port not in (None, 443)):
        raise IntegrationError("Этот источник не поддерживается.", 400, "INVALID_SOURCE")

    async def receive(connection):
        options = {"headers": {"User-Agent": "IriyPharmacy/1.0 (educational reference)",
                               **(headers or {})}, "follow_redirects": False,
                   "timeout": timeout}
        if data is not None:
            options["data"] = data
        if json_body is not None:
            options["json"] = json_body
        async with connection.stream(method, str(url), **options) as response:
            if not 200 <= response.status_code < 300:
                # Не передаём браузеру тело ответа провайдера: там могут быть детали ключа.
                status = response.status_code
                error = IntegrationError("Источник временно недоступен. Попробуйте ещё раз.")
                error.upstream_status = status
                raise error
            try:
                length = int(response.headers.get("content-length", "0"))
            except ValueError:
                length = 0
            if length > maximum:
                raise IntegrationError("Ответ источника слишком большой.")
            chunks, size = [], 0
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > maximum:
                    raise IntegrationError("Ответ источника слишком большой.")
                chunks.append(chunk)
            return b"".join(chunks), response.headers.get("content-type", "")

    try:
        async with asyncio.timeout(timeout):
            if client is not None:
                return await receive(client)
            async with httpx.AsyncClient() as connection:
                return await receive(connection)
    except (httpx.HTTPError, TimeoutError):
        raise IntegrationError("Источник временно недоступен. Попробуйте ещё раз.") from None


async def until_disconnect(request, awaitable, timeout):
    """Закрытие вкладки отменяет и источник, и ожидающий запрос помощника."""
    work = asyncio.create_task(awaitable)

    async def watch():
        while not await request.is_disconnected():
            await asyncio.sleep(0.2)

    disconnected = asyncio.create_task(watch())
    try:
        done, _ = await asyncio.wait({work, disconnected}, timeout=timeout,
                                     return_when=asyncio.FIRST_COMPLETED)
        if work in done:
            return await work
        if disconnected in done:
            raise IntegrationError("Запрос отменён.", 499, "CANCELLED")
        raise IntegrationError("Источник не ответил вовремя. Попробуйте ещё раз.", 504, "TIMEOUT")
    finally:
        for task in (work, disconnected):
            if not task.done():
                task.cancel()
        await asyncio.gather(work, disconnected, return_exceptions=True)
