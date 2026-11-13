"""Проверяем собранное приложение, а не только отдельные API-роутеры."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import setup
from app.database import get_db
from app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    engine = create_engine('sqlite:///' + (tmp_path / 'pages.sqlite3').as_posix(), connect_args={'check_same_thread': False})
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(setup, 'engine', engine)
    monkeypatch.setattr(setup, 'SessionLocal', factory)
    def session():
        with factory() as db:
            yield db
    app.dependency_overrides[get_db] = session
    try:
        with TestClient(app) as browser:
            yield browser
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_real_ssr_and_no_javascript_category(client):
    response = client.get('/?category=vitamins')
    assert response.status_code == 200
    assert 'medicine-card' in response.text
    assert 'Магне' in response.text or 'Витамин' in response.text
    assert client.get('/pharmacies?city=Кокшетау').status_code == 200
    # Отсутствующее избранное и включённое пустое избранное — разные состояния.
    assert 'medicine-card' in client.get('/ui/catalog').text
    assert 'class="medicine-card' not in client.get('/ui/catalog?favorites=').text
    for path in ('/?page=0', '/?page=wrong', '/ui/catalog?q=' + 'x' * 201,
                 '/?prescription=invalid', '/?category=invalid'):
        assert client.get(path).status_code == 422


def test_docs_local_assets_and_unique_operations(client):
    for address in ('/docs', '/redoc'):
        response = client.get(address)
        assert response.status_code == 200
        assert '/vendor/api-docs/' in response.text
        assert 'cdn.jsdelivr.net' not in response.text
    assert client.get('/vendor/api-docs/swagger-ui-bundle.js').status_code == 200
    assert client.get('/vendor/api-docs/redoc.standalone.js').status_code == 200
    schema = client.get('/openapi.json').json()
    operations = [data['operationId'] for path in schema['paths'].values() for data in path.values() if isinstance(data, dict) and 'operationId' in data]
    assert len(operations) == len(set(operations))
    assert '/api/users/me' in schema['paths']


def test_html_errors_and_login_redirect(client):
    redirect = client.get('/study/cart', follow_redirects=False)
    assert redirect.status_code == 303
    assert redirect.headers['location'] == '/study/login'
    denied = client.post('/study/login', data={'username': 'test', 'password': 'wrong'})
    assert denied.status_code == 403
    assert 'text/html' in denied.headers['content-type']
    missing = client.get('/study/products/missing')
    assert missing.status_code == 404
    assert 'text/html' in missing.headers['content-type']


def test_private_paths_and_training_locales(client):
    for address in ('/.env', '/data/.jwt-secret', '/private_data/coursework.json', '/.git/config', '/server/data/coursework.json'):
        assert client.get(address).status_code == 404
    assert 'Training section' in client.get('/study?lang=en').text
    assert 'Оқу бөлімі' in client.get('/study?lang=kk').text
