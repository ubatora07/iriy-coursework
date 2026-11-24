"""Обычные HTML-формы. Они вызывают те же операции shop, что и REST API."""
from decimal import Decimal, InvalidOperation
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, Path
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.routing import APIRoute
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from .. import auth, registration, schemas, shop
from ..config import ACCESS_COOKIE, COOKIE_SECURE
from ..database import get_db
from ..models import Pharmacy
from ..rendering import CITIES, preferences, render


def json_cart_request(request):
    """JSON нужен только при явном Accept у существующей операции корзины."""
    path = auth.canonical_page_path(request.url.path)
    if request.method != "POST" or not (path == "/cart/items" or path.startswith("/cart/items/")):
        return False
    for media in request.headers.get("accept", "").split(","):
        parts = [part.strip().lower() for part in media.split(";")]
        if parts[0] != "application/json":
            continue
        try:
            quality = next((float(part[2:]) for part in parts[1:] if part.startswith("q=")), 1)
        except ValueError:
            continue
        if 0 < quality <= 1:
            return True
    return False


class CartNegotiationRoute(APIRoute):
    """AJAX получает ошибки JSON, включая Pydantic-параметры до обработчика."""
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def negotiated(request):
            if not json_cart_request(request):
                return await handler(request)
            try:
                return await handler(request)
            except RequestValidationError as error:
                return JSONResponse({"detail": schemas.validation_message(error)}, status_code=422)
            except StarletteHTTPException as error:
                if error.status_code in (303, 401):
                    return JSONResponse({"detail": "Войдите в аккаунт заново",
                                         "loginUrl": "/login?" + urlencode({"next": "/cart"})},
                                        status_code=401)
                return JSONResponse({"detail": error.detail}, status_code=error.status_code,
                                    headers=error.headers)
        return negotiated


router = APIRouter(prefix="/study", include_in_schema=False, route_class=CartNegotiationRoute)
canonical_router = APIRouter(include_in_schema=False, route_class=CartNegotiationRoute)
RecordId = Annotated[int, Path(ge=1, le=2**63 - 1)]


def money(value):
    """В БД только целые тиын; округления float в денежных расчётах нет."""
    return f"{value // 100:,}".replace(",", " ") + f",{value % 100:02d} ₸"


def page(request, db, template, values=None, status=200):
    context = {**shop.site_context(request, db), "money": money, "page": "study"}
    path = auth.canonical_page_path(request.url.path)
    context["commerce_section"] = "product" if path.startswith("/products/") else next(
        (section for section in ("catalog", "login", "register", "account", "cart", "checkout", "orders", "admin")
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
        raise HTTPException(422, schemas.validation_message(error)) from error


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


def product_draft(data):
    """Возвращаем только поля редактора с пределами для повторного показа."""
    return {name: str(data.get(name, ""))[:limit] for name, limit in
            (("name", 500), ("description", 6000), ("category_id", 60), ("price", 32))}


def return_path(value=None):
    try:
        return auth.safe_next(value)
    except ValidationError as error:
        raise HTTPException(422, schemas.validation_message(error)) from error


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
    display_name = ""
    email = ""
    try:
        form = await form_data(request)
        username = str(form.get("username", ""))[:80]
        display_name = str(form.get("display_name", ""))[:80]
        email = str(form.get("email", ""))[:254]
        destination = return_path(form.pop("next", None))
        data = validate(schemas.RegistrationInput, form)
        auth.limit_login(request)
        pending = await run_in_threadpool(registration.start, db, data)
    except HTTPException as error:
        return page(request, db, "auth.html", {"register": True, "next_path": destination,
                    "username_value": username, "display_name_value": display_name, "email_value": email,
                    "error": error.detail}, error.status_code)
    response = redirect("/register/verify?" + urlencode({"next": destination}))
    set_registration_cookie(response, pending["registration_id"])
    return response


def set_registration_cookie(response, identifier):
    response.set_cookie(registration.REGISTRATION_COOKIE, identifier, max_age=registration.CODE_LIFETIME,
                        httponly=True, samesite="lax", secure=COOKIE_SECURE, path="/")


def verification_page(request, db, destination, error=None, notice=None):
    identifier = request.cookies.get(registration.REGISTRATION_COOKIE)
    try:
        pending = registration.current(db, identifier)
    except HTTPException as expired:
        problem = error or expired
        response = page(request, db, "auth.html", {"register": True, "next_path": destination, "error": problem.detail},
                        problem.status_code)
        response.delete_cookie(registration.REGISTRATION_COOKIE, path="/")
        return response
    return page(request, db, "verify_email.html", {"email": pending.email, "next_path": destination,
                "error": error.detail if error else None, "notice": notice}, error.status_code if error else 200)


@router.get("/register/verify")
def verify_page(request: Request, db: Session = Depends(get_db)):
    destination = return_path(request.query_params.get("next"))
    if not request.cookies.get(registration.REGISTRATION_COOKIE):
        return redirect("/register?" + urlencode({"next": destination}))
    return verification_page(request, db, destination)


@router.post("/register/verify")
async def verify_registration(request: Request, db: Session = Depends(get_db)):
    destination = "/account"
    try:
        form = await form_data(request)
        destination = return_path(form.pop("next", None))
        identifier = request.cookies.get(registration.REGISTRATION_COOKIE)
        if not identifier:
            raise HTTPException(410, registration.EXPIRED)
        data = validate(schemas.RegistrationCode, {**form, "registration_id": identifier})
        auth.limit_login(request)
        user = await run_in_threadpool(registration.verify, db, identifier, data.code)
    except HTTPException as error:
        return verification_page(request, db, destination, error=error)
    response = redirect(destination)
    response.delete_cookie(registration.REGISTRATION_COOKIE, path="/")
    auth.set_login_cookie(response, user)
    return response


@router.post("/register/resend")
async def resend_registration(request: Request, db: Session = Depends(get_db)):
    destination = "/account"
    identifier = request.cookies.get(registration.REGISTRATION_COOKIE)
    try:
        form = await form_data(request)
        destination = return_path(form.get("next"))
        auth.limit_login(request)
        await run_in_threadpool(registration.resend, db, identifier)
    except HTTPException as error:
        return verification_page(request, db, destination, error=error)
    response = verification_page(request, db, destination, notice="Новый код отправлен.")
    set_registration_cookie(response, identifier)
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
    return cart_response(request, db, user)


@router.post("/cart/items/{identifier}")
async def update_item(request: Request, identifier: RecordId, db: Session = Depends(get_db)):
    user = auth.page_user(request, db, required=True)
    data = await form_data(request)
    data["quantity"] = integer(data.get("quantity"))
    shop.update_cart_item(db, user, identifier, validate(schemas.CartUpdate, data))
    return cart_response(request, db, user)


@router.post("/cart/items/{identifier}/delete")
async def delete_item(request: Request, identifier: RecordId, db: Session = Depends(get_db)):
    user = auth.page_user(request, db, required=True)
    await form_data(request)
    shop.delete_cart_item(db, user, identifier)
    return cart_response(request, db, user)


def cart_response(request, db, user):
    if not json_cart_request(request):
        return redirect("/cart")
    cart = schemas.CartRead.model_validate(shop.cart(db, user))
    # Схема проверяет весь ответ, а браузеру нужны только строки и рассчитанные суммы.
    payload = cart.model_dump(mode="json", include={
        "items": {"__all__": {"id": True, "quantity": True, "subtotal_tiyn": True,
                              "product": {"id", "name", "price_tiyn"}}},
        "total_tiyn": True,
    })
    csrf = auth.csrf_for_page(request)
    response = JSONResponse({"ok": True, "cartCount": sum(item.quantity for item in cart.items),
                             "cart": payload, "csrf": csrf})
    auth.set_csrf_cookie(response, csrf)
    return response


@router.get("/checkout")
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


@router.post("/orders")
async def checkout(request: Request, db: Session = Depends(get_db)):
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
    query = validate(schemas.ProductQuery, {"page": request.query_params.get("page", 1), "page_size": 24})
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
    data = await form_data(request)
    draft = product_draft(data)
    try:
        shop.create_product(db, product_form(data))
    except HTTPException as error:
        if error.status_code not in (422, 409):
            raise
        return page(request, db, "edit.html", {"product": None, "study_categories": shop.categories(db),
                    "form_values": draft, "error": error.detail}, error.status_code)
    return redirect("/admin")


@router.post("/admin/products/{identifier}")
async def save_product(request: Request, identifier: str, db: Session = Depends(get_db)):
    auth.page_user(request, db, required=True, admin=True)
    data = await form_data(request)
    original = shop.product(db, identifier)
    draft = product_draft(data)
    try:
        shop.update_product(db, identifier, product_form(data))
    except HTTPException as error:
        if error.status_code not in (422, 409):
            raise
        return page(request, db, "edit.html", {"product": original, "study_categories": shop.categories(db),
                    "form_values": draft, "error": error.detail}, error.status_code)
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
