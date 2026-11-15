"""Обычные HTML-формы. Они вызывают те же операции shop, что и REST API."""
from decimal import Decimal, InvalidOperation
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, Path
from fastapi.responses import RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from .. import auth, schemas, shop
from ..config import ACCESS_COOKIE
from ..database import get_db
from ..rendering import render

router = APIRouter(prefix="/study", include_in_schema=False)
canonical_router = APIRouter(include_in_schema=False)
RecordId = Annotated[int, Path(ge=1, le=2**63 - 1)]


def money(value):
    """В БД только целые тиын; округления float в денежных расчётах нет."""
    return f"{value // 100:,}".replace(",", " ") + f",{value % 100:02d} ₸"


def page(request, db, template, values=None, status=200):
    context = {**shop.site_context(request, db), "money": money, "page": "study"}
    path = auth.canonical_page_path(request.url.path)
    context["commerce_section"] = "product" if path.startswith("/products/") else next(
        (section for section in ("catalog", "login", "register", "account", "cart", "orders", "admin")
         if path == "/" + section or path.startswith("/" + section + "/")), "catalog")
    context.update(values or {})
    response = render(request, "study/" + template, context, status_code=status)
    auth.set_csrf_cookie(response, context["csrf"])
    return response


def redirect(path):
    return RedirectResponse(path, status_code=303)


def validate(model, data):
    try:
        return model.model_validate(data)
    except ValidationError as error:
        messages = [" / ".join(str(key) for key in item["loc"]) + ": " + item["msg"] for item in error.errors()]
        raise HTTPException(422, "; ".join(messages)) from error


async def form_data(request):
    form = dict(await request.form(max_fields=20, max_files=0))
    auth.validate_csrf(request, form.pop("csrf", ""))
    return form


def integer(value):
    try:
        return int(value)
    except (ValueError, TypeError):
        raise HTTPException(422, "Введите целое количество")


def tiyn(value):
    try:
        text = str(value)
        if len(text) > 32:
            raise ValueError()
        price = Decimal(text)
        # Проверяем диапазон до int(): огромная степень не должна создавать огромное число.
        if not price.is_finite() or not 0 <= price <= 1_000_000 or price.as_tuple().exponent < -2:
            raise ValueError()
        return int(price * 100)
    except (ValueError, TypeError, InvalidOperation, OverflowError):
        raise HTTPException(422, "Введите цену от 0 до 1 000 000 тенге с точностью до двух знаков")


def product_form(data):
    data["price_tiyn"] = tiyn(data.pop("price", ""))
    return validate(schemas.ProductCreate, data)


def return_path(value=None):
    try:
        return auth.safe_next(value)
    except ValidationError as error:
        messages = [item["msg"] for item in error.errors()]
        raise HTTPException(422, "; ".join(messages)) from error


@router.get("")
@router.get("/")
def index(request: Request, db: Session = Depends(get_db)):
    values = dict(request.query_params)
    # Настройки общей шапки не являются фильтрами магазина.
    values.pop("lang", None)
    values.pop("city", None)
    for key in ("min_price", "max_price"):
        if values.get(key):
            values[key] = tiyn(values[key])
        else:
            values.pop(key, None)
    query = validate(schemas.ProductQuery, values)
    result = shop.products(db, query)
    filters = dict(request.query_params)
    def page_url(number):
        return "/catalog?" + urlencode({**filters, "page": number})
    return page(request, db, "catalog.html", {
        "result": result, "filters": filters, "study_categories": shop.categories(db),
        "page_url": page_url,
    })


@router.get("/products/{identifier}")
def product(request: Request, identifier: str, db: Session = Depends(get_db)):
    return page(request, db, "product.html", {"product": shop.product(db, identifier)})


@router.get("/login")
def login_page(request: Request, db: Session = Depends(get_db)):
    return page(request, db, "auth.html", {"register": False, "next_path": return_path(request.query_params.get("next"))})


@router.get("/register")
def register_page(request: Request, db: Session = Depends(get_db)):
    return page(request, db, "auth.html", {"register": True, "next_path": return_path(request.query_params.get("next"))})


@router.post("/login")
async def login(request: Request, db: Session = Depends(get_db)):
    destination = "/account"
    username = ""
    try:
        form = await form_data(request)
        username = str(form.get("username", ""))[:80]
        destination = return_path(form.pop("next", None))
        data = validate(schemas.LoginInput, form)
        auth.limit_login(request)
        user = auth.authenticate(db, data.username, data.password)
    except HTTPException as error:
        return page(request, db, "auth.html", {"register": False, "next_path": destination,
                    "username_value": username, "error": error.detail}, error.status_code)
    response = redirect(destination)
    auth.set_login_cookie(response, user)
    return response


@router.post("/register")
async def register(request: Request, db: Session = Depends(get_db)):
    destination = "/account"
    username = ""
    try:
        form = await form_data(request)
        username = str(form.get("username", ""))[:80]
        destination = return_path(form.pop("next", None))
        data = validate(schemas.UserCreate, form)
        auth.limit_login(request)
        user = shop.register(db, data)
    except HTTPException as error:
        return page(request, db, "auth.html", {"register": True, "next_path": destination,
                    "username_value": username, "error": error.detail}, error.status_code)
    response = redirect(destination)
    auth.set_login_cookie(response, user)
    return response


@router.post("/logout")
async def logout(request: Request, db: Session = Depends(get_db)):
    user = auth.page_user(request, db, required=True)
    await form_data(request)
    auth.logout(db, user)
    response = redirect("/")
    response.delete_cookie(ACCESS_COOKIE, path="/")
    return response


@router.get("/account")
def account(request: Request, db: Session = Depends(get_db)):
    auth.page_user(request, db, required=True)
    return page(request, db, "account.html")


@router.get("/cart")
def cart(request: Request, db: Session = Depends(get_db)):
    user = auth.page_user(request, db, required=True)
    return page(request, db, "cart.html", {"cart": shop.cart(db, user)})


@router.post("/cart/items")
async def add_item(request: Request, db: Session = Depends(get_db)):
    user = auth.page_user(request, db, required=True)
    data = await form_data(request)
    data["quantity"] = integer(data.get("quantity", 1))
    shop.add_cart_item(db, user, validate(schemas.CartAdd, data))
    return redirect("/cart")


@router.post("/cart/items/{identifier}")
async def update_item(request: Request, identifier: RecordId, db: Session = Depends(get_db)):
    user = auth.page_user(request, db, required=True)
    data = await form_data(request)
    data["quantity"] = integer(data.get("quantity"))
    shop.update_cart_item(db, user, identifier, validate(schemas.CartUpdate, data))
    return redirect("/cart")


@router.post("/cart/items/{identifier}/delete")
async def delete_item(request: Request, identifier: RecordId, db: Session = Depends(get_db)):
    user = auth.page_user(request, db, required=True)
    await form_data(request)
    shop.delete_cart_item(db, user, identifier)
    return redirect("/cart")


@router.post("/orders")
async def checkout(request: Request, db: Session = Depends(get_db)):
    user = auth.page_user(request, db, required=True)
    data = await form_data(request)
    data["confirm_training"] = data.get("confirm_training") == "on"
    validate(schemas.OrderCreate, data)
    order = shop.checkout(db, user)
    return redirect(f"/orders/{order.id}")


@router.get("/orders")
def orders(request: Request, db: Session = Depends(get_db)):
    user = auth.page_user(request, db, required=True)
    return page(request, db, "orders.html", {"orders": shop.orders(db, user)})


@router.get("/orders/{identifier}")
def order(request: Request, identifier: RecordId, db: Session = Depends(get_db)):
    user = auth.page_user(request, db, required=True)
    return page(request, db, "order.html", {"order": shop.order(db, user, identifier)})


@router.get("/admin")
def admin(request: Request, db: Session = Depends(get_db)):
    auth.page_user(request, db, required=True, admin=True)
    number = integer(request.query_params.get("page", 1))
    query = validate(schemas.ProductQuery, {"page": number, "page_size": 24})
    return page(request, db, "admin.html", {"result": shop.products(db, query), "study_categories": shop.categories(db)})


@router.get("/admin/products/new")
def new_product(request: Request, db: Session = Depends(get_db)):
    auth.page_user(request, db, required=True, admin=True)
    return page(request, db, "edit.html", {"product": None, "study_categories": shop.categories(db)})


@router.get("/admin/products/{identifier}/edit")
def edit_product(request: Request, identifier: str, db: Session = Depends(get_db)):
    auth.page_user(request, db, required=True, admin=True)
    return page(request, db, "edit.html", {"product": shop.product(db, identifier), "study_categories": shop.categories(db)})


@router.post("/admin/products")
async def create_product(request: Request, db: Session = Depends(get_db)):
    auth.page_user(request, db, required=True, admin=True)
    shop.create_product(db, product_form(await form_data(request)))
    return redirect("/admin")


@router.post("/admin/products/{identifier}")
async def save_product(request: Request, identifier: str, db: Session = Depends(get_db)):
    auth.page_user(request, db, required=True, admin=True)
    shop.update_product(db, identifier, product_form(await form_data(request)))
    return redirect("/admin")


@router.post("/admin/products/{identifier}/delete")
async def remove_product(request: Request, identifier: str, db: Session = Depends(get_db)):
    auth.page_user(request, db, required=True, admin=True)
    await form_data(request)
    shop.delete_product(db, identifier)
    return redirect("/admin")


@router.post("/admin/categories")
async def create_category(request: Request, db: Session = Depends(get_db)):
    auth.page_user(request, db, required=True, admin=True)
    shop.create_category(db, validate(schemas.CategoryCreate, await form_data(request)))
    return redirect("/admin")


@router.post("/admin/categories/{identifier}")
async def save_category(request: Request, identifier: str, db: Session = Depends(get_db)):
    auth.page_user(request, db, required=True, admin=True)
    shop.update_category(db, identifier, validate(schemas.CategoryUpdate, await form_data(request)))
    return redirect("/admin")


@router.post("/admin/categories/{identifier}/delete")
async def remove_category(request: Request, identifier: str, db: Session = Depends(get_db)):
    auth.page_user(request, db, required=True, admin=True)
    await form_data(request)
    shop.delete_category(db, identifier)
    return redirect("/admin")


# Один набор обработчиков обслуживает новые адреса и прежние закладки /study.
for legacy_route in router.routes:
    suffix = legacy_route.path[len("/study"):]
    canonical_path = "/catalog" + suffix if suffix in ("", "/") else suffix
    canonical_router.add_api_route(
        canonical_path, legacy_route.endpoint, methods=legacy_route.methods,
        name="commerce_" + legacy_route.name, include_in_schema=False,
    )
