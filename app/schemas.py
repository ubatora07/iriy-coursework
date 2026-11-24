"""Вход и выход API разделены. Хеш пароля никогда не входит в UserRead."""
import re
from datetime import datetime
from typing import Literal
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from .product_descriptions import public_medicine_record


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ShopError(BaseModel):
    detail: str


def validation_reason(item):
    """Читаемая причина для форм и REST. Введённые значения в неё не попадают."""
    if item["type"] == "value_error":
        return item["msg"].removeprefix("Value error, ")
    field = item["loc"][-1] if item["loc"] else ""
    reasons = {
        "page": "Введите целый положительный номер страницы в допустимом диапазоне.",
        "page_size": "На странице может быть от 1 до 100 товаров.",
        "q": "Поисковый запрос должен содержать не более 200 символов.",
        "category": "Выберите категорию из списка.",
        "prescription": "Выберите условие отпуска из списка.",
        "sort": "Выберите порядок сортировки из списка.",
        "quantity": "Введите целое количество от 1 до 99.",
        "description": "Введите описание товара длиной от 1 до 6000 символов.",
        "username": "Проверьте длину и допустимые символы логина.",
        "display_name": "Введите имя длиной от 1 до 80 символов.",
        "email": "Введите действительный адрес электронной почты.",
        "code": "Введите шестизначный код из письма.",
        "password": "Проверьте длину пароля.",
        "category_id": "Выберите категорию из списка.",
        "price_tiyn": "Укажите положительную цену в пределах 1 000 000 тенге.",
        "name": "Проверьте название и его длину.",
        "identifier": "Укажите корректный идентификатор записи.",
        "id": "Код категории должен начинаться с латинской буквы и содержать только строчные латинские буквы, цифры или дефис.",
        "product_id": "Выберите товар из каталога.",
        "min_price": "Проверьте границы диапазона цены.",
        "max_price": "Проверьте границы диапазона цены.",
        "photos_only": "Выберите допустимое значение фильтра фотографий.",
    }
    if field in reasons:
        return reasons[field]
    if item["type"] == "extra_forbidden":
        return "Передан неизвестный параметр."
    return "Проверьте значение указанного поля."


def validation_message(error):
    return validation_reason(error.errors()[0])


class CategoryCreate(InputModel):
    id: str = Field(min_length=1, max_length=60, pattern=r"^[a-z][a-z0-9-]*$")
    name: str = Field(min_length=1, max_length=100)


class CategoryUpdate(InputModel):
    name: str = Field(min_length=1, max_length=100)


class CategoryRead(CategoryCreate):
    model_config = ConfigDict(from_attributes=True)


class ProductCreate(InputModel):
    name: str = Field(min_length=1, max_length=500)
    description: str = Field(min_length=1, max_length=6000)
    category_id: str = Field(min_length=1, max_length=60)
    price_tiyn: int = Field(gt=0, le=100_000_000, strict=True)


class ProductUpdate(InputModel):
    name: str | None = Field(default=None, min_length=1, max_length=500)
    description: str | None = Field(default=None, min_length=1, max_length=6000)
    category_id: str | None = Field(default=None, min_length=1, max_length=60)
    price_tiyn: int | None = Field(default=None, gt=0, le=100_000_000, strict=True)

    @model_validator(mode="after")
    def reject_empty(self):
        if not self.model_fields_set or any(getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError("Укажите хотя бы одно непустое изменяемое поле")
        return self


class ProductRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    category_id: str
    name: str
    description: str
    price_tiyn: int
    source_medicine_id: str | None
    snapshot: dict

    @field_validator("snapshot")
    @classmethod
    def reviewed_snapshot(cls, snapshot):
        return public_medicine_record(snapshot)


class ProductQuery(InputModel):
    q: str = Field(default="", max_length=200)
    category: str = Field(default="all", max_length=60)
    page: int = Field(default=1, ge=1, le=1_000_000)
    page_size: int = Field(default=12, ge=1, le=100)
    min_price: int | None = Field(default=None, ge=0, le=100_000_000, description="Минимальная цена в тиын (100 тиын = 1 тенге)")
    max_price: int | None = Field(default=None, ge=0, le=100_000_000, description="Максимальная цена в тиын (100 тиын = 1 тенге)")

    @model_validator(mode="after")
    def check_range(self):
        if self.min_price is not None and self.max_price is not None and self.min_price > self.max_price:
            raise ValueError("Минимальная цена не должна превышать максимальную")
        return self


class ProductPage(BaseModel):
    items: list[ProductRead]
    total: int
    page: int
    page_size: int
    pages: int


class UserCreate(InputModel):
    # Пароль нельзя незаметно обрезать: пробел может быть его частью.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    username: str = Field(min_length=3, max_length=80, pattern=r"^[a-zA-Z0-9_.@-]+$")
    password: str = Field(min_length=8, max_length=72)
    display_name: str | None = Field(default=None, min_length=1, max_length=80)

    @field_validator("display_name", mode="before")
    @classmethod
    def clean_display_name(cls, value):
        if isinstance(value, str):
            value = " ".join(value.split())
            if value and not value.isprintable():
                raise ValueError("Используйте для имени печатные символы.")
        return value

    @field_validator("username")
    @classmethod
    def lower_username(cls, value):
        return value.lower()

    @field_validator("password")
    @classmethod
    def password_bytes(cls, value):
        if "\x00" in value:
            raise ValueError("Пароль не должен содержать нулевой символ")
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Пароль должен занимать не более 72 байт UTF-8")
        return value


class RegistrationInput(UserCreate):
    email: str = Field(min_length=3, max_length=254)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value):
        address = value.strip(" ").lower()
        local, separator, domain = address.partition("@")
        try:
            domain = domain.encode("idna").decode("ascii")
        except UnicodeError:
            domain = ""
        address = local + "@" + domain
        # Поддерживаем обычный адрес с метками «+» и международными доменами.
        local_part = r"[a-z0-9!#$%&'*+/=?^_`{|}~-]+"
        label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
        if (not separator or len(local) > 64 or len(address) > 254
                or not re.fullmatch(rf"{local_part}(?:\.{local_part})*", local)
                or not re.fullmatch(rf"{label}(?:\.{label})+", domain)):
            raise ValueError("Введите действительный адрес электронной почты.")
        return address


class RegistrationId(InputModel):
    registration_id: str = Field(min_length=1, max_length=64)


class RegistrationPending(RegistrationId):
    email: str


class RegistrationCode(RegistrationId):
    code: str = Field(pattern=r"^[0-9]{6}$")


class LoginInput(InputModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)

    @field_validator("password")
    @classmethod
    def password_bytes(cls, value):
        if "\x00" in value:
            raise ValueError("Пароль не должен содержать нулевой символ")
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Пароль должен занимать не более 72 байт UTF-8")
        return value


class ReturnPath(InputModel):
    """Адрес возвращения после входа всегда остаётся внутри страниц сайта."""
    next: str = Field(default="/account", min_length=1, max_length=2048, strict=True)

    @field_validator("next")
    @classmethod
    def local_page(cls, value):
        decoded = value
        for _ in range(3):
            decoded = unquote(decoded)
        if (not decoded.startswith("/") or decoded.startswith("//") or "\\" in decoded
                or any(ord(char) < 32 or ord(char) == 127 for char in decoded)):
            raise ValueError("Адрес перехода должен вести на страницу этого сайта")
        parsed = urlsplit(decoded)
        path = parsed.path
        if parsed.scheme or parsed.netloc:
            raise ValueError("Адрес перехода должен вести на страницу этого сайта")
        allowed = ("/", "/catalog", "/cart", "/checkout", "/study/checkout", "/orders", "/account", "/admin", "/pharmacies", "/study", "/study/")
        prefixes = ("/products/", "/medicine/", "/orders/", "/admin/", "/study/products/", "/study/cart", "/study/orders", "/study/admin", "/study/account")
        if path not in allowed and not path.startswith(prefixes):
            raise ValueError("Укажите существующий раздел сайта для перехода")
        return value


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    display_name: str
    role: Literal["buyer", "admin"]


class TokenRead(BaseModel):
    access_token: str
    token_type: str = "bearer"


class CartAdd(InputModel):
    product_id: str = Field(min_length=10, max_length=100, pattern=r"^training-[a-zA-Z0-9-]+$")
    quantity: int = Field(default=1, ge=1, le=99, strict=True)


class CartUpdate(InputModel):
    quantity: int = Field(ge=1, le=99, strict=True)


class OrderCreate(InputModel):
    @model_validator(mode="before")
    @classmethod
    def accept_legacy_request(cls, value):
        if isinstance(value, dict) and value.get("confirm_training") is True:
            return {key: item for key, item in value.items() if key != "confirm_training"}
        return value


class CartLine(BaseModel):
    id: int
    product: ProductRead
    quantity: int
    subtotal_tiyn: int


class CartRead(BaseModel):
    items: list[CartLine]
    total_tiyn: int


class OrderItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    product_id: str | None
    name: str
    price_tiyn: int
    quantity: int


class OrderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    created_at: datetime
    total_tiyn: int
    items: list[OrderItemRead]
