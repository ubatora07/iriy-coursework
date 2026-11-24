"""Обычные GET-страницы и HTML-фрагмент поиска из тех же Jinja-шаблонов."""
import re
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import catalog, shop
from app.database import get_db
from app.models import Medicine
from app.integrations.pharmacies import pharmacy_snapshot
from app.rendering import CATEGORIES, preferences, render

router = APIRouter()
HTML_ERRORS = {"content": {"text/html": {"schema": {"type": "string"}}}}
TOPIC_LABELS = ['Насморк и уход за носом', 'Головная боль', 'Температура', 'Аллергия', 'Боль в горле', 'Кашель', 'Простуда']


class CatalogQuery(BaseModel):
    """Одинаковые проверяемые фильтры для полной страницы и HTML-фрагмента."""
    q: str = Field(default='', max_length=200)
    category: Literal['all', 'cold', 'pain', 'vitamins', 'allergy', 'care', 'other'] = 'all'
    prescription: Literal['all', 'otc', 'rx'] = 'all'
    sort: Literal['source', 'name'] = 'source'
    photos_only: Literal['', 'true', '1', 'false', '0'] = ''
    favorites: str | None = Field(default=None, max_length=120000)
    page: int = Field(default=1, ge=1, le=10000)
    medicine: str | None = Field(default=None, max_length=120)
    city: str | None = Field(default=None, description="Город интерфейса")
    lang: str | None = Field(default=None, description="Язык интерфейса (ru, kk, en)")


def catalog_context(request, db, params):
    query, category, prescription, sort = params.q, params.category, params.prescription, params.sort
    photos = params.photos_only in ('1', 'true')
    favorites_only = params.favorites is not None
    favorites = list(dict.fromkeys((params.favorites or '').split(',')))[:1000] if favorites_only else []
    page = params.page
    options = dict(q=query, category=category, page=page, page_size=24,
                   prescription=prescription, photos_only=photos,
                   favorite_ids=favorites if favorites_only else None, sort=sort)
    result = catalog.search_medicines(db, **options)
    page = result['page']
    shelves = []
    if category == 'all' and not query.strip() and not favorites_only:
        for group in CATEGORIES[1:] + [{'id': 'other', 'label': 'Другие товары'}]:
            part = catalog.search_medicines(db, **{**options, 'category': group['id'], 'page': 1, 'page_size': 16})
            if part['total']:
                shelves.append({**group, **part})
    labels = []
    normalized = catalog.normalize(query)
    for index, (pattern, _) in enumerate(catalog.TOPICS):
        for found in re.finditer(r'(?:^|\s)(?:' + pattern + r')(?=\s|$)', normalized):
            if not re.search(r'(?:^|\s)(?:нет|без|не|no|without|not)$', normalized[:found.start()].rstrip()):
                labels.append(TOPIC_LABELS[index])
                break
    title = 'Ваше избранное' if favorites_only else 'Результаты поиска' if query.strip() else next((item['label'] for item in CATEGORIES if item['id'] == category), 'Другие товары') if category != 'all' else 'Лекарства и всё для здоровья'
    current = dict(q=query, category=category, prescription=prescription, photos_only='true' if photos else '', sort=sort)
    if favorites_only:
        current['favorites'] = ','.join(favorites)

    def catalog_url(**changes):
        values = {**current, **changes}
        values = {key: str(value).lower() if isinstance(value, bool) else value for key, value in values.items() if value is not None}
        return '/?' + urlencode({key: value for key, value in values.items() if value != '' or key == 'favorites'})

    all_visible = {item['id']: item for item in result['items']}
    for group in shelves:
        all_visible.update({item['id']: item for item in group['items']})
    locale, city = preferences(request)
    initial = dict(page='home', query=query, category=category, prescription=prescription,
                   photosOnly=photos, favoritesOnly=favorites_only, sort=sort, pageNumber=page,
                   city=city, locale=locale, items=list(all_visible.values()))
    return dict(items=result['items'], total=result['total'], page_number=page,
                shown=min(page*24, result['total']), query=query, category=category,
                prescription=prescription, photos_only=photos, sort=sort,
                favorites=favorites, favorites_only=favorites_only, shelves=shelves,
                intent_labels=labels, catalog_title=title, catalog_url=catalog_url,
                catalog_count=db.scalar(select(func.count()).select_from(Medicine)),
                catalog_data=initial, initial_state=initial, page='home',
                **shop.site_context(request, db))


@router.get('/', response_class=HTMLResponse, responses={422: HTML_ERRORS})
def home(request: Request, query: Annotated[CatalogQuery, Query()], db: Session = Depends(get_db)):
    return render(request, 'home.html', catalog_context(request, db, query))


@router.get('/ui/catalog', include_in_schema=False, response_class=HTMLResponse)
def catalog_fragment(request: Request, query: Annotated[CatalogQuery, Query()], db: Session = Depends(get_db)):
    return render(request, 'catalog.html', catalog_context(request, db, query))


@router.get('/ui/suggestions', include_in_schema=False)
def suggestions(q: str = Query('', max_length=200), db: Session = Depends(get_db)):
    return catalog.search_medicines(db, q=q, page_size=4) if q.strip() else {'items': [], 'total': 0}


@router.get('/pharmacies', response_class=HTMLResponse, responses={404: HTML_ERRORS, 422: HTML_ERRORS})
def pharmacies(request: Request, query: Annotated[CatalogQuery, Query()], db: Session = Depends(get_db)):
    values = catalog_context(request, db, query)
    _, city = preferences(request)
    # Постоянный снимок доступен без внешнего запроса. JS добавляет карту/геопозицию.
    data = pharmacy_snapshot(db, city)
    values.update(page='pharmacies', pharmacy_data=data, pharmacy_items=data.get('items', [])[:30])
    values['initial_state']['page'] = 'pharmacies'
    identifier = query.medicine
    if identifier:
        medicine = catalog.medicine_dict(catalog.get_medicine(db, identifier))
        values['pharmacy_medicine'] = medicine
        values['initial_state']['pharmacyMedicine'] = medicine
    return render(request, 'home.html', values)


@router.get('/medicine/{identifier}', response_class=HTMLResponse, responses={404: HTML_ERRORS, 422: HTML_ERRORS})
def medicine(request: Request, identifier: str, db: Session = Depends(get_db)):
    item = catalog.medicine_dict(catalog.get_medicine(db, identifier))
    locale, city = preferences(request)
    return render(request, 'medicine.html', {'page': 'medicine', 'medicine': item,
        **shop.site_context(request, db),
        'initial_state': {'page': 'medicine', 'city': city, 'locale': locale, 'items': [item]}})
