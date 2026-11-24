"""Общие зависимости REST и обработка HTML-форм."""
from typing import Annotated

from fastapi import Depends, HTTPException, Path
from fastapi.responses import RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from .. import auth, schemas, shop
from ..database import get_db
from ..models import User
from ..rendering import render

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
