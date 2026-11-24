"""Проверяем собранное приложение, а не только отдельные API-роутеры."""
import pytest
from bs4 import BeautifulSoup
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import setup
from app.config import ACCESS_COOKIE
from app.database import get_db
from app.main import app
from app.models import User
from registration_helpers import register_form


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


def test_docs_are_only_in_admin_and_schema_has_unique_operations(client):
    home = BeautifulSoup(client.get('/').text, 'html.parser')
    assert not home.select_one('footer, [data-action="coursework"]')
    docs = ('/docs', '/redoc', '/openapi.json')
    links = ', '.join(f'a[href="{url}"]' for url in docs)

    def assert_private_docs():
        assert not BeautifulSoup(client.get('/').text, 'html.parser').select_one(links)
        for address in docs:
            response = client.get(address)
            assert response.status_code == 403
            assert 'no-store' in response.headers['cache-control']

    assert_private_docs()
    form = BeautifulSoup(client.get('/register').text, 'html.parser')
    assert register_form(client, {'username': 'docs_reader', 'password': 'test-docs-password',
                                  'csrf': form.select_one('input[name="csrf"]')['value']}).status_code == 303
    assert_private_docs()
    assert client.get('/admin').status_code == 403
    assert client.get('/api/study/products').status_code == 200

    with setup.SessionLocal() as db:
        db.query(User).filter_by(username='docs_reader').one().role = 'admin'
        db.commit()
    assert not BeautifulSoup(client.get('/').text, 'html.parser').select_one(links)
    admin = BeautifulSoup(client.get('/admin').text, 'html.parser')
    assert not admin.select_one('header').select_one(links)
    assert {link['href'] for link in admin.select_one('main').select(links)} == set(docs)
    for address in ('/docs', '/redoc'):
        response = client.get(address)
        assert response.status_code == 200
        assert 'no-store' in response.headers['cache-control']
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
    assert redirect.headers['location'] == '/login?next=%2Fcart'
    denied = client.post('/study/login', data={'username': 'test', 'password': 'wrong'})
    assert denied.status_code == 403
    assert 'text/html' in denied.headers['content-type']
    missing = client.get('/study/products/missing')
    assert missing.status_code == 404
    assert 'text/html' in missing.headers['content-type']


def test_private_paths_and_training_locales(client):
    for address in ('/.env', '/data/.jwt-secret', '/private_data/coursework.json', '/.git/config', '/server/data/coursework.json'):
        assert client.get(address).status_code == 404
    assert 'Product catalog' in client.get('/catalog?lang=en').text
    assert 'Тауарлар каталогы' in client.get('/catalog?lang=kk').text


def test_main_header_registration_and_authenticated_navigation(client):
    """Вход доступен с главной; её шапка отражает проверенную сервером сессию."""
    def header(path='/'):
        response = client.get(path)
        assert response.status_code == 200
        return BeautifulSoup(response.text, 'html.parser').select_one('.header-account-nav')

    guest = header()
    assert guest.select_one('a[href="/login"]').get_text(strip=True) == 'Войти'
    register_url = guest.select_one('a[href="/register"]')['href']
    form = BeautifulSoup(client.get(register_url).text, 'html.parser').select_one('.study-auth form')
    assert form.select_one('input[name="display_name"][required][autocomplete="given-name"]')
    assert form.select_one('input[name="email"][type="email"][required]')
    assert form.select_one('input[name="username"]')
    assert form.select_one('input[name="password"]')
    csrf = form.select_one('input[name="csrf"]')['value']
    credentials = {
        'csrf': csrf, 'username': 'header_buyer', 'password': 'test-header-password',
    }
    registration = {**credentials, 'email': 'header_buyer@example.com'}
    invalid = client.post(register_url, data={**registration, 'display_name': '   '})
    assert invalid.status_code == 422
    retry = client.post(register_url, data={**registration, 'username': '?', 'display_name': 'Әсем Гүл'})
    assert retry.status_code == 422
    retry_form = BeautifulSoup(retry.text, 'html.parser').select_one('.study-auth form')
    assert retry_form.select_one('input[name="display_name"]')['value'] == 'Әсем Гүл'
    assert not retry_form.select_one('input[name="password"]').get('value')
    response = register_form(client, {**credentials, 'display_name': ' Әсем   Гүл '}, register_url)
    assert response.status_code == 303

    medicine_id = client.get('/api/study/products').json()['items'][0]['source_medicine_id']
    for path in ('/', '/pharmacies?city=Кокшетау', '/medicine/' + medicine_id, '/study'):
        account = header(path)
        assert account.select_one('a[href="/account"]').get_text(strip=True) == 'Әсем Гүл'
        assert 'header_buyer' not in str(account)
        assert account.select_one('a[href="/cart"]')
        assert not account.select_one('a[href="/register"]')

    assert client.post('/logout', data={'csrf': csrf}, follow_redirects=False).status_code == 303
    assert header().select_one('a[href="/register"]')
    assert client.post('/login', data={**credentials, 'username': 'Әсем Гүл'}).status_code == 401
    assert client.post('/login', data=credentials, follow_redirects=False).status_code == 303
    profile = BeautifulSoup(client.get('/account').text, 'html.parser').select_one('.commerce-account-profile')
    assert profile.select_one('h2').get_text(strip=True) == 'Әсем Гүл'
    assert 'header_buyer' not in str(profile)
    assert 'Покупатель' not in profile.get_text()
    client.cookies.set(ACCESS_COOKIE, 'invalid-token')
    assert header().select_one('a[href="/login"]')


def test_medicine_card_has_visible_order_path_and_real_form(client):
    """Именно справочная карточка ведёт к существующему товару, без выдуманных цен."""
    product = client.get('/api/study/products').json()['items'][0]
    source_id = product['source_medicine_id']
    page = BeautifulSoup(client.get('/medicine/' + source_id).text, 'html.parser')
    panel = page.select_one('.medicine-purchase-panel')
    assert panel.select_one('.purchase-label').get_text(strip=True) == 'Цена в каталоге'
    assert panel.select_one('a.primary-button')['href'].startswith('/login?next=')
    form = BeautifulSoup(client.get('/register').text, 'html.parser').select_one('.study-auth form')
    csrf = form.select_one('input[name="csrf"]')['value']
    assert register_form(client, {
        'csrf': csrf, 'username': 'medicine_buyer', 'password': 'medicine-test-password',
    }).status_code == 303
    page = BeautifulSoup(client.get('/medicine/' + source_id).text, 'html.parser')
    form = page.select_one('.medicine-purchase-panel form')
    data = {node['name']: node['value'] for node in form.select('input[name]')}
    assert data['product_id'] == product['id']
    assert client.post(form['action'], data=data).status_code == 200
    cart = BeautifulSoup(client.get('/cart').text, 'html.parser')
    assert cart.select_one('.study-line-name a').get_text(strip=True) == product['name']
    # Серверная выдача и AJAX используют тот же блок, включая актуальный CSRF.
    fragment = BeautifulSoup(client.get('/ui/catalog?q=' + product['name']).text, 'html.parser')
    assert fragment.select_one('.has-order form[action="/cart/items"]')
    state = __import__('json').loads(fragment.select_one('.catalog-data').string)
    assert state['shopProducts'][source_id]['id'] == product['id']
    assert state['csrf']
    # Большой справочник не превращается в тысячи вымышленных товаров с ценой.
    real = BeautifulSoup(client.get('/').text, 'html.parser')
    state = __import__('json').loads(real.select_one('#iriy-state').string)
    unmatched = next(item for item in state['items'] if item['id'] not in state['shopProducts'])
    other = BeautifulSoup(client.get('/medicine/' + unmatched['id']).text, 'html.parser')
    assert other.select_one('.purchase-unavailable a')['href'] == '/catalog'
    assert not other.select_one('.purchase-price')
