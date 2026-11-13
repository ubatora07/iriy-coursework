"""Общий контекст Jinja2: перевод, иконки и настройки интерфейса.

Jinja строит HTML на сервере. Браузер получает уже заполненную страницу.
Тот же шаблон карточки используется в полной странице и в ответе поиска.
"""
import json
import re
from urllib.parse import quote, unquote

from fastapi.templating import Jinja2Templates
from markupsafe import Markup
from pydantic import BaseModel, field_validator

from .config import BASE_DIR

templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
ICONS = json.loads((BASE_DIR / "templates/icons.json").read_text(encoding="utf-8"))
TRANSLATIONS = {
    language: json.loads((BASE_DIR / f"public/locales/{language}.json").read_text(encoding="utf-8"))
    for language in ("kk", "en")
}
CITIES = ["Алматы", "Астана", "Шымкент", "Кокшетау", "Қызылорда"]
CATEGORIES = [
    {"id": "all", "label": "Все товары", "icon": "Cross"},
    {"id": "cold", "label": "Простуда", "icon": "Wind"},
    {"id": "pain", "label": "От боли", "icon": "HeartPulse"},
    {"id": "vitamins", "label": "Витамины", "icon": "Sun"},
    {"id": "allergy", "label": "Аллергия", "icon": "Flower2"},
    {"id": "care", "label": "Уход и здоровье", "icon": "Droplets"},
]


class PreferencesInput(BaseModel):
    """Неизвестная сохранённая настройка возвращается к понятному значению по умолчанию."""
    locale: str = "ru"
    city: str = "Алматы"

    @field_validator("locale", mode="before")
    @classmethod
    def known_locale(cls, value):
        return value if value in ("ru", "kk", "en") else "ru"

    @field_validator("city", mode="before")
    @classmethod
    def known_city(cls, value):
        return value if value in CITIES else "Алматы"


def icon(name, size=20, attrs=""):
    """Только встроенные SVG. Название и атрибуты задаются нашим шаблоном."""
    svg = ICONS.get(name, ICONS["Cross"])
    for attribute in re.findall(r'([\w-]+)="[^"]*"', attrs):
        svg = re.sub(rf' {attribute}="[^"]*"', "", svg, count=1)
    svg = svg.replace('width="24"', f'width="{size}"').replace('height="24"', f'height="{size}"')
    return Markup(svg.replace("<svg ", f"<svg {attrs} ", 1))


def preferences(request):
    locale = request.query_params.get("lang", request.cookies.get("iriy_locale", "ru"))
    city = request.query_params.get("city", unquote(request.cookies.get("iriy_city", "Алматы")))
    values = PreferencesInput(locale=locale, city=city)
    return values.locale, values.city


def context(request):
    locale, city = preferences(request)

    def translate(key, *values):
        translated = TRANSLATIONS.get(locale, {}).get(key.strip())
        text = key if translated is None else re.match(r"^\s*", key)[0] + translated + re.search(r"\s*$", key)[0]
        return re.sub(r"\{(\d+)\}", lambda match: str(values[int(match[1])]) if int(match[1]) < len(values) else match[0], text)

    return {
        "request": request, "locale": locale, "city": city, "t": translate,
        "icon": icon, "categories": CATEGORIES, "cities": CITIES,
        "number": lambda value: f"{value:,}".replace(",", "\u00a0") if locale != "en" else f"{value:,}",
        "image_url": lambda value: "/api/image?url=" + quote(value, safe="") if value and value.startswith("https://st.europharma.kz/") else "",
        "phone_url": lambda value: "tel:" + re.sub(r"[^+\d]", "", re.split(r"[;,]", value)[0]),
        "page": "study" if request.url.path.startswith("/study") else "home",
        "query": "", "favorites": [], "favorites_only": False, "category": "all",
        "initial_state": {"page": "study", "city": city, "locale": locale, "items": []},
    }


def render(request, template, values=None, status_code=200):
    values = {**context(request), **(values or {})}
    if isinstance(values.get('error'), str):
        values['error'] = values['t'](values['error'])
    response = templates.TemplateResponse(request=request, name=template, context=values, status_code=status_code)
    response.set_cookie("iriy_locale", values["locale"], max_age=31536000, samesite="lax")
    response.set_cookie("iriy_city", quote(values["city"], safe=""), max_age=31536000, samesite="lax")
    return response
