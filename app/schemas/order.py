"""Запросы и ответы корзины и заказов."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ._common import InputModel
from .product import ProductRead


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
