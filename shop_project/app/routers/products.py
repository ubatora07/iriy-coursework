"""Каталог и администрирование товаров и категорий."""
from decimal import Decimal, InvalidOperation
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy.orm import Session

from .. import auth, schemas, shop
from ..database import get_db
from ._common import Admin, DB, errors, form_data, page, redirect, validate

api_router = APIRouter(prefix="/api")
study_router = APIRouter(prefix="/study", include_in_schema=False)


@api_router.get("/study/categories", response_model=list[schemas.CategoryRead], tags=["Категории"])
def categories(db: DB):
    return shop.categories(db)


@api_router.get("/study/categories/{identifier}", response_model=schemas.CategoryRead,
            tags=["Категории"], responses=errors(404))
def category(identifier: str, db: DB):
    return shop.category(db, identifier)


@api_router.post("/study/categories", response_model=schemas.CategoryRead, status_code=201,
             tags=["Категории"], responses=errors(401, 403, 409))
def create_category(data: schemas.CategoryCreate, db: DB, admin: Admin):
    return shop.create_category(db, data)


@api_router.put("/study/categories/{identifier}", response_model=schemas.CategoryRead,
            tags=["Категории"], responses=errors(401, 403, 404, 409))
def update_category(identifier: str, data: schemas.CategoryUpdate, db: DB, admin: Admin):
    return shop.update_category(db, identifier, data)


@api_router.delete("/study/categories/{identifier}", status_code=204,
               tags=["Категории"], responses=errors(401, 403, 404, 409))
def delete_category(identifier: str, db: DB, admin: Admin):
    shop.delete_category(db, identifier)
    return Response(status_code=204)


@api_router.get("/study/products", response_model=schemas.ProductPage, tags=["Товары"])
def products(db: DB, query: Annotated[schemas.ProductQuery, Query()]):
    return shop.products(db, query)


@api_router.get("/study/products/{identifier}", response_model=schemas.ProductRead,
            tags=["Товары"], responses=errors(404))
def product(identifier: str, db: DB):
    return shop.product(db, identifier)


@api_router.post("/study/products", response_model=schemas.ProductRead, status_code=201,
             tags=["Товары"], responses=errors(401, 403, 404, 409))
def create_product(data: schemas.ProductCreate, db: DB, admin: Admin):
    return shop.create_product(db, data)


@api_router.patch("/study/products/{identifier}", response_model=schemas.ProductRead,
              tags=["Товары"], responses=errors(401, 403, 404, 409))
def update_product(identifier: str, data: schemas.ProductUpdate, db: DB, admin: Admin):
    return shop.update_product(db, identifier, data)


@api_router.put("/study/products/{identifier}", response_model=schemas.ProductRead,
            tags=["Товары"], responses=errors(401, 403, 404, 409))
def replace_product(identifier: str, data: schemas.ProductCreate, db: DB, admin: Admin):
    # PUT заменяет все изменяемые поля; PATCH принимает только изменения.
    replacement = schemas.ProductUpdate(**data.model_dump())
    return shop.update_product(db, identifier, replacement)


@api_router.delete("/study/products/{identifier}", status_code=204,
               tags=["Товары"], responses=errors(401, 403, 404))
def delete_product(identifier: str, db: DB, admin: Admin):
    shop.delete_product(db, identifier)
    return Response(status_code=204)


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


@study_router.get("")
@study_router.get("/")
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


@study_router.get("/products/{identifier}", name="product")
def product_page(request: Request, identifier: str, db: Session = Depends(get_db)):
    return page(request, db, "product.html", {"product": shop.product(db, identifier)})


@study_router.get("/admin")
def admin(request: Request, db: Session = Depends(get_db)):
    auth.page_user(request, db, required=True, admin=True)
    query = validate(schemas.ProductQuery, {"page": request.query_params.get("page", 1), "page_size": 24})
    return page(request, db, "admin.html", {"result": shop.products(db, query), "study_categories": shop.categories(db)})


@study_router.get("/admin/products/new")
def new_product(request: Request, db: Session = Depends(get_db)):
    auth.page_user(request, db, required=True, admin=True)
    return page(request, db, "edit.html", {"product": None, "study_categories": shop.categories(db)})


@study_router.get("/admin/products/{identifier}/edit")
def edit_product(request: Request, identifier: str, db: Session = Depends(get_db)):
    auth.page_user(request, db, required=True, admin=True)
    return page(request, db, "edit.html", {"product": shop.product(db, identifier), "study_categories": shop.categories(db)})


@study_router.post("/admin/products", name="create_product")
async def create_product_form(request: Request, db: Session = Depends(get_db)):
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


@study_router.post("/admin/products/{identifier}")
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


@study_router.post("/admin/products/{identifier}/delete")
async def remove_product(request: Request, identifier: str, db: Session = Depends(get_db)):
    auth.page_user(request, db, required=True, admin=True)
    await form_data(request)
    shop.delete_product(db, identifier)
    return redirect("/admin")


@study_router.post("/admin/categories", name="create_category")
async def create_category_form(request: Request, db: Session = Depends(get_db)):
    auth.page_user(request, db, required=True, admin=True)
    shop.create_category(db, validate(schemas.CategoryCreate, await form_data(request)))
    return redirect("/admin")


@study_router.post("/admin/categories/{identifier}")
async def save_category(request: Request, identifier: str, db: Session = Depends(get_db)):
    auth.page_user(request, db, required=True, admin=True)
    shop.update_category(db, identifier, validate(schemas.CategoryUpdate, await form_data(request)))
    return redirect("/admin")


@study_router.post("/admin/categories/{identifier}/delete")
async def remove_category(request: Request, identifier: str, db: Session = Depends(get_db)):
    auth.page_user(request, db, required=True, admin=True)
    await form_data(request)
    shop.delete_category(db, identifier)
    return redirect("/admin")
