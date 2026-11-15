"""Вход и выход API разделены. Хеш пароля никогда не входит в UserRead."""
import re
from datetime import datetime
from typing import Literal
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CategoryCreate(InputModel):
    id: str = Field(min_length=1, max_length=60, pattern=r"^[a-z][a-z0-9-]*$")
    name: str = Field(min_length=1, max_length=100)


class CategoryUpdate(InputModel):
    name: str = Field(min_length=1, max_length=100)


class CategoryRead(CategoryCreate):
    model_config = ConfigDict(from_attributes=True)


class ProductCreate(InputModel):
    name: str = Field(min_length=1, max_length=500)
    description: str = Field(default="", max_length=6000)
    category_id: str = Field(min_length=1, max_length=60)
    price_tiyn: int = Field(gt=0, le=100_000_000, strict=True)


class ProductUpdate(InputModel):
    name: str | None = Field(default=None, min_length=1, max_length=500)
    description: str | None = Field(default=None, max_length=6000)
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


class ProductQuery(InputModel):
    q: str = Field(default="", max_length=200)
    category: str = Field(default="all", max_length=60)
    page: int = Field(default=1, ge=1, le=1_000_000)
    page_size: int = Field(default=12, ge=1, le=100)
    min_price: int | None = Field(default=None, ge=0, le=100_000_000, description="Минимальная условная цена в тиын (100 тиын = 1 тенге)")
    max_price: int | None = Field(default=None, ge=0, le=100_000_000, description="Максимальная условная цена в тиын (100 тиын = 1 тенге)")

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
        allowed = ("/", "/catalog", "/cart", "/orders", "/account", "/admin", "/pharmacies", "/study", "/study/")
        prefixes = ("/products/", "/medicine/", "/orders/", "/admin/", "/study/products/", "/study/cart", "/study/orders", "/study/admin", "/study/account")
        if path not in allowed and not path.startswith(prefixes):
            raise ValueError("Укажите существующий раздел сайта для перехода")
        return value


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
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
    confirm_training: Literal[True]

    @field_validator("confirm_training", mode="before")
    @classmethod
    def explicit_confirmation(cls, value):
        if value is not True:
            raise ValueError("Подтвердите, что заказ является учебным")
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
