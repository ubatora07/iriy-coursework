"""Общий контекст Jinja2: перевод, иконки и настройки интерфейса.

Jinja строит HTML на сервере. Браузер получает уже заполненную страницу.
Тот же шаблон карточки используется в полной странице и в ответе поиска.
"""
import json
import re
from functools import lru_cache
from hashlib import sha256
from urllib.parse import quote, unquote

from fastapi.templating import Jinja2Templates
from markupsafe import Markup
from pydantic import BaseModel, field_validator

from .config import APP_DIR

PUBLIC_ASSET_DIR = APP_DIR / "static"
TEMPLATE_DIR = APP_DIR / "templates"


def own_asset_path(url_path):
    """Наши модули, CSS и словари; vendor и каталог имеют свою политику кэша."""
    path = url_path.lstrip("/")
    if path.startswith(("static/", "public/")):
        path = path.split("/", 1)[1]
    if path.startswith("js/") and path.endswith(".js"):
        return path
    if "/" not in path and path.endswith(".css"):
        return path
    if path in ("locales/en.json", "locales/kk.json"):
        return path
    return None


@lru_cache(maxsize=8)
def asset_fingerprint(directory, signature):
    digest = sha256()
    for relative, *_ in signature:
        digest.update(relative.encode("utf-8") + b"\0")
        digest.update((directory / relative).read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()[:20]


def asset_context():
    """Одна ревизия всего графа модулей не позволяет смешать старый JS с новым HTML."""
    dictionaries = [PUBLIC_ASSET_DIR / "locales" / (language + ".json") for language in ("en", "kk")]
    files = sorted([*PUBLIC_ASSET_DIR.glob("*.css"), *(PUBLIC_ASSET_DIR / "js").rglob("*.js"),
                    *[path for path in dictionaries if path.is_file()]])
    signature = []
    for path in files:
        info = path.stat()
        signature.append((path.relative_to(PUBLIC_ASSET_DIR).as_posix(), info.st_mtime_ns, info.st_ctime_ns, info.st_size))
    signature = tuple(signature)
    version = asset_fingerprint(PUBLIC_ASSET_DIR, signature)
    paths = {item[0] for item in signature}

    def static_url(path):
        return path + "?v=" + version if own_asset_path(path) in paths else path

    return {
        "static_url": static_url,
        "locale_assets": {language: static_url("/locales/" + language + ".json") for language in ("en", "kk")},
        "import_map": {"imports": {"/" + path: static_url("/" + path)
                                    for path in sorted(paths) if path.startswith("js/")}},
    }


templates = Jinja2Templates(directory=str(TEMPLATE_DIR))
ICONS = json.loads((TEMPLATE_DIR / "icons.json").read_text(encoding="utf-8"))
TRANSLATIONS = {
    language: json.loads((PUBLIC_ASSET_DIR / f"locales/{language}.json").read_text(encoding="utf-8"))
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
    commerce_page = request.url.path.split('/')[1] in {
        'study', 'catalog', 'products', 'login', 'register', 'account', 'cart', 'checkout', 'orders', 'admin',
    }

    def translate(key, *values):
        translated = TRANSLATIONS.get(locale, {}).get(key.strip())
        text = key if translated is None else re.match(r"^\s*", key)[0] + translated + re.search(r"\s*$", key)[0]
        return re.sub(r"\{(\d+)\}", lambda match: str(values[int(match[1])]) if int(match[1]) < len(values) else match[0], text)

    return {
        **asset_context(),
        "request": request, "locale": locale, "city": city, "t": translate,
        "icon": icon, "categories": CATEGORIES, "cities": CITIES,
        "number": lambda value: f"{value:,}".replace(",", "\u00a0") if locale != "en" else f"{value:,}",
        "image_url": lambda value: "/api/image?url=" + quote(value, safe="") if value and value.startswith("https://st.europharma.kz/") else "",
        "phone_url": lambda value: "tel:" + re.sub(r"[^+\d]", "", re.split(r"[;,]", value)[0]),
        "page": "study" if commerce_page else "home",
        "user": None, "csrf": None, "cart_count": 0, "shop_products": {},
        "commerce_section": None,
        "money": lambda value: f"{value // 100:,}".replace(',', ' ') + f",{value % 100:02d} ₸",
        "query": "", "favorites": [], "favorites_only": False, "category": "all",
        "initial_state": {"page": "study" if commerce_page else "home", "city": city, "locale": locale, "items": []},
    }


def render(request, template, values=None, status_code=200):
    values = {**context(request), **(values or {})}
    values['initial_state'] = {**values['initial_state'],
        'shopProducts': values.get('shop_products', {}), 'csrf': values.get('csrf'),
        'cartCount': values.get('cart_count', 0),
        'userRole': getattr(values.get('user'), 'role', None),
        'commerceSection': values.get('commerce_section'),
        'localeAssets': values['locale_assets'],
    }
    if 'catalog_data' in values:
        values['catalog_data'] = values['initial_state']
    if isinstance(values.get('error'), str):
        values['error'] = values['t'](values['error'])
    response = templates.TemplateResponse(request=request, name=template, context=values, status_code=status_code)
    response.set_cookie("iriy_locale", values["locale"], max_age=31536000, samesite="lax")
    response.set_cookie("iriy_city", quote(values["city"], safe=""), max_age=31536000, samesite="lax")
    if values.get('csrf'):
        from .auth import set_csrf_cookie
        set_csrf_cookie(response, values['csrf'])
    return response
