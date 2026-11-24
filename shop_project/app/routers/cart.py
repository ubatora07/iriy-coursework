"""Корзина, HTML-формы и обновления через AJAX."""
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from .. import auth, schemas, shop
from ..database import get_db
from ._common import Buyer, DB, RecordId, errors, form_data, page, redirect, validate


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


api_router = APIRouter(prefix="/api")
study_router = APIRouter(prefix="/study", include_in_schema=False, route_class=CartNegotiationRoute)


# Поля запроса проверяет FastAPI. Суммарное количество с учётом уже лежащих
# в корзине товаров проверяет магазин после чтения строки из БД.
cart_add_errors = {
    **errors(401, 404, 409),
    422: {"description": "Ошибка ввода или более 99 единиц товара в корзине",
          "content": {"application/json": {"schema": {"anyOf": [
              {"$ref": "#/components/schemas/HTTPValidationError"},
              {"$ref": "#/components/schemas/ShopError"},
          ]}}}},
}


@api_router.get("/study/cart", response_model=schemas.CartRead, tags=["Корзина"], responses=errors(401))
def cart(db: DB, user: Buyer):
    return shop.cart(db, user)


@api_router.post("/study/cart/items", response_model=schemas.CartRead,
             tags=["Корзина"], responses=cart_add_errors)
def add_cart_item(data: schemas.CartAdd, db: DB, user: Buyer):
    return shop.add_cart_item(db, user, data)


@api_router.patch("/study/cart/items/{identifier}", response_model=schemas.CartRead,
              tags=["Корзина"], responses=errors(401, 404))
def update_cart_item(identifier: RecordId, data: schemas.CartUpdate, db: DB, user: Buyer):
    return shop.update_cart_item(db, user, identifier, data)


@api_router.delete("/study/cart/items/{identifier}", status_code=204,
               tags=["Корзина"], responses=errors(401, 404))
def delete_cart_item(identifier: RecordId, db: DB, user: Buyer):
    shop.delete_cart_item(db, user, identifier)
    return Response(status_code=204)


def integer(value):
    try:
        return int(value)
    except (ValueError, TypeError):
        raise HTTPException(422, "Введите целое количество")


@study_router.get("/cart", name="cart")
def cart_page(request: Request, db: Session = Depends(get_db)):
    user = auth.page_user(request, db, required=True)
    return page(request, db, "cart.html", {"cart": shop.cart(db, user)})


@study_router.post("/cart/items")
async def add_item(request: Request, db: Session = Depends(get_db)):
    user = auth.page_user(request, db, required=True)
    data = await form_data(request)
    data["quantity"] = integer(data.get("quantity", 1))
    shop.add_cart_item(db, user, validate(schemas.CartAdd, data))
    return cart_response(request, db, user)


@study_router.post("/cart/items/{identifier}")
async def update_item(request: Request, identifier: RecordId, db: Session = Depends(get_db)):
    user = auth.page_user(request, db, required=True)
    data = await form_data(request)
    data["quantity"] = integer(data.get("quantity"))
    shop.update_cart_item(db, user, identifier, validate(schemas.CartUpdate, data))
    return cart_response(request, db, user)


@study_router.post("/cart/items/{identifier}/delete")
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
