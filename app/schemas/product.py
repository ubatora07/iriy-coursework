"""Запросы и ответы каталога учебных товаров."""
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..product_descriptions import public_medicine_record
from ._common import InputModel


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
