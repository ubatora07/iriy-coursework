"""Проверяем наполнение, переход с прежней БД и расхождение двух источников."""
import asyncio

from sqlalchemy import select

from app import catalog, setup
from app.integrations.sources import medicine_details
from app.models import Medicine, TrainingProduct
from app.product_descriptions import descriptions
from test_core import system


def test_initial_cards_show_reviewed_descriptions(system):
    client, factory = system
    with factory() as db:
        products = db.scalars(select(TrainingProduct)).all()
        assert len(products) == 24
        for product in products:
            assert product.description and product.description != product.snapshot.get("subtitle")
            if review := descriptions().get(product.source_medicine_id):
                assert product.description == review["description"]
    response = client.get("/products/training-vitamins-1")
    assert response.status_code == 200
    assert "магния лактат" in response.text


def test_upgrade_only_replaces_untouched_pack_size(system):
    _, factory = system
    with factory() as db:
        to_upgrade = db.get(TrainingProduct, "training-vitamins-1")
        edited = db.get(TrainingProduct, "training-vitamins-2")
        renamed = db.get(TrainingProduct, "training-vitamins-3")
        to_upgrade.description = to_upgrade.snapshot["subtitle"]
        edited.description = "Описание, которое написал администратор"
        renamed.description = renamed.snapshot["subtitle"]
        renamed.name = "Другая учебная позиция"
        db.delete(db.get(TrainingProduct, "training-cold-3"))
        db.connection().exec_driver_sql("PRAGMA user_version=1")
        db.commit()
    setup.initialize_database()
    setup.initialize_database()
    with factory() as db:
        assert "магния лактат" in db.get(TrainingProduct, "training-vitamins-1").description
        assert db.get(TrainingProduct, "training-vitamins-2").description == "Описание, которое написал администратор"
        assert db.get(TrainingProduct, "training-vitamins-3").description == "1000мг"
        assert db.get(TrainingProduct, "training-cold-3") is None
        assert db.connection().exec_driver_sql("PRAGMA user_version").scalar_one() == 3


def test_conflicting_leaflet_cannot_set_otc_in_search_or_details(system):
    _, factory = system
    with factory() as db:
        raw = db.get(Medicine, "europharma-49596")
        assert raw.data["rx"] is False
        item = catalog.medicine_dict(raw)
        assert item["rx"] is None
        found = catalog.search_medicines(db, q="Цетрин форте", prescription="otc")
        assert not any(m["id"] == item["id"] for m in found["items"])
        details = asyncio.run(medicine_details(item["sourceUrl"], [item]))
        assert details["rx"] is None and details["instructionUrl"] is None
        assert details["sections"] == []
        assert "расходится" in details["description"]
