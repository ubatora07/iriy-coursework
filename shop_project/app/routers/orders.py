"""Оформление и история учебных заказов."""
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import auth, schemas, shop
from ..database import get_db
from ..models import Pharmacy
from ..rendering import CITIES, preferences
from ._common import Buyer, DB, RecordId, errors, form_data, page, redirect, validate

api_router = APIRouter(prefix="/api")
study_router = APIRouter(prefix="/study", include_in_schema=False)


@api_router.post("/study/orders", response_model=schemas.OrderRead, status_code=201,
             tags=["Заказы"], responses=errors(401, 409))
def checkout(data: schemas.OrderCreate, db: DB, user: Buyer):
    return shop.checkout(db, user)


@api_router.get("/study/orders", response_model=list[schemas.OrderRead], tags=["Заказы"], responses=errors(401))
def orders(db: DB, user: Buyer):
    return shop.orders(db, user)


@api_router.get("/study/orders/{identifier}", response_model=schemas.OrderRead,
            tags=["Заказы"], responses=errors(401, 404))
def order(identifier: RecordId, db: DB, user: Buyer):
    return shop.order(db, user, identifier)


@study_router.get("/checkout")
def checkout_page(request: Request, db: Session = Depends(get_db)):
    user = auth.page_user(request, db, required=True)
    current = shop.cart(db, user)
    if not current["items"]:
        return redirect("/cart")
    _, city = preferences(request)
    # Предлагаем только подписанные аптеки с улицей и номером дома из местного справочника.
    cities = [city, *(other for other in CITIES if other != city)]
    locations = {name: {} for name in cities}
    for locality, pharmacy in db.execute(select(Pharmacy.city, Pharmacy.data).where(Pharmacy.city.in_(cities))):
        name = (pharmacy.get("name") or "").strip()
        address = (pharmacy.get("address") or "").strip()
        address = ", ".join(part.strip() for part in address.split(",")
                            if part.strip() and part.strip().casefold() != locality.casefold())
        has_street = any(c.isalpha() for c in address.partition(",")[0])
        if name and "не указано" not in name.lower() and has_street and any(c.isdigit() for c in address):
            locations[locality][(name, address)] = pharmacy["id"]
    pickup = {locality: sorted(addresses.items()) for locality, addresses in locations.items() if addresses}
    return page(request, db, "checkout.html", {
        "cart": current, "revision": shop.cart_revision(current), "pickup": pickup,
        "changed": request.query_params.get("changed") == "1",
    })


@study_router.post("/orders", name="checkout")
async def checkout_form(request: Request, db: Session = Depends(get_db)):
    user = auth.page_user(request, db, required=True)
    data = await form_data(request)
    revision = data.pop("cart_revision", None)
    if data.get("confirm_training") == "on":  # Формы из прежней версии сайта.
        data.pop("confirm_training")
    validate(schemas.OrderCreate, data)
    try:
        order = shop.checkout(db, user, expected_revision=revision)
    except HTTPException as error:
        if error.status_code != 409:
            raise
        return redirect("/checkout?changed=1" if shop.cart(db, user)["items"] else "/cart")
    receipt = f"#receipt-{revision}" if revision else ""
    return redirect(f"/orders/{order.id}{receipt}")


@study_router.get("/orders", name="orders")
def orders_page(request: Request, db: Session = Depends(get_db)):
    user = auth.page_user(request, db, required=True)
    return page(request, db, "orders.html", {"orders": shop.orders(db, user)})


@study_router.get("/orders/{identifier}", name="order")
def order_page(request: Request, identifier: RecordId, db: Session = Depends(get_db)):
    user = auth.page_user(request, db, required=True)
    return page(request, db, "order.html", {"order": shop.order(db, user, identifier)})
