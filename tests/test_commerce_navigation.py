"""Полный пользовательский путь использует видимые адреса, старые закладки живы."""
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from starlette.requests import Request

from app import shop
from app.config import ACCESS_COOKIE
from app.database import get_db
from app.models import Medicine, TrainingProduct, User
from test_core import system
from registration_helpers import register_form


def form_csrf(client, path='/login'):
    document = BeautifulSoup(client.get(path).text, 'html.parser')
    return document.select_one('.study-auth input[name="csrf"]')['value']


def register(client, *, name='navigation_buyer', next_path='/account'):
    csrf = form_csrf(client, '/register')
    result = register_form(client, {
        'csrf': csrf, 'username': name, 'password': 'navigation-password', 'next': next_path,
    })
    assert result.status_code == 303, result.text
    return csrf, result


def test_canonical_registration_cart_checkout_and_account(system):
    client, _ = system
    products = client.get('/api/study/products').json()['items']
    selected_path = '/products/' + products[0]['id']
    for path in ('/catalog', '/study', '/login', '/register', selected_path):
        assert client.get(path).status_code == 200

    redirect = client.get('/cart', follow_redirects=False)
    assert redirect.status_code == 303
    target = urlsplit(redirect.headers['location'])
    assert target.path == '/login'
    assert parse_qs(target.query) == {'next': ['/cart']}
    login = BeautifulSoup(client.get(redirect.headers['location']).text, 'html.parser')
    register_link = login.select_one('.header-account-nav a[href^="/register"]')['href']
    assert parse_qs(urlsplit(register_link).query) == {'next': ['/cart']}
    registration_page = BeautifulSoup(client.get(register_link).text, 'html.parser')
    login_link = registration_page.select_one('.header-account-nav a[href^="/login"]')['href']
    assert parse_qs(urlsplit(login_link).query) == {'next': ['/cart']}

    csrf, registration = register(client, next_path=selected_path)
    assert registration.headers['location'] == selected_path
    assert client.get(selected_path).status_code == 200
    assert client.post('/cart/items', data={
        'csrf': csrf, 'product_id': products[0]['id'], 'quantity': '2',
    }, follow_redirects=False).headers['location'] == '/cart'
    line_id = client.get('/api/study/cart', headers={
        'Authorization': 'Bearer ' + client.cookies.get(ACCESS_COOKIE),
    }).json()['items'][0]['id']
    assert client.post(f'/cart/items/{line_id}', data={'csrf': csrf, 'quantity': '3'},
                       follow_redirects=False).headers['location'] == '/cart'
    cart = BeautifulSoup(client.get('/cart').text, 'html.parser')
    checkout = cart.select_one('[data-cart-checkout]')
    assert checkout['href'] == '/checkout'
    form = BeautifulSoup(client.get(checkout['href']).text, 'html.parser').select_one('[data-checkout-form]')
    assert form.select_one('#checkout-pickup option[data-address]')
    assert {field['name'] for field in form.select('[name]:not([form])')} == {'csrf', 'cart_revision'}
    assert form.select_one('#checkout-cash')['form'] == 'pickup-payment-options'
    revision = form.select_one('[name="cart_revision"]')['value']
    assert client.get('/account').status_code == 200
    client.post(f'/cart/items/{line_id}', data={'csrf': csrf, 'quantity': '4'})
    changed = client.post('/orders', data={'csrf': csrf, 'cart_revision': revision}, follow_redirects=False)
    assert changed.headers['location'] == '/checkout?changed=1'
    form = BeautifulSoup(client.get(changed.headers['location']).text, 'html.parser')
    assert form.select_one('[role="alert"]')
    revision = form.select_one('[name="cart_revision"]')['value']
    order = client.post('/orders', data={'csrf': csrf, 'cart_revision': revision}, follow_redirects=False)
    assert order.status_code == 303
    assert order.headers['location'].startswith('/orders/')
    assert client.get(order.headers['location']).status_code == 200
    assert client.get('/checkout', follow_redirects=False).headers['location'] == '/cart'
    assert client.get('/orders').status_code == 200
    assert client.get('/study/orders').status_code == 200
    assert client.get('/admin').status_code == 403
    assert client.post('/logout', data={'csrf': csrf}, follow_redirects=False).headers['location'] == '/'
    assert client.get('/account', follow_redirects=False).status_code == 303


def test_return_path_rejects_external_or_unusable_targets_without_registering(system):
    client, factory = system
    csrf = form_csrf(client, '/register')
    bad_targets = ('https://evil.example', '//evil.example', '/\\evil.example',
                   '/%2f%2fevil.example', '/%252f%252fevil.example', '/cart%0d%0aLocation:evil',
                   'javascript:alert(1)', '', '/unknown-page')
    for target in bad_targets:
        assert client.get('/login', params={'next': target}).status_code == 422
        result = client.post('/register', data={
            'csrf': csrf, 'username': 'redirect_buyer', 'password': 'navigation-password',
            'email': 'redirect@example.com', 'next': target,
        }, follow_redirects=False)
        assert result.status_code == 422
        assert 'location' not in result.headers
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 0


def test_legacy_login_keeps_canonical_destination_and_admin_is_server_checked(system):
    client, factory = system
    csrf, _ = register(client)
    assert client.post('/logout', data={'csrf': csrf}, follow_redirects=False).status_code == 303
    denied = client.post('/login', data={
        'csrf': csrf, 'username': 'navigation_buyer', 'password': 'incorrect-password', 'next': '/cart',
    }, follow_redirects=False)
    assert denied.status_code == 401
    form = BeautifulSoup(denied.text, 'html.parser').select_one('.study-auth form')
    assert form.select_one('input[name="username"]')['value'] == 'navigation_buyer'
    assert form.select_one('input[name="next"]')['value'] == '/cart'
    assert not form.select_one('input[name="password"]').get('value')
    response = client.post('/study/login', data={
        'csrf': csrf, 'username': 'navigation_buyer', 'password': 'navigation-password',
        'next': '/study/cart',
    }, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers['location'] == '/cart'
    assert client.get('/admin').status_code == 403
    with factory() as db:
        db.scalar(select(User)).role = 'admin'
        db.commit()
    assert client.get('/admin').status_code == 200
    assert client.get('/study/admin').status_code == 200


def test_site_context_only_maps_real_existing_training_products(system):
    client, factory = system
    csrf, _ = register(client)
    product = client.get('/api/study/products').json()['items'][0]
    client.post('/cart/items', data={'csrf': csrf, 'product_id': product['id'], 'quantity': 2})
    request = Request({'type': 'http', 'method': 'GET', 'path': '/', 'query_string': b'',
                       'headers': [(b'cookie', (ACCESS_COOKIE + '=' + client.cookies.get(ACCESS_COOKIE)).encode())]})
    with factory() as db:
        before = dict(db.get(Medicine, product['source_medicine_id']).data)
        context = shop.site_context(request, db)
        assert context['user'].role == 'buyer'
        assert context['cart_count'] == 2
        assert context['order_count'] == 0
        assert len(context['shop_products']) == 24
        mapped = context['shop_products'][product['source_medicine_id']]
        assert mapped == {'id': product['id'], 'name': product['name'], 'price_tiyn': product['price_tiyn']}
        assert 'password_hash' not in str(context['shop_products'])
        db.execute(delete(TrainingProduct).where(TrainingProduct.id == product['id']))
        db.commit()
        assert product['source_medicine_id'] not in shop.site_context(request, db)['shop_products']
        assert db.get(Medicine, product['source_medicine_id']).data == before


def test_authenticated_html_errors_keep_account_and_api_errors_stay_json(system):
    """403, 404 и 422 не должны визуально превращать покупателя в гостя."""
    _, factory = system
    from app.main import app

    def session():
        with factory() as db:
            yield db

    prior = dict(app.dependency_overrides)
    app.dependency_overrides[get_db] = session
    try:
        with TestClient(app) as client:
            csrf, _ = register(client, name='error_page_buyer')
            product_id = client.get('/api/study/products').json()['items'][0]['id']
            client.post('/cart/items', data={'csrf': csrf, 'product_id': product_id, 'quantity': 2})
            for path, status in (('/admin', 403), ('/products/missing', 404),
                                 ('/orders/999999999999999999999999999999', 422),
                                 ('/admin/missing-page', 404)):
                response = client.get(path)
                assert response.status_code == status
                assert response.headers['content-type'].startswith('text/html')
                header = BeautifulSoup(response.text, 'html.parser').select_one('.header-account-nav')
                assert header.select_one('a[href="/account"]').get_text(strip=True) == 'error_page_buyer'
                assert header.select_one('a[href="/cart"]')
                assert not header.select_one('a[href="/login"]')

            bearer = {'Authorization': 'Bearer ' + client.cookies.get(ACCESS_COOKIE)}
            denied = client.post('/api/study/categories', headers=bearer,
                                 json={'id': 'forbidden', 'name': 'Forbidden'})
            assert denied.status_code == 403
            assert denied.headers['content-type'].startswith('application/json')
            assert denied.json()['detail'] == 'Доступно только администратору'
            client.cookies.set(ACCESS_COOKIE, 'invalid-token')
            response = client.get('/products/missing')
            assert response.status_code == 404
            assert BeautifulSoup(response.text, 'html.parser').select_one('.header-account-nav a[href="/login"]')
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(prior)
