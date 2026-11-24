"""REST API учебного раздела. Swagger использует отдельный Bearer-токен."""
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, Query, Path
from fastapi.exceptions import RequestValidationError
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import ValidationError
from sqlalchemy.orm import Session

from .. import auth, registration, schemas, shop
from ..database import get_db
from ..models import User

router = APIRouter(prefix="/api")
DB = Annotated[Session, Depends(get_db)]
Buyer = Annotated[User, Depends(auth.api_user)]
Admin = Annotated[User, Depends(auth.require_admin)]
# Ограничение совпадает с диапазоном положительного INTEGER в SQLite.
RecordId = Annotated[int, Path(ge=1, le=2**63 - 1)]


def errors(*statuses):
    descriptions = {401: "Требуется действительный токен или верные данные для входа",
                    403: "Действие доступно только администратору",
                    404: "Запись не найдена или недоступна этому пользователю",
                    409: "Конфликт с текущим состоянием данных",
                    410: "Срок регистрации истёк",
                    429: "Слишком много попыток входа или регистрации",
                    503: "Не удалось отправить письмо"}
    return {status: {"model": schemas.ShopError, "description": descriptions[status]} for status in statuses}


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


@router.post("/auth/register", response_model=schemas.RegistrationPending, status_code=202,
             tags=["Авторизация"], responses=errors(409, 429, 503))
def register(data: schemas.RegistrationInput, request: Request, db: DB):
    auth.limit_login(request)
    return registration.start(db, data)


@router.post("/auth/register/verify", response_model=schemas.UserRead, status_code=201,
             tags=["Авторизация"], responses=errors(409, 410, 429))
def verify_registration(data: schemas.RegistrationCode, request: Request, db: DB):
    auth.limit_login(request)
    return registration.verify(db, data.registration_id, data.code)


@router.post("/auth/register/resend", response_model=schemas.RegistrationPending, status_code=202,
             tags=["Авторизация"], responses=errors(410, 429, 503))
def resend_registration(data: schemas.RegistrationId, request: Request, db: DB):
    auth.limit_login(request)
    return registration.resend(db, data.registration_id)


@router.post("/auth/token", response_model=schemas.TokenRead, tags=["Авторизация"], responses=errors(401, 429))
def token(request: Request, db: DB, form: Annotated[OAuth2PasswordRequestForm, Depends()]):
    auth.limit_login(request)
    try:
        data = schemas.LoginInput(username=form.username, password=form.password)
    except ValidationError as error:
        raise RequestValidationError(error.errors()) from error
    user = auth.authenticate(db, data.username, data.password)
    return {"access_token": auth.access_token(user), "token_type": "bearer"}


@router.get("/users/me", response_model=schemas.UserRead, tags=["Авторизация"], responses=errors(401))
@router.get("/auth/me", response_model=schemas.UserRead, tags=["Авторизация"], include_in_schema=False)
def me(user: Buyer):
    return user


@router.post("/auth/logout", status_code=204, tags=["Авторизация"], responses=errors(401))
def logout(db: DB, user: Buyer):
    auth.logout(db, user)
    return Response(status_code=204)


@router.get("/study/categories", response_model=list[schemas.CategoryRead], tags=["Категории"])
def categories(db: DB):
    return shop.categories(db)


@router.get("/study/categories/{identifier}", response_model=schemas.CategoryRead,
            tags=["Категории"], responses=errors(404))
def category(identifier: str, db: DB):
    return shop.category(db, identifier)


@router.post("/study/categories", response_model=schemas.CategoryRead, status_code=201,
             tags=["Категории"], responses=errors(401, 403, 409))
def create_category(data: schemas.CategoryCreate, db: DB, admin: Admin):
    return shop.create_category(db, data)


@router.put("/study/categories/{identifier}", response_model=schemas.CategoryRead,
            tags=["Категории"], responses=errors(401, 403, 404, 409))
def update_category(identifier: str, data: schemas.CategoryUpdate, db: DB, admin: Admin):
    return shop.update_category(db, identifier, data)


@router.delete("/study/categories/{identifier}", status_code=204,
               tags=["Категории"], responses=errors(401, 403, 404, 409))
def delete_category(identifier: str, db: DB, admin: Admin):
    shop.delete_category(db, identifier)
    return Response(status_code=204)


@router.get("/study/products", response_model=schemas.ProductPage, tags=["Товары"])
def products(db: DB, query: Annotated[schemas.ProductQuery, Query()]):
    return shop.products(db, query)


@router.get("/study/products/{identifier}", response_model=schemas.ProductRead,
            tags=["Товары"], responses=errors(404))
def product(identifier: str, db: DB):
    return shop.product(db, identifier)


@router.post("/study/products", response_model=schemas.ProductRead, status_code=201,
             tags=["Товары"], responses=errors(401, 403, 404, 409))
def create_product(data: schemas.ProductCreate, db: DB, admin: Admin):
    return shop.create_product(db, data)


@router.patch("/study/products/{identifier}", response_model=schemas.ProductRead,
              tags=["Товары"], responses=errors(401, 403, 404, 409))
def update_product(identifier: str, data: schemas.ProductUpdate, db: DB, admin: Admin):
    return shop.update_product(db, identifier, data)


@router.put("/study/products/{identifier}", response_model=schemas.ProductRead,
            tags=["Товары"], responses=errors(401, 403, 404, 409))
def replace_product(identifier: str, data: schemas.ProductCreate, db: DB, admin: Admin):
    # PUT заменяет все изменяемые поля; PATCH принимает только изменения.
    replacement = schemas.ProductUpdate(**data.model_dump())
    return shop.update_product(db, identifier, replacement)


@router.delete("/study/products/{identifier}", status_code=204,
               tags=["Товары"], responses=errors(401, 403, 404))
def delete_product(identifier: str, db: DB, admin: Admin):
    shop.delete_product(db, identifier)
    return Response(status_code=204)


@router.get("/study/cart", response_model=schemas.CartRead, tags=["Корзина"], responses=errors(401))
def cart(db: DB, user: Buyer):
    return shop.cart(db, user)


@router.post("/study/cart/items", response_model=schemas.CartRead,
             tags=["Корзина"], responses=cart_add_errors)
def add_cart_item(data: schemas.CartAdd, db: DB, user: Buyer):
    return shop.add_cart_item(db, user, data)


@router.patch("/study/cart/items/{identifier}", response_model=schemas.CartRead,
              tags=["Корзина"], responses=errors(401, 404))
def update_cart_item(identifier: RecordId, data: schemas.CartUpdate, db: DB, user: Buyer):
    return shop.update_cart_item(db, user, identifier, data)


@router.delete("/study/cart/items/{identifier}", status_code=204,
               tags=["Корзина"], responses=errors(401, 404))
def delete_cart_item(identifier: RecordId, db: DB, user: Buyer):
    shop.delete_cart_item(db, user, identifier)
    return Response(status_code=204)


@router.post("/study/orders", response_model=schemas.OrderRead, status_code=201,
             tags=["Заказы"], responses=errors(401, 409))
def checkout(data: schemas.OrderCreate, db: DB, user: Buyer):
    return shop.checkout(db, user)


@router.get("/study/orders", response_model=list[schemas.OrderRead], tags=["Заказы"], responses=errors(401))
def orders(db: DB, user: Buyer):
    return shop.orders(db, user)


@router.get("/study/orders/{identifier}", response_model=schemas.OrderRead,
            tags=["Заказы"], responses=errors(401, 404))
def order(identifier: RecordId, db: DB, user: Buyer):
    return shop.order(db, user, identifier)
