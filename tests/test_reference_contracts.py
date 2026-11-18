"""Один контракт для документации, страниц с ошибками и постраничной выдачи."""
from bs4 import BeautifulSoup

from app.main import app
from app import catalog
from app.models import Medicine, TrainingProduct
from test_core import account, system
from test_pages import client


def test_openapi_describes_public_reference_requests_and_formats():
    paths = app.openapi()["paths"]
    pharmacies = paths["/api/pharmacies"]["get"]
    fields = {p["name"]: p for p in pharmacies["parameters"]}
    assert set(fields) == {"city", "lat", "lon", "radius"}
    assert fields["city"]["required"] and fields["city"]["example"] == "Кокшетау"
    for path in ("/api/medicine-details", "/api/image"):
        url, = paths[path]["get"]["parameters"]
        assert url["name"] == "url" and url["required"] and url["example"].startswith("https://")
    image = paths["/api/image"]["get"]["responses"]
    assert set(image["200"]["content"]) == {"image/jpeg", "image/png", "image/webp", "image/gif"}
    assert "application/json" in image["400"]["content"]
    body = paths["/api/assistant"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    assert body["properties"]["messages"]["items"]["properties"]["productIds"]["type"] == "array"
    assert body["properties"]["locale"]["enum"] == ["ru", "kk", "en"]
    for path in ("/", "/pharmacies", "/medicine/{identifier}"):
        responses = paths[path]["get"]["responses"]
        assert set(responses["200"]["content"]) == set(responses["422"]["content"]) == {"text/html"}


def test_stale_page_points_to_last_available_page_and_preserves_filters(client):
    for filters in ({}, {"min_price": "100000000"}, {"q": "Нурофен"}):
        result = client.get("/api/study/products", params={**filters, "page": 100}).json()
        last = client.get("/api/study/products", params={**filters, "page": result["pages"]}).json()
        assert result == last
        assert 1 <= result["page"] == result["pages"]
    html = BeautifulSoup(client.get("/catalog?page=100").text, "html.parser")
    assert html.select_one(".study-card") is not None
    assert "Страница 2 из 2" in html.select_one(".study-pagination").text
    assert not html.select_one(".study-empty")


def test_html_validation_is_readable_and_uses_selected_language(client):
    invalid_page = client.get("/?page=нет")
    assert invalid_page.status_code == 422
    assert invalid_page.headers["content-type"].startswith("text/html")
    html = BeautifulSoup(invalid_page.text, "html.parser")
    assert "номер страницы" in html.select_one('[role="alert"]').text
    assert html.select_one("main a[href='/']")
    for lang, message in (("ru", "Минимальная цена не должна превышать максимальную"),
                          ("en", "The minimum price cannot exceed the maximum price.")):
        response = client.get("/catalog", params={"lang": lang, "min_price": "2", "max_price": "1"})
        assert response.status_code == 422
        html = BeautifulSoup(response.text, "html.parser")
        assert html.select_one('[role="alert"]').text == message
    missing = client.get("/medicine/unknown-medicine")
    assert missing.status_code == 404 and missing.headers["content-type"].startswith("text/html")


def test_products_and_cart_expose_same_reviewed_snapshot_as_directory(system):
    client, factory = system
    ids = ("training-allergy-1", "training-other-4")
    listed = client.get("/api/study/products", params={"page_size": 100}).json()["items"]
    listed = {p["id"]: p["snapshot"] for p in listed}
    buyer = account(system)
    for product_id in ids:
        assert client.post("/api/study/cart/items", json={"product_id": product_id}, headers=buyer).status_code == 200
    cart = client.get("/api/study/cart", headers=buyer).json()
    in_cart = {line["product"]["id"]: line["product"]["snapshot"] for line in cart["items"]}
    with factory() as db:
        for product_id in ids:
            raw = db.get(TrainingProduct, product_id)
            medicine = db.get(Medicine, raw.source_medicine_id)
            detail = client.get("/api/study/products/" + product_id).json()["snapshot"]
            assert detail == listed[product_id] == in_cart[product_id] == catalog.medicine_dict(medicine)
            assert detail["rx"] is None and detail["sourcePrescriptionStatus"] is None and detail["instructionUrl"] is None
            assert raw.snapshot == medicine.data and raw.snapshot["rx"] is False
