"""Точка входа: один FastAPI-сервер отдаёт страницы, API и публичные ресурсы."""
from contextlib import asynccontextmanager
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, Depends
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from sqlalchemy.orm import Session

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / '.env')

from app.database import get_db
from app.setup import initialize_database
from app.models import Medicine
from app.catalog import medicine_dict
from app.routers import api, study, pages, reference


@asynccontextmanager
async def lifespan(application):
    initialize_database()
    yield


app = FastAPI(
    title='Ирий — справочник и учебный каталог',
    description='Настоящие справочные сведения и отдельные учебные заказы с условными ценами.',
    version='1.0.0',
    docs_url=None,
    redoc_url=None,
    lifespan=lifespan,
)
app.include_router(api.router)
app.include_router(study.router)
app.include_router(reference.router)
app.include_router(pages.router)


@app.get('/docs', include_in_schema=False)
def swagger():
    from fastapi.openapi.docs import get_swagger_ui_html
    return get_swagger_ui_html(
        openapi_url='/openapi.json', title='Ирий — Swagger API',
        swagger_js_url='/vendor/api-docs/swagger-ui-bundle.js',
        swagger_css_url='/vendor/api-docs/swagger-ui.css',
        swagger_favicon_url='/favicon.svg',
    )


@app.get('/redoc', include_in_schema=False)
def redoc():
    from fastapi.openapi.docs import get_redoc_html
    return get_redoc_html(
        openapi_url='/openapi.json', title='Ирий — ReDoc API',
        redoc_js_url='/vendor/api-docs/redoc.standalone.js',
        redoc_favicon_url='/favicon.svg', with_google_fonts=False,
    )


@app.exception_handler(StarletteHTTPException)
async def readable_error(request, error):
    """На странице оставляем HTML, в API — предсказуемый JSON и HTTP-статус."""
    if error.status_code in (302, 303, 307, 308) and error.headers and error.headers.get('Location'):
        from fastapi.responses import RedirectResponse
        return RedirectResponse(error.headers['Location'], status_code=error.status_code)
    if request.url.path.startswith('/study'):
        from app.rendering import render
        from app.auth import csrf_for_page, set_csrf_cookie
        csrf = csrf_for_page(request)
        response = render(request, 'study/error.html', {
            'error': str(error.detail), 'status': error.status_code,
            'user': None, 'csrf': csrf,
        }, status_code=error.status_code)
        set_csrf_cookie(response, csrf)
        return response
    return JSONResponse({'detail': error.detail}, status_code=error.status_code, headers=error.headers)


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
