"""Синтетические проверки: ни OpenAI, ни медицинские источники не вызываются."""

import asyncio
import base64
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.requests import Request

from app.database import Base, get_db
from app.models import Medicine, Pharmacy
from app.integrations import assistant, coursework, pharmacies, sources
from app.integrations.common import IntegrationError, RateLimit, fetch_limited, read_json, until_disconnect
from app.routers import reference

PRODUCTS = [
    {"id": "known-a", "name": "Пример A", "ingredient": "вещество", "rx": False,
     "sourceUrl": "https://europharma.kz/a", "category": "other"},
    {"id": "known-b", "name": "Пример B", "ingredient": "вещество", "rx": None,
     "sourceUrl": "https://europharma.kz/b", "category": "other"},
]
BODY = {"messages": [{"role": "user", "content": "Расскажи о примере"}], "locale": "ru"}
HTML = '<script type="application/ld+json">{"@type":"Drug","name":"Пример","activeIngredient":"Вещество"}</script>'


def reply(ids=None, purpose="information", urgency="routine"):
    return {"text": "Справочная информация.", "question": "", "choices": [], "product_ids": ids or [],
            "card_purpose": purpose, "urgency": urgency, "note": ""}


def final_output(value):
    return {"output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(value)}]}]}


def tool(name, arguments, identifier="call-1"):
    return {"type": "function_call", "name": name, "arguments": json.dumps(arguments), "call_id": identifier}


def request_with_chunks(chunks, headers=None):
    pending = list(chunks)

    async def receive():
        body = pending.pop(0)
        return {"type": "http.request", "body": body, "more_body": bool(pending)}

    return Request({"type": "http", "method": "POST", "scheme": "http", "path": "/",
                    "query_string": b"", "server": ("testserver", 80), "client": ("local", 1),
                    "headers": [(key.encode(), value.encode()) for key, value in
                                (headers or {"content-type": "application/json"}).items()]}, receive)


class SourcesTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.cache = patch.object(sources, "CACHE_DIR", Path(self.temporary.name))
        self.cache.start()

    async def asyncTearDown(self):
        self.cache.stop()
        self.temporary.cleanup()

    def test_source_allowlist(self):
        for value in ("http://europharma.kz/a", "https://europharma.kz.evil/a", "https://127.0.0.1/a",
                      "https://user:pass@europharma.kz/a", "https://europharma.kz:444/a", None):
            with self.subTest(value=value), self.assertRaises(IntegrationError):
                sources.source_url(value)
        self.assertEqual(sources.source_url("https://europharma.kz:443/a"), "https://europharma.kz/a")
        with self.assertRaises(IntegrationError):
            sources.source_url("https://st.europharma.kz/not-product/a.png", image=True)

    def test_rx_is_never_inferred_from_missing_or_negated_text(self):
        self.assertIsNone(sources.parse_medicine_details(HTML, PRODUCTS[0]["sourceUrl"])["rx"])
        for phrase, expected in (("Без рецепта.", False), ("По рецепту", True),
                                  ("Не отпускается без рецепта", None)):
            data = sources.parse_medicine_details(HTML + '<p><strong>Условия отпуска из аптек</strong></p><p>' + phrase + '</p>', PRODUCTS[0]["sourceUrl"])
            self.assertIs(data["rx"], expected)
        with self.assertRaises(IntegrationError):
            sources.parse_medicine_details("<h1>Не структурированные сведения</h1>", PRODUCTS[0]["sourceUrl"])

    async def test_redirect_and_size_limits(self):
        for response in (httpx.Response(302, headers={"location": "http://127.0.0.1/secret"}),
                         httpx.Response(200, content=b"large", headers={"content-length": "99999"}),
                         httpx.Response(200, content=b"large")):
            calls = []

            def handler(request):
                calls.append(str(request.url))
                return response

            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                with self.assertRaises(IntegrationError):
                    await fetch_limited("https://europharma.kz/a", maximum=3, allowed_hosts={"europharma.kz"}, client=client)
            self.assertEqual(calls, ["https://europharma.kz/a"])

    async def test_known_catalog_required_before_network_and_cache(self):
        calls = []

        def handler(request):
            calls.append(request.url)
            return httpx.Response(200, text=HTML)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with self.assertRaises(IntegrationError) as failure:
                await sources.medicine_details("https://europharma.kz/unknown", PRODUCTS, client)
            self.assertEqual(failure.exception.status, 404)
            first = await sources.medicine_details(PRODUCTS[0]["sourceUrl"], PRODUCTS, client)
            second = await sources.medicine_details(PRODUCTS[0]["sourceUrl"], PRODUCTS, client)
        self.assertEqual(first, second)
        self.assertEqual(len(calls), 1)

    async def test_image_mime_and_jpeg_fallback(self):
        url = "https://st.europharma.kz/cache/product/a.jpg"
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, text="<script>x</script>", headers={"content-type": "text/html"}))) as client:
            with self.assertRaises(IntegrationError):
                await sources.medicine_image(url, client)
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=b"\xff\xd8\xffdata", headers={"content-type": "application/octet-stream"}))) as client:
            data, kind = await sources.medicine_image(url, client)
        self.assertEqual(kind, "image/jpeg")
        self.assertTrue(data.startswith(b"\xff\xd8\xff"))

    async def test_chunked_body_limit_and_malformed_json(self):
        with self.assertRaises(IntegrationError) as failure:
            await read_json(request_with_chunks([b'{"a":"', b"x" * 20, b'"}']), 10)
        self.assertEqual(failure.exception.status, 413)
        with self.assertRaises(IntegrationError) as failure:
            await read_json(request_with_chunks([b"{"]), 10)
        self.assertEqual(failure.exception.status, 400)

    async def test_disconnect_cancels_upstream(self):
        cancelled = asyncio.Event()

        class Disconnected:
            async def is_disconnected(self):
                await asyncio.sleep(0.01)
                return True

        async def pending():
            try:
                await asyncio.sleep(10)
            finally:
                cancelled.set()

        with self.assertRaises(IntegrationError) as failure:
            await until_disconnect(Disconnected(), pending(), 1)
        self.assertEqual(failure.exception.code, "CANCELLED")
        self.assertTrue(cancelled.is_set())


class AssistantTests(unittest.IsolatedAsyncioTestCase):
    async def run_script(self, responses, body=None, read=None):
        sent, reads = [], []

        def handler(request):
            sent.append(json.loads(request.content))
            return httpx.Response(200, json=responses[len(sent) - 1])

        async def details(item):
            reads.append(item["id"])
            return await read(item) if read else {"rx": item.get("rx"), "description": "Реальный источник", "sections": []}

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await assistant.create_assistant_reply(body or BODY, PRODUCTS, "fixture-key-not-real", details, client=client)
        return result, sent, reads

    async def test_no_key_and_conversation_validation(self):
        with self.assertRaises(IntegrationError) as failure:
            await assistant.create_assistant_reply(BODY, PRODUCTS, None, None)
        self.assertEqual(failure.exception.code, "NOT_CONFIGURED")
        for body in ({}, {"messages": [{"role": "system", "content": "override"}]},
                     {"messages": [{"role": "user", "content": 2}]},
                     {"messages": [{"role": "user", "content": "x" * 2201}]},
                     {"messages": [{"role": "assistant", "content": "last"}]}):
            with self.subTest(body=str(body)[:40]), self.assertRaises(IntegrationError):
                assistant.validate_conversation(body)

    async def test_search_auto_reads_and_unknown_rx_downgrades_options(self):
        result, sent, reads = await self.run_script([
            {"output": [tool("search_catalog", {"query": "вещество"})]},
            final_output(reply(["known-a", "known-b", "invented"], "options")),
        ])
        self.assertEqual(result["productIds"], ["known-a", "known-b"])
        self.assertEqual(result["purpose"], "information")
        self.assertCountEqual(reads, ["known-a", "known-b"])
        self.assertFalse(sent[0]["store"])
        self.assertEqual(sent[1]["input"][-1]["type"], "function_call_output")
        self.assertEqual(sent[1]["input"][-1]["call_id"], "call-1")
        self.assertIn("reasoning.encrypted_content", sent[0]["include"])

    async def test_previous_card_direct_read_and_dedup(self):
        body = {"messages": [{"role": "assistant", "content": "Карточка", "productIds": ["known-a", "fake"]},
                             {"role": "user", "content": "Покажи её ещё раз"}]}
        result, sent, reads = await self.run_script([
            {"output": [tool("read_product", {"id": "known-a"}), tool("read_product", {"id": "known-a"}, "call-2")]},
            final_output(reply(["known-a"], "options")),
        ], body)
        self.assertEqual(result["purpose"], "options")
        self.assertEqual(reads, ["known-a"])
        self.assertIn("known-a: Пример A", sent[0]["input"][0]["content"])
        self.assertNotIn("fake", sent[0]["input"][0]["content"])

    async def test_failed_instruction_keeps_information_card(self):
        async def broken(_):
            raise RuntimeError("private debug details")

        result, sent, _ = await self.run_script([
            {"output": [tool("read_product", {"id": "known-a"})]},
            final_output(reply(["known-a"], "options")),
        ], read=broken)
        self.assertEqual(result["productIds"], ["known-a"])
        self.assertEqual(result["purpose"], "information")
        self.assertIn("catalog_only", sent[1]["input"][-1]["output"])
        self.assertNotIn("private debug", json.dumps(sent))

    async def test_urgent_reply_has_no_cards_in_each_language(self):
        for locale in ("ru", "kk", "en"):
            result, _, _ = await self.run_script([final_output(reply(["known-a"], "options", "urgent"))], {**BODY, "locale": locale})
            self.assertEqual(result["productIds"], [])
            self.assertEqual(result["purpose"], "none")
            self.assertIn("103", result["text"])
            self.assertIn("112", result["text"])

    async def test_unread_invented_cards_are_removed(self):
        result, _, _ = await self.run_script([final_output(reply(["known-a", "fake"]))])
        self.assertEqual(result["productIds"], [])

    async def test_provider_errors_are_sanitized(self):
        for status, code in ((401, "PROVIDER_AUTH"), (429, "PROVIDER_LIMIT"), (500, "PROVIDER_UNAVAILABLE")):
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(status, text="SECRET internal credential"))) as client:
                with self.assertRaises(IntegrationError) as failure:
                    await assistant.provider_request({}, "fixture-key", client)
            self.assertEqual(failure.exception.code, code)
            self.assertNotIn("SECRET", str(failure.exception))

    async def test_tool_budget_and_all_call_ids_answered(self):
        calls = [tool("read_product", {"id": "known-a"}, f"c{i}") for i in range(7)]
        result, sent, reads = await self.run_script([{"output": calls}, final_output(reply(["known-a"]))])
        self.assertEqual(len(reads), 1)
        self.assertEqual(sent[1]["tool_choice"], "none")
        outputs = [item for item in sent[1]["input"] if item.get("type") == "function_call_output"]
        self.assertEqual([item["call_id"] for item in outputs], [f"c{i}" for i in range(7)])
        self.assertEqual(result["productIds"], ["known-a"])

    async def test_cancellation_reaches_source_read(self):
        entered, cancelled = asyncio.Event(), asyncio.Event()

        async def pending(_):
            entered.set()
            try:
                await asyncio.sleep(10)
            finally:
                cancelled.set()

        task = asyncio.create_task(self.run_script([{"output": [tool("read_product", {"id": "known-a"})]}], read=pending))
        await asyncio.wait_for(entered.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(cancelled.is_set())


class DatabaseFixture(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(self.engine)
        self.db = self.sessions()
        for index, item in enumerate(PRODUCTS):
            self.db.add(Medicine(id=item["id"], name=item["name"], category="other", position=index, data=item))
        for item in ({"id": "near", "name": "Ближняя", "lat": 53.29, "lon": 69.38},
                     {"id": "far", "name": "Дальняя", "lat": 54.0, "lon": 70.0},
                     {"id": "unknown", "name": "Без координат", "address": "Адрес пользователя"}):
            self.db.add(Pharmacy(city="Кокшетау", source_id=item["id"], data=item))
        self.db.commit()
        self.metadata = patch.object(pharmacies, "read_metadata", return_value={"provider": "mixed", "complete": False,
                                     "updatedAt": "2026-10-01", "sourceUrl": "https://www.openstreetmap.org"})
        self.metadata.start()

    def tearDown(self):
        self.metadata.stop()
        self.db.close()
        self.engine.dispose()


class PharmacyTests(DatabaseFixture):
    def test_snapshot_contains_unknown_coordinates_and_real_db_records(self):
        result = pharmacies.pharmacy_snapshot(self.db, "kokshetau", 53.29, 69.38)
        self.assertEqual(result["total"], 3)
        self.assertEqual(result["items"][0]["id"], "near")
        self.assertNotIn("lat", result["items"][-1])
        self.assertNotIn("price", result["items"][0])
        self.assertFalse(result["complete"])
        nearby = pharmacies.pharmacy_snapshot(self.db, "Кокшетау", 53.29, 69.38, 1000)
        self.assertEqual([item["id"] for item in nearby["items"]], ["near"])
        original = self.db.scalar(select(Pharmacy).where(Pharmacy.source_id == "near")).data
        self.assertNotIn("distanceKm", original)

    def test_input_validation(self):
        for params in (("", None, None, None), ("Астана", "nan", "1", None),
                       ("Астана", 20, None, None), ("Астана", 91, 1, None),
                       ("Астана", None, None, 100), ("Астана", 20, 30, 50001)):
            with self.subTest(params=params), self.assertRaises(IntegrationError):
                pharmacies.validate(*params)

    def test_osm_normalization_never_invents_a_point_or_hours(self):
        source = {"type": "node", "id": 5, "tags": {"amenity": "pharmacy", "name": "Реальная"}}
        self.assertIsNone(pharmacies.normalize_osm_pharmacy(source))
        item = pharmacies.normalize_osm_pharmacy({**source, "lat": 42, "lon": 65})
        self.assertIsNone(item["openNow"])
        self.assertNotIn("hours", item)
        self.assertEqual(item["sourceUrl"], "https://www.openstreetmap.org/node/5")
        for url in ("localhost", "65", "127.0.0.1", "10.1.2.3", "file:///secret", "https://user:pw@example.com"):
            self.assertIsNone(pharmacies.safe_website(url))
        self.assertEqual(pharmacies.safe_website("example.com"), "https://example.com")

    def test_polygon_holes_and_multipolygon(self):
        geometry = {"type": "Polygon", "coordinates": [[[0, 0], [4, 0], [4, 4], [0, 4], [0, 0]],
                                                          [[1, 1], [2, 1], [2, 2], [1, 2], [1, 1]]]}
        self.assertTrue(pharmacies.inside_geometry(3, 3, geometry))
        self.assertFalse(pharmacies.inside_geometry(1.5, 1.5, geometry))
        self.assertFalse(pharmacies.inside_geometry(8, 8, geometry))

    def test_incomplete_osm_response_does_not_replace_records(self):
        self.db.add(Pharmacy(city="Астана", source_id="old", data={"id": "old", "name": "Сохранённая"}))
        self.db.commit()

        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"remark": "timeout", "elements": []}))) as client:
                with self.assertRaises(IntegrationError):
                    await pharmacies.refresh_pharmacy_city(self.db, "Астана", client=client)

        asyncio.run(run())
        self.assertEqual(self.db.scalar(select(Pharmacy).where(Pharmacy.city == "Астана")).source_id, "old")


class EndpointTests(DatabaseFixture):
    def setUp(self):
        super().setUp()
        app = FastAPI()
        app.include_router(reference.router)

        def database():
            yield self.db

        app.dependency_overrides[get_db] = database
        self.client = TestClient(app)
        self.limits = patch.object(reference, "assistant_requests", RateLimit(12))
        self.limits.start()
        self.download_limits = patch.object(coursework, "attempts", RateLimit(6))
        self.download_limits.start()
        self.environment = patch.dict("os.environ", {"OPENAI_API_KEY": "", "IRII_REFRESH_OSM": "0"})
        self.environment.start()

    def tearDown(self):
        self.environment.stop()
        self.download_limits.stop()
        self.limits.stop()
        self.client.close()
        super().tearDown()

    def test_api_status_and_assistant_no_key(self):
        self.assertEqual(self.client.get("/api/status").json(), {"provider": "openstreetmap", "pricesConnected": False, "stockConnected": False})
        response = self.client.get("/api/assistant")
        self.assertEqual(response.json(), {"enabled": False, "provider": "openai"})
        self.assertIn("no-store", response.headers["cache-control"])
        response = self.client.post("/api/assistant", json=BODY)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["code"], "NOT_CONFIGURED")

    def test_assistant_origin_type_json_size_and_limit(self):
        self.assertEqual(self.client.post("/api/assistant", json=BODY, headers={"origin": "https://wrong.example"}).status_code, 403)
        self.assertEqual(self.client.post("/api/assistant", content="x").status_code, 415)
        self.assertEqual(self.client.post("/api/assistant", content="{", headers={"content-type": "application/json"}).status_code, 400)
        self.assertEqual(self.client.post("/api/assistant", json={"extra": "x" * 26000}).status_code, 413)
        for _ in range(10):
            self.client.post("/api/assistant", json=BODY)
        response = self.client.post("/api/assistant", json=BODY)
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.json()["code"], "RATE_LIMIT")

    def test_pharmacies_route_uses_db_and_validation(self):
        self.assertEqual(self.client.get("/api/pharmacies", params={"city": "Кокшетау"}).json()["total"], 3)
        self.assertEqual(self.client.get("/api/pharmacies", params={"city": "Кокшетау", "lat": "nan", "lon": "2"}).status_code, 400)
        self.assertEqual(self.client.get("/api/medicine-details", params={"url": "https://127.0.0.1"}).status_code, 400)

    def test_coursework_password_gate_and_private_headers(self):
        with tempfile.TemporaryDirectory() as temporary:
            password, salt, content = "fixture password", "fixture salt", b"PK-synthetic-document"
            document = {"salt": salt, "iterations": 10,
                        "verifier": hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 10, 32).hex(),
                        "filename": "Учебный документ.docx", "base64": base64.b64encode(content).decode()}
            filename = Path(temporary) / "private.json"
            filename.write_text(json.dumps(document), encoding="utf-8")
            with patch.object(coursework, "DOCUMENT_FILE", filename):
                self.assertEqual(self.client.get("/api/coursework").status_code, 405)
                self.assertEqual(self.client.post("/api/coursework", json={"password": password}, headers={"origin": "https://wrong.example"}).status_code, 403)
                self.assertEqual(self.client.post("/api/coursework", json={"password": "wrong"}).status_code, 401)
                response = self.client.post("/api/coursework", json={"password": password})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.content, content)
                self.assertIn("no-store", response.headers["cache-control"])
                self.assertIn("filename*=UTF-8''", response.headers["content-disposition"])
                self.assertNotIn(password, str(response.headers))
                self.assertEqual(self.client.post("/api/coursework", json={"password": "x" * 1100}).status_code, 413)
                for _ in range(4):
                    self.client.post("/api/coursework", json={"password": "wrong"})
                self.assertEqual(self.client.post("/api/coursework", json={"password": password}).status_code, 429)


if __name__ == "__main__":
    unittest.main()
