"""Реальный справочник аптек из SQLite и необязательное обновление OpenStreetMap."""

import asyncio
import ipaddress
import json
import math
import os
import time
import unicodedata
from datetime import datetime, timezone
from urllib.parse import urlencode, urlsplit

from sqlalchemy import delete, select
from pydantic import BaseModel, ConfigDict, Field, StrictStr, ValidationError, field_validator, model_validator
from pydantic_core import PydanticCustomError

from app.config import DATA_DIR
from app.models import Pharmacy
from .common import IntegrationError, fetch_limited

CITIES = {
    "Алматы": {"relationId": 2465058, "aliases": ["almaty", "алма-ата"]},
    "Астана": {"relationId": 3087155, "aliases": ["astana", "нур-султан", "nur-sultan"]},
    "Шымкент": {"relationId": 3389772, "aliases": ["shymkent", "чимкент"]},
    "Кокшетау": {"relationId": 21173378, "aliases": ["көкшетау", "kokshetau"]},
    "Қызылорда": {"relationId": 4621411, "aliases": ["кызылорда", "kyzylorda", "qyzylorda"], "usePolygon": True},
}
IMPORT_DIR = DATA_DIR / "imports"
REFRESH_FILE = DATA_DIR / "pharmacy-refresh.json"
public_queue = asyncio.Lock()
last_geocode = 0
refresh_metadata = {}


def normalize_city(value):
    candidate = unicodedata.normalize("NFKC", str(value or "")).strip()
    if not candidate or len(candidate) > 100 or any(ord(char) < 32 for char in candidate):
        raise IntegrationError("Выберите город Казахстана.", 400, "INVALID_CITY")
    for city, definition in CITIES.items():
        if candidate.casefold() == city.casefold() or candidate.casefold() in definition["aliases"]:
            return city
    return candidate


def numeric(value):
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return math.nan


class PharmacyQuery(BaseModel):
    """Параметры реального справочника. Пустые координаты означают их отсутствие."""
    model_config = ConfigDict(str_strip_whitespace=True, allow_inf_nan=False)
    city: StrictStr = Field(min_length=1, max_length=100, description="Название города Казахстана")
    lat: float | None = Field(default=None, ge=-90, le=90, description="Широта, указывается вместе с долготой")
    lon: float | None = Field(default=None, ge=-180, le=180, description="Долгота, указывается вместе с широтой")
    radius: float | None = Field(default=None, gt=0, le=50000, description="Радиус поиска в метрах; требует координаты")

    @field_validator("lat", "lon", "radius", mode="before")
    @classmethod
    def empty_coordinate(cls, value):
        return None if value == "" else value

    @field_validator("city")
    @classmethod
    def plain_city(cls, value):
        if any(ord(char) < 32 for char in value):
            raise ValueError("Недопустимые символы города")
        return value

    @model_validator(mode="after")
    def coordinate_pair(self):
        if (self.lat is None) != (self.lon is None):
            raise PydanticCustomError("invalid_coordinates", "Некорректные координаты.")
        if self.radius is not None and self.lat is None:
            raise PydanticCustomError("invalid_radius", "Радиус требует координаты.")
        return self


def validate(city, lat=None, lon=None, radius=None):
    try:
        query = PharmacyQuery(city=city, lat=lat, lon=lon, radius=radius)
    except ValidationError as error:
        first = error.errors()[0]
        field = first["loc"][0] if first["loc"] else ""
        if field == "city":
            raise IntegrationError("Выберите город Казахстана.", 400, "INVALID_CITY") from None
        if field == "radius" or first["type"] == "invalid_radius":
            raise IntegrationError("Радиус должен быть от 1 до 50 000 метров и требует координаты.", 400, "INVALID_RADIUS") from None
        raise IntegrationError("Некорректные координаты.", 400, "INVALID_COORDINATES") from None
    return normalize_city(query.city), query.lat, query.lon, query.radius


def distance_km(from_lat, from_lon, to_lat, to_lon):
    a = (math.sin(math.radians(to_lat - from_lat) / 2) ** 2 +
         math.cos(math.radians(from_lat)) * math.cos(math.radians(to_lat)) *
         math.sin(math.radians(to_lon - from_lon) / 2) ** 2)
    return 6371.0088 * 2 * math.atan2(math.sqrt(a), math.sqrt(max(0, 1 - a)))


def position(item):
    center = item.get("center") or {}
    lat, lon = numeric(item.get("lat", center.get("lat"))), numeric(item.get("lon", center.get("lon")))
    if lat is None or lon is None or not math.isfinite(lat) or not math.isfinite(lon):
        return None
    return {"lat": lat, "lon": lon} if abs(lat) <= 90 and abs(lon) <= 180 else None


def inside_geometry(lon, lat, geometry):
    def in_ring(ring):
        inside = False
        previous = ring[-1]
        for current in ring:
            xi, yi = current[:2]
            xj, yj = previous[:2]
            if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
                inside = not inside
            previous = current
        return inside

    polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
    return any(rings and in_ring(rings[0]) and not any(in_ring(hole) for hole in rings[1:]) for rings in polygons)


def safe_website(value):
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    try:
        parsed = urlsplit(value if "://" in value else "https://" + value)
        host = (parsed.hostname or "").lower()
        if (parsed.scheme not in ("http", "https") or parsed.username or parsed.password
                or not host or host == "localhost" or host.endswith((".local", ".localhost", ".internal"))):
            return None
        try:
            if not ipaddress.ip_address(host).is_global:
                return None
        except ValueError:
            # Одно число или короткий IPv4 браузер может превратить в локальный адрес.
            if all(char in "0123456789.xabcdef" for char in host) or "." not in host:
                return None
        return parsed.geturl()
    except ValueError:
        return None


def normalize_osm_pharmacy(element):
    tags = element.get("tags") or {}
    point = position(element)
    if tags.get("amenity") != "pharmacy" or element.get("type") not in ("node", "way", "relation") or not point:
        return None
    kind, identifier = element["type"], element["id"]
    item = {"id": f"osm:{kind}:{identifier}",
            "name": tags.get("name:ru") or tags.get("name") or tags.get("brand") or "Аптека (название не указано в OSM)",
            "address": tags.get("addr:full") or ", ".join(filter(None, [tags.get("addr:street") or tags.get("addr:place"), tags.get("addr:housenumber")])) or "Адрес не указан в OpenStreetMap",
            **point, "openNow": True if tags.get("opening_hours") == "24/7" else None,
            "sourceUrl": f"https://www.openstreetmap.org/{kind}/{identifier}",
            "mapUrl": f"https://2gis.kz/geo/{point['lon']},{point['lat']}"}
    for key, value in (("phone", tags.get("contact:phone") or tags.get("phone")),
                       ("hours", tags.get("opening_hours")),
                       ("website", safe_website(tags.get("contact:website") or tags.get("website")))):
        if value:
            item[key] = value
    return item


def read_metadata(city):
    if city in refresh_metadata:
        return dict(refresh_metadata[city])
    try:
        saved = json.loads(REFRESH_FILE.read_text(encoding="utf-8"))
        if city in saved:
            return saved[city]
    except (OSError, ValueError):
        pass
    if city == "Кокшетау":
        supplied = json.loads((IMPORT_DIR / "kokshetau-user-pharmacies.json").read_text(encoding="utf-8-sig"))
        return {"provider": "mixed", "complete": False, "updatedAt": supplied.get("updatedAt"), "sourceUrl": supplied.get("sourceUrl")}
    saved = json.loads((IMPORT_DIR / "pharmacies-cache.json").read_text(encoding="utf-8-sig"))
    return {key: value for key, value in saved.get("cities", {}).get(city, {}).items() if key != "items"}


def is_stale(metadata):
    try:
        timestamp = datetime.fromisoformat(metadata.get("fetchedAt") or metadata["updatedAt"])
        return (datetime.now(timezone.utc) - timestamp).total_seconds() > 6 * 3600
    except (ValueError, TypeError, KeyError):
        return True


def pharmacy_snapshot(db, city="Кокшетау", lat=None, lon=None, radius=None):
    """Этот же helper использует HTML-страница: ей не нужен HTTP-запрос к себе."""
    city, lat, lon, radius = validate(city, lat, lon, radius)
    items = [dict(row.data) for row in db.scalars(select(Pharmacy).where(Pharmacy.city == city))]
    metadata = read_metadata(city)
    if not metadata and not items:
        raise IntegrationError("Для этого города пока нет сохранённого справочника аптек.", 404, "CITY_BOUNDARY_NOT_FOUND")
    if lat is not None:
        for item in items:
            point = position(item)
            if point:
                item["distanceKm"] = round(distance_km(lat, lon, point["lat"], point["lon"]), 3)
        if radius is not None:
            items = [item for item in items if item.get("distanceKm", math.inf) <= radius / 1000]
        items.sort(key=lambda item: (item.get("distanceKm", math.inf), item["name"].casefold()))
    else:
        items.sort(key=lambda item: item["name"].casefold())
    stale = metadata.get("provider") != "mixed" and is_stale(metadata)
    source = "Предоставленный список, координаты OpenStreetMap" if metadata.get("provider") == "mixed" else "OpenStreetMap"
    area = f"аптеки в границах {city} и радиусе {radius / 1000:g} км" if radius else f"выборка аптек в границах {city}"
    freshness = ("Актуальная полнота не подтверждена; используется сохранённый снимок." if stale else
                 "Выборка получена без отсечения результатов." if metadata.get("complete") else
                 "Выборка неполная: действуют ограничения источника или отсутствуют координаты.")
    coverage = f"{source}: {area}. Сохранённые данные на {metadata.get('updatedAt', 'неизвестную дату')}. {freshness} Полнота списка действующих аптек не гарантируется. Цены и наличие уточняйте в аптеке."
    return {"provider": metadata.get("provider", "openstreetmap"), "items": items, "total": len(items),
            "complete": bool(metadata.get("complete") and not stale), "coverage": coverage,
            "updatedAt": metadata.get("updatedAt"), "sourceUrl": metadata.get("sourceUrl")}


async def json_request(url, *, client=None, method="GET", data=None):
    try:
        raw, _ = await fetch_limited(url, maximum=8 * 1024 * 1024, timeout=40,
                                    method=method, data=data, headers={"Accept": "application/json"}, client=client,
                                    allowed_hosts=("nominatim.openstreetmap.org", "maps.mail.ru", "overpass-api.de", "overpass.kumi.systems"))
        return json.loads(raw)
    except ValueError:
        raise IntegrationError("Источник вернул некорректные данные.") from None


async def refresh_pharmacy_city(db, city, *, client=None):
    """Вызывается только при IRII_REFRESH_OSM=1. Не подменяет список пользователя."""
    global last_geocode
    city = normalize_city(city)
    if city == "Кокшетау":
        return
    async with public_queue:
        definition = {**CITIES.get(city, {}), **read_metadata(city)}
        if not definition or definition.get("usePolygon") and not definition.get("geometry"):
            await asyncio.sleep(max(0, 1.1 - (time.monotonic() - last_geocode)))
            last_geocode = time.monotonic()
            relation = definition.get("relationId")
            params = ({"osm_ids": f"R{relation}", "format": "jsonv2", "polygon_geojson": "1"} if relation else
                      {"q": city + ", Казахстан", "format": "jsonv2", "countrycodes": "kz", "limit": "5", "addressdetails": "1", "polygon_geojson": "1"})
            found = await json_request("https://nominatim.openstreetmap.org/" + ("lookup?" if relation else "search?") + urlencode(params), client=client)
            match = next((item for item in found if item.get("osm_type") == "relation" and item.get("addresstype", item.get("type")) in ("city", "town", "municipality", "administrative")), None)
            if not match:
                raise IntegrationError("Для этого города не найдена граница в OpenStreetMap.", 404, "CITY_BOUNDARY_NOT_FOUND")
            definition["relationId"] = int(match["osm_id"])
            if match.get("geojson", {}).get("type") in ("Polygon", "MultiPolygon"):
                definition.update(geometry=match["geojson"], bbox=[float(value) for value in match["boundingbox"]])
            if definition.get("usePolygon") and not definition.get("geometry"):
                raise IntegrationError("У города пока нет пригодной границы в источнике.", 404, "CITY_BOUNDARY_NOT_FOUND")
        geometry, bbox = definition.get("geometry"), definition.get("bbox")
        selector = (f"nwr({bbox[0]},{bbox[2]},{bbox[1]},{bbox[3]})" if geometry else
                    f"rel({definition['relationId']});map_to_area->.city;.city out ids;nwr(area.city)")
        query = f'[out:json][timeout:25];{selector}["amenity"="pharmacy"];out center tags;'
        endpoint = os.getenv("OVERPASS_URL") or "https://maps.mail.ru/osm/tools/overpass/api/interpreter"
        raw = await json_request(endpoint, method="POST", data={"data": query}, client=client)
        if raw.get("remark") or not isinstance(raw.get("elements"), list):
            raise IntegrationError("Источник вернул неполную выборку. Сохранённые данные не заменены.", 502, "INCOMPLETE_UPSTREAM")
        if not geometry and not any(item.get("type") == "area" for item in raw["elements"]):
            raise IntegrationError("В источнике пока нет пригодной границы выбранного города.", 404, "CITY_BOUNDARY_NOT_FOUND")
        source = [item for item in raw["elements"] if item.get("tags", {}).get("amenity") == "pharmacy"]
        if geometry:
            source = [item for item in source if not position(item) or inside_geometry(position(item)["lon"], position(item)["lat"], geometry)]
        items = {item["id"]: item for element in source if (item := normalize_osm_pharmacy(element))}
        now = datetime.now(timezone.utc).isoformat()
        metadata = {"provider": "openstreetmap", "complete": len(items) == len(source),
                    "updatedAt": raw.get("osm3s", {}).get("timestamp_osm_base") or now, "fetchedAt": now,
                    "sourceUrl": f"https://www.openstreetmap.org/relation/{definition['relationId']}",
                    "relationId": definition["relationId"]}
        if geometry:
            metadata.update(geometry=geometry, bbox=bbox)
        # Одна транзакция заменяет только выбранный город, после полной проверки ответа.
        db.execute(delete(Pharmacy).where(Pharmacy.city == city))
        db.add_all([Pharmacy(city=city, source_id=item["id"], data=item) for item in items.values()])
        db.commit()
        refresh_metadata[city] = metadata
        try:
            persisted = json.loads(REFRESH_FILE.read_text(encoding="utf-8")) if REFRESH_FILE.exists() else {}
            persisted[city] = metadata
            REFRESH_FILE.write_text(json.dumps(persisted, ensure_ascii=False), encoding="utf-8")
        except (OSError, ValueError):
            pass


async def search_pharmacies(db, city, lat=None, lon=None, radius=None):
    city, lat, lon, radius = validate(city, lat, lon, radius)
    if os.getenv("IRII_REFRESH_OSM") == "1" and city != "Кокшетау" and is_stale(read_metadata(city)):
        try:
            await refresh_pharmacy_city(db, city)
        except IntegrationError:
            # Сетевой сбой не уничтожает рабочий снимок; его возраст виден в coverage.
            if not db.scalar(select(Pharmacy.id).where(Pharmacy.city == city).limit(1)):
                raise
    return pharmacy_snapshot(db, city, lat, lon, radius)
