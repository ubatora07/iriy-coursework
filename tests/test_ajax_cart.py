"""Cookie + CSRF корзина отвечает AJAX JSON и сохраняет обычные формы."""
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from bs4 import BeautifulSoup
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import ACCESS_COOKIE, CSRF_COOKIE, JWT_SECRET
from app.models import CartItem, User
from registration_helpers import register_form
from test_core import system

AJAX = {'Accept': 'application/json'}


def sign_in(client, name='ajax_buyer'):
    form = BeautifulSoup(client.get('/register').text, 'html.parser')
    csrf = form.select_one('input[name="csrf"]')['value']
    response = register_form(client, {
        'csrf': csrf, 'username': name, 'password': 'local-ajax-password',
    })
    assert response.status_code == 303
    return csrf


def rows(factory):
    with factory() as db:
        return list(db.execute(select(CartItem.id, CartItem.user_id, CartItem.product_id, CartItem.quantity)
                               .order_by(CartItem.id)).all())


@pytest.fixture
def buyer(system):
    client, factory = system
    csrf = sign_in(client)
    products = client.get('/api/study/products').json()['items']
    return client, factory, csrf, products


def test_ajax_add_update_delete_return_calculated_cart_without_redirect(buyer):
    client, factory, csrf, products = buyer
    first, second = products[:2]
    added = client.post('/cart/items', headers=AJAX, data={
        'csrf': csrf, 'product_id': first['id'], 'quantity': 2,
    }, follow_redirects=False)
    assert added.status_code == 200 and 'location' not in added.headers
    data = added.json()
    assert set(data) == {'ok', 'cartCount', 'cart', 'csrf'}
    assert data['ok'] is True and data['csrf'] == csrf
    assert data['cartCount'] == 2
    assert data['cart']['total_tiyn'] == first['price_tiyn'] * 2
    line = data['cart']['items'][0]
    assert set(line) == {'id', 'quantity', 'subtotal_tiyn', 'product'}
    assert line['product'] == {key: first[key] for key in ('id', 'name', 'price_tiyn')}
    assert line['subtotal_tiyn'] == first['price_tiyn'] * 2
    line_id = line['id']
    # Совместимый адрес использует тот же JSON-контракт и объединяет одинаковый товар.
    repeated = client.post('/study/cart/items', headers=AJAX, data={
        'csrf': csrf, 'product_id': first['id'], 'quantity': 1,
    }).json()
    assert repeated['cartCount'] == 3 and len(repeated['cart']['items']) == 1
    assert repeated['cart']['items'][0]['id'] == line_id
    another = client.post('/cart/items', headers=AJAX, data={
        'csrf': csrf, 'product_id': second['id'], 'quantity': 1,
    }).json()
    assert another['cartCount'] == 4
    assert another['cart']['total_tiyn'] == first['price_tiyn'] * 3 + second['price_tiyn']
    updated = client.post(f'/cart/items/{line_id}', headers=AJAX, data={'csrf': csrf, 'quantity': 5}).json()
    assert updated['cartCount'] == 6
    assert updated['cart']['total_tiyn'] == first['price_tiyn'] * 5 + second['price_tiyn']
    # REST API сохраняет полный прежний CartRead, без оболочки AJAX и без усечения snapshot.
    api = client.get('/api/study/cart', headers={'Authorization': 'Bearer ' + client.cookies.get(ACCESS_COOKIE)}).json()
    assert set(api) == {'items', 'total_tiyn'} and 'snapshot' in api['items'][0]['product']
    removed = client.post(f'/cart/items/{line_id}/delete', headers=AJAX, data={'csrf': csrf}).json()
    assert removed['cartCount'] == 1 and removed['cart']['total_tiyn'] == second['price_tiyn']
    last_id = removed['cart']['items'][0]['id']
    emptied = client.post(f'/cart/items/{last_id}/delete', headers=AJAX, data={'csrf': csrf}).json()
    assert emptied['cartCount'] == 0 and emptied['cart'] == {'items': [], 'total_tiyn': 0}
    assert rows(factory) == []


def test_ajax_validation_csrf_and_origin_errors_do_not_mutate_cart(buyer):
    client, factory, csrf, products = buyer
    baseline = rows(factory)
    for quantity in (0, 100, 'abc', '2.5', ''):
        response = client.post('/cart/items', headers=AJAX, data={
            'csrf': csrf, 'product_id': products[0]['id'], 'quantity': quantity,
        })
        assert response.status_code == 422
        assert isinstance(response.json()['detail'], str)
        assert rows(factory) == baseline
    for path in ('/cart/items/not-a-number', '/cart/items/0', '/cart/items/999999999999999999999999/delete'):
        response = client.post(path, headers=AJAX, data={'csrf': csrf, 'quantity': 1})
        assert response.status_code == 422 and isinstance(response.json()['detail'], str)
        assert rows(factory) == baseline
    for supplied_csrf, extra_headers in (('', {}), ('forged', {}), (csrf, {'Origin': 'https://other.example'})):
        response = client.post('/cart/items', headers={**AJAX, **extra_headers}, data={
            'csrf': supplied_csrf, 'product_id': products[0]['id'], 'quantity': 1,
        })
        assert response.status_code == 403 and response.headers['content-type'].startswith('application/json')
        assert rows(factory) == baseline
    missing = client.post('/cart/items', headers=AJAX, data={
        'csrf': csrf, 'product_id': 'training-missing-product', 'quantity': 1,
    })
    assert missing.status_code == 404 and missing.json()['detail']
    assert rows(factory) == baseline


@pytest.mark.parametrize('session_kind', ['absent', 'invalid', 'expired'])
def test_ajax_requires_current_cookie_session_for_every_mutation(buyer, session_kind):
    client, factory, csrf, products = buyer
    client.post('/cart/items', data={'csrf': csrf, 'product_id': products[0]['id'], 'quantity': 2})
    baseline = rows(factory)
    line_id = baseline[0].id
    with factory() as db:
        user = db.scalar(select(User).where(User.username == 'ajax_buyer'))
        now = datetime.now(timezone.utc)
        expired = jwt.encode({'sub': str(user.id), 'ver': user.token_version, 'kind': 'access',
                              'iat': now - timedelta(hours=1), 'exp': now - timedelta(minutes=1)},
                             JWT_SECRET, algorithm='HS256')
    client.cookies.clear()
    client.cookies.set(CSRF_COOKIE, csrf)
    if session_kind != 'absent':
        client.cookies.set(ACCESS_COOKIE, expired if session_kind == 'expired' else 'invalid-token')
    for path, data in (('/cart/items', {'product_id': products[0]['id'], 'quantity': 1}),
                       (f'/cart/items/{line_id}', {'quantity': 9}), (f'/cart/items/{line_id}/delete', {})):
        response = client.post(path, headers=AJAX, data={'csrf': csrf, **data}, follow_redirects=False)
        assert response.status_code == 401 and 'location' not in response.headers
        assert response.json()['loginUrl'] == '/login?next=%2Fcart'
        assert response.json()['detail']
        assert rows(factory) == baseline


def test_ajax_foreign_line_is_404_and_does_not_modify_another_users_cart(buyer):
    client, factory, csrf, products = buyer
    own = client.post('/cart/items', headers=AJAX, data={
        'csrf': csrf, 'product_id': products[0]['id'], 'quantity': 2,
    }).json()['cart']['items'][0]['id']
    baseline = rows(factory)
    with TestClient(client.app) as other:
        other_csrf = sign_in(other, name='other_ajax_buyer')
        for path, values in ((f'/cart/items/{own}', {'quantity': 7}), (f'/cart/items/{own}/delete', {})):
            response = other.post(path, headers=AJAX, data={'csrf': other_csrf, **values})
            assert response.status_code == 404 and response.json()['detail']
            assert rows(factory) == baseline


@pytest.mark.parametrize('prefix', ['', '/study'])
def test_regular_and_legacy_forms_keep_303_fallback(buyer, prefix):
    client, factory, csrf, products = buyer
    added = client.post(prefix + '/cart/items', data={
        'csrf': csrf, 'product_id': products[0]['id'], 'quantity': 1,
    }, follow_redirects=False)
    assert added.status_code == 303 and added.headers['location'] == '/cart'
    identifier = rows(factory)[0].id
    for path, values in ((f'/cart/items/{identifier}', {'quantity': 3}),
                         (f'/cart/items/{identifier}/delete', {})):
        response = client.post(prefix + path, headers={'Accept': 'text/html,application/json;q=0'},
                               data={'csrf': csrf, **values}, follow_redirects=False)
        assert response.status_code == 303 and response.headers['location'] == '/cart'
    assert rows(factory) == []
