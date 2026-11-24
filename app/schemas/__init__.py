"""Pydantic-схемы учебного магазина и общая валидация."""

from ._common import InputModel, ShopError, validation_message, validation_reason
from .order import CartAdd, CartLine, CartRead, CartUpdate, OrderCreate, OrderItemRead, OrderRead
from .product import (
    CategoryCreate, CategoryRead, CategoryUpdate, ProductCreate, ProductPage,
    ProductQuery, ProductRead, ProductUpdate,
)
from .user import (
    LoginInput, RegistrationCode, RegistrationId, RegistrationInput, RegistrationPending,
    ReturnPath, TokenRead, UserCreate, UserRead,
)
