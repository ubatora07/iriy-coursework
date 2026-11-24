"""Регистрация, вход и публичные данные пользователя."""
import re
from typing import Literal
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ._common import InputModel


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
