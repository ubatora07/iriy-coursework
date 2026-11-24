"""Регрессии на временной SQLite. Настоящие аккаунты и внешние API не затрагиваются."""
import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from bs4 import BeautifulSoup
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request
from sqlalchemy import create_engine, delete, event, func, select
from sqlalchemy.orm import sessionmaker

from app import auth, catalog, setup, shop
from app.config import ACCESS_COOKIE, JWT_SECRET
from app.database import Base, get_db
from app.models import CartItem, Medicine, Order, OrderItem, Pharmacy, TrainingCategory, TrainingProduct, User
from app.routers import api, study
from registration_helpers import register_api


@pytest.fixture
def system(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///" + (tmp_path / "test.sqlite3").as_posix(), connect_args={"check_same_thread": False})
    @event.listens_for(engine, "connect")
    def foreign_keys(connection, record):
        connection.execute("PRAGMA foreign_keys=ON")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(setup, "engine", engine)
    monkeypatch.setattr(setup, "SessionLocal", factory)
    setup.initialize_database()
    auth.login_attempts.clear()
    application = FastAPI()
    application.include_router(api.router)
    application.include_router(study.router)
    application.include_router(study.canonical_router)
    def session():
        with factory() as db:
            yield db
    application.dependency_overrides[get_db] = session
    with TestClient(application) as client:
        yield client, factory
    engine.dispose()


def account(system, name="testbuyer", admin=False):
    client, factory = system
    data = {"username": name, "password": "test-local-password"}
    response = register_api(client, data)
    assert response.status_code == 201, response.text
    assert set(response.json()) == {"id", "username", "display_name", "role"}
    assert response.json()["display_name"] == name
    if admin:
        with factory() as db:
            db.get(User, response.json()["id"]).role = "admin"
            db.commit()
    token = client.post("/api/auth/token", data=data)
    assert token.status_code == 200
    return {"Authorization": "Bearer " + token.json()["access_token"]}


def first_product(client):
    return client.get("/api/study/products").json()["items"][0]


def csrf(client, path="/study/login"):
    response = client.get(path)
    assert response.status_code == 200
    return BeautifulSoup(response.text, "html.parser").select_one('input[name="csrf"]')["value"]


def test_display_name_upgrade_preserves_existing_login(system):
    client, factory = system
    token = account(system, "existing_buyer")
    with factory() as db:
        db.connection().exec_driver_sql("ALTER TABLE users DROP COLUMN display_name")
        db.connection().exec_driver_sql("PRAGMA user_version=2")
        db.commit()
    setup.initialize_database()
    setup.initialize_database()
    response = client.get("/api/users/me", headers=token)
    assert response.status_code == 200
    assert response.json()["display_name"] == "existing_buyer"
    assert client.post("/api/auth/token", data={"username": "existing_buyer", "password": "test-local-password"}).status_code == 200


def test_seed_and_deleted_products_survive_restart(system):
    client, factory = system
    source = setup.read_import("catalog.json")
    with factory() as db:
        assert len(Base.metadata.tables) == 9
        assert db.scalar(select(func.count()).select_from(Medicine)) == len(source)
        assert db.scalar(select(func.count()).select_from(TrainingProduct)) == 24
        assert db.scalar(select(func.count()).select_from(TrainingCategory)) == 6
        assert db.scalar(select(func.count()).select_from(Pharmacy).where(Pharmacy.city == "Кокшетау")) == 92
        assert db.scalar(select(func.count()).select_from(User)) == 0
        for product in db.scalars(select(TrainingProduct)):
            assert product.id.startswith("training-")
            assert product.id != product.source_medicine_id
            assert product.snapshot == db.get(Medicine, product.source_medicine_id).data
            assert "price_tiyn" not in product.snapshot
        db.execute(delete(TrainingProduct))
        db.execute(delete(TrainingCategory))
        db.commit()
    setup.initialize_database()
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(TrainingProduct)) == 0
        assert db.scalar(select(func.count()).select_from(Medicine)) == len(source)


def test_catalog_preserves_source_and_symptom_search(system):
    _, factory = system
    with factory() as db:
        first = setup.read_import("catalog.json")[0]
        assert catalog.medicine_dict(catalog.get_medicine(db, first["id"])) == first
        result = catalog.search_medicines(db, q="насморк")
        assert result["total"] > 0
        assert all("price_tiyn" not in record for record in result["items"])
        result = catalog.search_medicines(db, q=first["name"].upper())
        assert first["id"] in [record["id"] for record in result["items"]]
        result = catalog.search_medicines(db, category="pain", page_size=7)
        assert len(result["items"]) == 7
        assert all(record["category"] == "pain" for record in result["items"])


def test_admin_crud_and_pydantic_validation(system):
    client, _ = system
    buyer = account(system)
    admin = account(system, "admin_test", admin=True)
    category = {"id": "test-category", "name": "Проверка"}
    assert client.post("/api/study/categories", json=category).status_code == 401
    assert client.post("/api/study/categories", json=category, headers=buyer).status_code == 403
    assert client.post("/api/study/categories", json=category, headers=admin).status_code == 201
    data = {"name": "Тестовая карточка", "description": "Описание", "price_tiyn": 12345, "category_id": category["id"]}
    assert client.post("/api/study/products", json={**data, "description": "  "}, headers=admin).status_code == 422
    response = client.post("/api/study/products", json=data, headers=admin)
    assert response.status_code == 201, response.text
    identifier = response.json()["id"]
    assert identifier.startswith("training-")
    assert response.json()["source_medicine_id"] is None
    assert client.get("/api/study/products", params={"q": "КАРТОЧКА", "min_price": 12345, "max_price": 12345}).json()["total"] == 1
    assert len(client.get("/api/study/products").json()["items"]) == 12
    for params in ({"page": 0}, {"page": 10**30}, {"min_price": 100, "max_price": 1}, {"extra": 1}):
        assert client.get("/api/study/products", params=params).status_code == 422
    for change in ({"price_tiyn": 0}, {"price_tiyn": 12.3}, {"name": ""}, {"name": None}, {}, {"source_medicine_id": "tamper"}):
        assert client.patch("/api/study/products/" + identifier, json=change, headers=admin).status_code == 422
    assert client.patch("/api/study/products/" + identifier, json={"name": "Обновлено"}, headers=admin).status_code == 200
    assert client.get("/api/study/products/" + identifier).json()["description"] == "Описание"
    updated = {"name": "Полная замена", "price_tiyn": 50000, "category_id": category["id"]}
    assert client.put("/api/study/products/" + identifier, json=updated, headers=admin).status_code == 422
    assert client.patch("/api/study/products/" + identifier, json={"description": "   "}, headers=admin).status_code == 422
    replacement = client.put("/api/study/products/" + identifier,
                             json={**updated, "description": "Новое описание"}, headers=admin)
    assert replacement.status_code == 200
    assert replacement.json()["description"] == "Новое описание"
    assert replacement.json()["name"] == "Полная замена"
    assert replacement.json()["price_tiyn"] == 50000
    assert replacement.json()["id"] == identifier
    assert client.put("/api/study/categories/test-category", json={"name": "Изменено"}, headers=admin).status_code == 200
    assert client.delete("/api/study/categories/test-category", headers=admin).status_code == 409
    assert client.delete("/api/study/products/" + identifier, headers=admin).status_code == 204
    assert client.get("/api/study/products/" + identifier).status_code == 404
    assert client.delete("/api/study/categories/test-category", headers=admin).status_code == 204


def test_cart_ownership_and_reference_isolation(system):
    client, _ = system
    buyer = account(system)
    other = account(system, "other_test")
    product = first_product(client)
    endpoint = "/api/study/cart/items"
    assert client.post(endpoint, json={"product_id": product["source_medicine_id"], "quantity": 1}, headers=buyer).status_code == 422
    assert client.post(endpoint, json={"product_id": "training-missing", "quantity": 1}, headers=buyer).status_code == 404
    for quantity in (0, 100, 1.5, "1", True):
        assert client.post(endpoint, json={"product_id": product["id"], "quantity": quantity}, headers=buyer).status_code == 422
    result = client.post(endpoint, json={"product_id": product["id"], "quantity": 2}, headers=buyer).json()
    identifier = result["items"][0]["id"]
    assert result["total_tiyn"] == product["price_tiyn"] * 2
    assert client.get("/api/study/cart", headers=other).json()["items"] == []
    assert client.patch(f"{endpoint}/{identifier}", json={"quantity": 3}, headers=other).status_code == 404
    assert client.delete(f"{endpoint}/{identifier}", headers=other).status_code == 404
    assert client.patch(f"{endpoint}/{identifier}", json={"quantity": 3}, headers=buyer).json()["total_tiyn"] == product["price_tiyn"] * 3
    assert client.delete(f"{endpoint}/{identifier}", headers=buyer).status_code == 204


def test_atomic_order_keeps_price_snapshot_and_ownership(system):
    client, factory = system
    buyer = account(system)
    other = account(system, "other_test")
    admin = account(system, "admin_test", admin=True)
    product = first_product(client)
    client.post("/api/study/cart/items", json={"product_id": product["id"], "quantity": 2}, headers=buyer)
    for confirmation in (False, 1, 1.0, "true"):
        assert client.post("/api/study/orders", json={"confirm_training": confirmation}, headers=buyer).status_code == 422
    assert client.post("/api/study/orders", json={"confirm_training": True, "total_tiyn": 1}, headers=buyer).status_code == 422
    # Два одновременных оформления не создают два заказа из одной корзины.
    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = [pool.submit(client.post, "/api/study/orders", json={}, headers=buyer) for _ in range(2)]
        responses = [future.result() for future in requests]
    assert sorted(response.status_code for response in responses) == [201, 409]
    order = next(response.json() for response in responses if response.status_code == 201)
    assert order["total_tiyn"] == product["price_tiyn"] * 2
    assert client.get("/api/study/cart", headers=buyer).json()["items"] == []
    assert client.get(f"/api/study/orders/{order['id']}", headers=other).status_code == 404
    assert client.get("/api/study/orders", headers=other).json() == []
    client.patch("/api/study/products/" + product["id"], json={"price_tiyn": 1, "name": "Изменено"}, headers=admin)
    assert client.delete("/api/study/products/" + product["id"], headers=admin).status_code == 204
    saved = client.get(f"/api/study/orders/{order['id']}", headers=buyer).json()
    assert saved["items"][0] == {"product_id": None, "name": product["name"], "price_tiyn": product["price_tiyn"], "quantity": 2}
    assert saved["total_tiyn"] == order["total_tiyn"]
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(Order)) == 1


def test_jwt_expiry_logout_and_private_user_fields(system):
    client, factory = system
    bearer = account(system)
    assert client.post("/api/auth/register", json={
        "username": "hacker", "password": "12345678", "email": "role@example.com", "role": "admin",
    }).status_code == 422
    assert client.post("/api/auth/token", data={"username": "testbuyer", "password": "wrong"}).status_code == 401
    with factory() as db:
        user = db.scalar(select(User))
        assert user.password_hash.startswith("$2b$")
        assert "test-local-password" not in user.password_hash
        expired = jwt.encode({"sub": str(user.id), "ver": 0, "kind": "access", "iat": datetime.now(timezone.utc) - timedelta(hours=2), "exp": datetime.now(timezone.utc) - timedelta(hours=1)}, JWT_SECRET, algorithm="HS256")
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer " + expired}).status_code == 401
    token = bearer["Authorization"].split(" ")[1]
    client.cookies.set(ACCESS_COOKIE, token)
    assert client.get("/api/auth/me").status_code == 401  # API не доверяет cookie.
    assert "password" not in json.dumps(client.get("/api/auth/me", headers=bearer).json())
    assert client.get("/api/users/me", headers=bearer).json() == client.get("/api/auth/me", headers=bearer).json()
    assert client.post("/api/auth/logout", headers=bearer).status_code == 204
    assert client.get("/api/auth/me", headers=bearer).status_code == 401
    assert client.get("/study/cart", follow_redirects=False).status_code == 303


def test_ssr_forms_csrf_and_shared_cart(system):
    client, _ = system
    account(system)
    data = {"username": "testbuyer", "password": "test-local-password"}
    assert client.post("/study/login", data=data).status_code == 403
    token = csrf(client)
    assert client.post("/study/login", data={**data, "csrf": "подделка"}).status_code == 403
    assert client.post("/study/login", data={**data, "csrf": token}, headers={"Origin": "https://other.example"}).status_code == 403
    response = client.post("/study/login", data={**data, "csrf": token}, follow_redirects=False)
    assert response.status_code == 303
    assert "HttpOnly" in response.headers["set-cookie"]
    document = client.get("/study")
    assert document.status_code == 200
    soup = BeautifulSoup(document.text, "html.parser")
    assert len(soup.select("article.study-card")) == 12
    assert client.get("/study/admin").status_code == 403
    product = first_product(client)
    assert client.post("/study/cart/items", data={"product_id": product["id"], "quantity": 2}).status_code == 403
    assert client.post("/study/cart/items", data={"csrf": token, "product_id": product["id"], "quantity": 2}, follow_redirects=False).status_code == 303
    document = client.get("/study/cart")
    assert product["name"] in document.text
    assert client.post("/study/orders", data={"csrf": token, "phone": "private"}).status_code == 422
    response = client.post("/study/orders", data={"csrf": token}, follow_redirects=False)
    assert response.status_code == 303
    assert client.get(response.headers["location"]).status_code == 200
    assert client.get("/study/orders").status_code == 200
    assert client.post("/study/logout", data={"csrf": token}, follow_redirects=False).status_code == 303
    assert client.get("/study/cart", follow_redirects=False).status_code == 303


def test_openapi_has_real_oauth_models_and_validation(system):
    client, _ = system
    assert "swagger-ui" in client.get("/docs").text
    schema = client.get("/openapi.json").json()
    assert schema["components"]["securitySchemes"]["OAuth2PasswordBearer"]["flows"]["password"]["tokenUrl"] == "/api/auth/token"
    assert "422" in schema["paths"]["/api/study/products"]["post"]["responses"]
    assert "password_hash" not in schema["components"]["schemas"]["UserRead"]["properties"]
    operations = schema["paths"]
    for path, method, statuses in (
            ("/api/auth/register", "post", (409, 429)),
            ("/api/users/me", "get", (401,)),
            ("/api/study/categories/{identifier}", "delete", (401, 403, 404, 409)),
            ("/api/study/products/{identifier}", "get", (404,)),
            ("/api/study/orders", "post", (401, 409)),
            ("/api/study/orders/{identifier}", "get", (401, 404))):
        documented = operations[path][method]["responses"]
        for status in statuses:
            assert documented[str(status)]["content"]["application/json"]["schema"]["$ref"].endswith("/ShopError")
    assert "403" not in operations["/api/study/products"]["get"]["responses"]
    assert "409" not in operations["/api/study/orders"]["get"]["responses"]
    cart_url = "/api/study/cart/items"
    variants = operations[cart_url]["post"]["responses"]["422"]["content"]["application/json"]["schema"]["anyOf"]
    assert {v["$ref"].split("/")[-1] for v in variants} == {"ShopError", "HTTPValidationError"}
    buyer = account(system)
    product_id = first_product(client)["id"]
    def add(quantity):
        return client.post(cart_url, json={"product_id": product_id, "quantity": quantity}, headers=buyer)
    invalid = add(0)
    assert invalid.status_code == 422 and isinstance(invalid.json()["detail"], list)
    assert add(99).status_code == 200
    excessive = add(1)
    assert excessive.status_code == 422 and isinstance(excessive.json()["detail"], str)


def test_failed_checkout_rolls_back_order_and_keeps_cart(system):
    client, factory = system
    buyer = account(system)
    product = first_product(client)
    client.post("/api/study/cart/items", json={"product_id": product["id"], "quantity": 2}, headers=buyer)
    with factory() as db:
        user = db.scalar(select(User))
        def reject_order_items(session, context, instances):
            if any(isinstance(item, OrderItem) for item in session.new):
                raise RuntimeError("Synthetic database failure")
        event.listen(db, "before_flush", reject_order_items)
        with pytest.raises(RuntimeError, match="Synthetic database failure"):
            shop.checkout(db, user)
        event.remove(db, "before_flush", reject_order_items)
        assert db.scalar(select(func.count()).select_from(Order)) == 0
        assert db.scalar(select(func.count()).select_from(OrderItem)) == 0
        assert db.scalar(select(CartItem)).quantity == 2
    assert client.post("/api/study/orders", json={"confirm_training": True}, headers=buyer).status_code == 201


def test_ssr_admin_edits_only_training_catalog(system):
    client, factory = system
    account(system, "admin_test", admin=True)
    token = csrf(client)
    client.post("/study/login", data={"csrf": token, "username": "admin_test", "password": "test-local-password"})
    assert client.get("/study/admin").status_code == 200
    assert client.get("/study/admin/products/new").status_code == 200
    product = first_product(client)
    with factory() as db:
        before = dict(db.get(Medicine, product["source_medicine_id"]).data)
    assert client.get(f"/study/admin/products/{product['id']}/edit").status_code == 200
    form = {"csrf": token, "name": "Учебное изменение", "description": "<script>alert(1)</script>", "category_id": product["category_id"], "price": "123.45"}
    response = client.post(f"/study/admin/products/{product['id']}", data=form, follow_redirects=False)
    assert response.status_code == 303
    saved = client.get(f"/api/study/products/{product['id']}").json()
    assert saved["price_tiyn"] == 12345
    assert saved["snapshot"] == product["snapshot"]
    document = client.get(f"/study/products/{product['id']}")
    assert document.status_code == 200
    assert "<script>alert(1)</script>" not in document.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in document.text
    assert client.post(f"/study/admin/products/{product['id']}", data={**form, "price": "1.001"}).status_code == 422
    assert client.post(f"/study/admin/products/{product['id']}", data={**form, "price": "1e999999999"}).status_code == 422
    with factory() as db:
        assert db.get(Medicine, product["source_medicine_id"]).data == before
        assert db.get(TrainingProduct, product["id"]).snapshot == before


def test_password_exact_bytes_and_login_rate_limit(system):
    client, _ = system
    password = " spaces-count "
    assert register_api(client, {"username": "space_test", "password": password}).status_code == 201
    assert client.post("/api/auth/token", data={"username": "space_test", "password": password}).status_code == 200
    assert client.post("/api/auth/token", data={"username": "space_test", "password": password.strip()}).status_code == 401
    assert client.post("/api/auth/register", json={
        "username": "long_test", "email": "long@example.com", "password": "я" * 37,
    }).status_code == 422
    assert client.post("/api/auth/token", data={"username": "space_test", "password": "я" * 37}).status_code == 422
    auth.login_attempts.clear()
    for _ in range(30):
        assert client.post("/api/auth/token", data={"username": "missing", "password": "wrong"}).status_code == 401
    assert client.post("/api/auth/token", data={"username": "missing", "password": "wrong"}).status_code == 429


def test_password_with_null_byte_is_a_validation_error(system):
    """Недопустимый для bcrypt пароль не должен приводить к HTTP 500."""
    client, factory = system
    invalid = {"username": "null_test", "password": "valid-pass\x00suffix"}
    response = client.post("/api/auth/register", json={**invalid, "email": "null@example.com"})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][-1] == "password"
    assert client.post("/api/auth/token", data=invalid).status_code == 422

    csrf_token = csrf(client, "/study/register")
    for path in ("/study/register", "/study/login"):
        fields = {**invalid, "csrf": csrf_token}
        if path.endswith("/register"):
            fields["email"] = "null@example.com"
        response = client.post(path, data=fields)
        assert response.status_code == 422
        assert "нулевой символ" in response.text
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 0


def test_numeric_identifiers_are_validated_before_database_queries(system):
    """Python int не ограничен, но идентификаторы SQLite — знаковые 64-битные."""
    client, _ = system
    buyer = account(system)
    csrf_token = csrf(client)
    assert client.post('/study/login', data={
        'csrf': csrf_token, 'username': 'testbuyer', 'password': 'test-local-password',
    }, follow_redirects=False).status_code == 303
    for identifier in (2**63, 10**40, 0, -1):
        assert client.get(f'/api/study/orders/{identifier}', headers=buyer).status_code == 422
        assert client.patch(f'/api/study/cart/items/{identifier}', json={'quantity': 1}, headers=buyer).status_code == 422
        assert client.delete(f'/api/study/cart/items/{identifier}', headers=buyer).status_code == 422
        assert client.get(f'/study/orders/{identifier}').status_code == 422
        assert client.post(f'/study/cart/items/{identifier}', data={'csrf': csrf_token, 'quantity': 1}).status_code == 422
        assert client.post(f'/study/cart/items/{identifier}/delete', data={'csrf': csrf_token}).status_code == 422
    assert client.get(f'/api/study/orders/{2**63 - 1}', headers=buyer).status_code == 404


def test_admin_cli_never_prints_rejected_password(system, monkeypatch):
    monkeypatch.setattr("sys.argv", ["app.setup", "admin"])
    monkeypatch.setattr("builtins.input", lambda prompt: "new_admin")
    monkeypatch.setattr("getpass.getpass", lambda prompt: "tiny")
    with pytest.raises(SystemExit) as result:
        setup.main()
    assert "tiny" not in str(result.value)
    assert "password" in str(result.value)
    _, factory = system
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 0


def test_reference_preserves_query_errors_and_json_content_type():
    from app.integrations.common import IntegrationError, read_json
    from app.routers.reference import router
    application = FastAPI()
    application.include_router(router)
    application.dependency_overrides[get_db] = lambda: None
    with TestClient(application) as client:
        for mime in ("application/json-evil", "text/plain; note=application/json"):
            assert client.post("/api/assistant", content=b"{}", headers={"Content-Type": mime}).status_code == 415
            request = Request({"type": "http", "headers": [(b"content-type", mime.encode())]})
            with pytest.raises(IntegrationError) as error:
                asyncio.run(read_json(request, 100))
            assert error.value.status == 415
        for path in ("/api/image", "/api/medicine-details"):
            assert client.get(path).status_code == 400
            assert client.get(path, params={"url": "x" * 2049}).status_code == 400
        for params, code in (({}, "INVALID_CITY"), ({"city": "Алматы", "lat": "nan", "lon": 1}, "INVALID_COORDINATES"),
                             ({"city": "Алматы", "radius": 10}, "INVALID_RADIUS")):
            response = client.get("/api/pharmacies", params=params)
            assert response.status_code == 400
            assert response.json()["code"] == code


def test_malformed_provider_message_is_private_invalid_reply(monkeypatch):
    from app.integrations import assistant
    from app.integrations.common import IntegrationError
    async def provider(*args, **kwargs):
        return {"output": [{"type": "message", "content": None}]}
    monkeypatch.setattr(assistant, "provider_request", provider)
    with pytest.raises(IntegrationError) as result:
        asyncio.run(assistant.create_assistant_reply({"messages": [{"role": "user", "content": "test"}]}, [], "synthetic-not-a-key", None))
    assert result.value.status == 502
    assert result.value.code == "INVALID_REPLY"
    assert "synthetic-not-a-key" not in str(result.value)
