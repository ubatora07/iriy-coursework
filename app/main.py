"""Точка входа: один FastAPI-сервер отдаёт страницы, API и публичные ресурсы."""
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from dotenv import load_dotenv
from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from sqlalchemy.orm import Session

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / '.env')

from app.database import get_db
from app.auth import page_user
from app.schemas import validation_message, validation_reason
from app.setup import initialize_database
from app.models import Medicine
from app.catalog import medicine_dict
from app.shop import site_context
from app.rendering import own_asset_path
from app.routers import api, study, pages, reference


@asynccontextmanager
async def lifespan(application):
    initialize_database()
    yield


app = FastAPI(
    title='Ирий — справочник лекарств и аптек',
    description='Поиск лекарств и аптек Казахстана, каталог товаров, корзина и история заказов.',
    version='1.0.0',
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)
app.include_router(api.router)
app.include_router(study.router)
app.include_router(study.canonical_router)
app.include_router(reference.router)
app.include_router(pages.router)


@app.middleware('http')
async def revalidate_own_assets(request, call_next):
    response = await call_next(request)
    if request.url.path in ('/docs', '/redoc', '/openapi.json'):
        response.headers['Cache-Control'] = 'private, no-store'
    elif own_asset_path(request.url.path) and response.status_code in (200, 206, 304):
        response.headers['Cache-Control'] = 'no-cache, must-revalidate'
    return response


def docs_admin(request: Request, db: Session = Depends(get_db)):
    page_user(request, db, admin=True)


docs_router = APIRouter(dependencies=[Depends(docs_admin)], include_in_schema=False)


@docs_router.get('/openapi.json')
def openapi_schema():
    return JSONResponse(app.openapi())


@docs_router.get('/docs')
def swagger():
    from fastapi.openapi.docs import get_swagger_ui_html
    return get_swagger_ui_html(
        openapi_url='/openapi.json', title='Ирий — Swagger API',
        swagger_js_url='/vendor/api-docs/swagger-ui-bundle.js',
        swagger_css_url='/vendor/api-docs/swagger-ui.css',
        swagger_favicon_url='/favicon.svg',
    )


@docs_router.get('/redoc')
def redoc():
    from fastapi.openapi.docs import get_redoc_html
    return get_redoc_html(
        openapi_url='/openapi.json', title='Ирий — ReDoc API',
        redoc_js_url='/vendor/api-docs/redoc.standalone.js',
        redoc_favicon_url='/favicon.svg', with_google_fonts=False,
    )


app.include_router(docs_router)


def commerce_page(path):
    return (path.startswith('/study') or path in ('/catalog', '/login', '/register', '/logout', '/account', '/cart', '/checkout', '/orders', '/admin')
            or path.startswith(('/register/', '/products/', '/cart/', '/orders/', '/admin/')))


def reference_page(path):
    return path in ('/', '/pharmacies', '/ui/catalog') or path.startswith('/medicine/')


def error_page_context(request):
    """Повторно читаем только навигацию; ошибка страницы не завершает вход пользователя."""
    provider = request.app.dependency_overrides.get(get_db, get_db)
    resource = provider()
    if isinstance(resource, Session):
        return site_context(request, resource)
    # Основная зависимость get_db — sync generator. Закрываем краткую сессию и при ошибке.
    with contextmanager(lambda: resource)() as db:
        return site_context(request, db)


@app.exception_handler(StarletteHTTPException)
async def readable_error(request, error):
    """На странице оставляем HTML, в API — предсказуемый JSON и HTTP-статус."""
    if error.status_code in (302, 303, 307, 308) and error.headers and error.headers.get('Location'):
        from fastapi.responses import RedirectResponse
        return RedirectResponse(error.headers['Location'], status_code=error.status_code)
    if commerce_page(request.url.path) or reference_page(request.url.path):
        from app.rendering import render
        from app.auth import set_csrf_cookie
        navigation = error_page_context(request)
        response = render(request, 'study/error.html', {
            **navigation,
            'error': str(error.detail), 'status': error.status_code,
            'reference_error': reference_page(request.url.path),
        }, status_code=error.status_code)
        set_csrf_cookie(response, navigation['csrf'])
        return response
    return JSONResponse({'detail': error.detail}, status_code=error.status_code, headers=error.headers)


@app.exception_handler(RequestValidationError)
async def readable_validation_error(request, error):
    if commerce_page(request.url.path) or reference_page(request.url.path):
        return await readable_error(request, StarletteHTTPException(422, validation_message(error)))
    details = [{"loc": item["loc"], "type": item["type"], "msg": validation_reason(item)} for item in error.errors()]
    return JSONResponse({"detail": details}, status_code=422)


@app.get('/data/catalog.json', include_in_schema=False)
def legacy_catalog(db: Session = Depends(get_db)):
    """Совместимость карточек чата: данные читаются из той же SQLite, что и поиск."""
    return [medicine_dict(item) for item in db.query(Medicine).all()]


# Монтируем конкретные каталоги. private_data и data через HTTP недоступны.
public = BASE_DIR / 'public'
app.mount('/static', StaticFiles(directory=public), name='static')
app.mount('/public', StaticFiles(directory=public), name='public')
for folder in ('js', 'vendor', 'images', 'pharmacy-logos', 'locales'):
    app.mount('/' + folder, StaticFiles(directory=public / folder), name=folder)
app.mount('/course', StaticFiles(directory=BASE_DIR / 'Курс', html=True), name='course')


@app.get('/style.css', include_in_schema=False)
def stylesheet():
    from fastapi.responses import FileResponse
    return FileResponse(public / 'style.css', media_type='text/css')


@app.get('/study.css', include_in_schema=False)
def study_stylesheet():
    from fastapi.responses import FileResponse
    return FileResponse(public / 'study.css', media_type='text/css')


@app.get('/favicon.svg', include_in_schema=False)
def favicon():
    from fastapi.responses import FileResponse
    return FileResponse(public / 'favicon.svg', media_type='image/svg+xml')
