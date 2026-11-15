"""Ошибки редактора сохраняют черновик, но не обходят валидацию и права."""
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup
from sqlalchemy import select

from app import shop
from app.config import ACCESS_COOKIE
from app.models import TrainingProduct, User
from test_core import account, system


def products_snapshot(factory):
    with factory() as db:
        return list(db.execute(select(TrainingProduct.id, TrainingProduct.name, TrainingProduct.description,
                                      TrainingProduct.category_id, TrainingProduct.price_tiyn)
                               .order_by(TrainingProduct.id)).all())


@pytest.fixture
def editor(system):
    client, factory = system
    bearer = account(system, name='draft_admin', admin=True)
    client.cookies.set(ACCESS_COOKIE, bearer['Authorization'].removeprefix('Bearer '))
    page = BeautifulSoup(client.get('/admin/products/new').text, 'html.parser')
    csrf = page.select_one('.study-editor input[name="csrf"]')['value']
    categories = [node['value'] for node in page.select('select[name="category_id"] option')]
    return client, factory, csrf, categories


@pytest.mark.parametrize('edit_existing', [False, True])
def test_invalid_price_preserves_editor_draft_and_correct_retry_saves(editor, edit_existing):
    client, factory, csrf, categories = editor
    baseline = products_snapshot(factory)
    original = baseline[0]
    action = '/admin/products/' + original.id if edit_existing else '/admin/products'
    category = next(value for value in categories if value != original.category_id)
    draft = {'csrf': csrf, 'name': 'Черновик <название> "42"',
             'description': 'Первая строка\n</textarea><script data-draft-test>alert(1)</script>',
             'category_id': category, 'price': '12.345'}
    response = client.post(action, data=draft, follow_redirects=False)
    assert response.status_code == 422 and 'location' not in response.headers
    page = BeautifulSoup(response.text, 'html.parser')
    form = page.select_one('.study-editor')
    assert form['action'] == action
    assert 'data-submit-once' in form.attrs and form['data-submitting-label']
    assert page.select_one('#product-form-error[role="alert"]').get_text(strip=True)
    assert form.select_one('input[name="name"]')['value'] == draft['name']
    assert form.select_one('textarea[name="description"]').get_text() == draft['description']
    assert not page.select_one('script[data-draft-test]')
    assert form.select_one('option[selected]')['value'] == category
    assert form.select_one('input[name="price"]')['value'] == draft['price']
    assert products_snapshot(factory) == baseline

    retry = client.post(action, data={**draft, 'price': '12.34'}, follow_redirects=False)
    assert retry.status_code == 303 and retry.headers['location'] == '/admin'
    with factory() as db:
        saved = db.get(TrainingProduct, original.id) if edit_existing else db.scalar(
            select(TrainingProduct).where(TrainingProduct.name == draft['name']))
        assert saved.name == draft['name'] and saved.description == draft['description']
        assert saved.category_id == category and saved.price_tiyn == 1234
    assert len(products_snapshot(factory)) == len(baseline) + (0 if edit_existing else 1)


def test_real_insert_conflict_returns_draft_409_and_retry_works(editor, monkeypatch):
    client, factory, csrf, categories = editor
    baseline = products_snapshot(factory)
    draft = {'csrf': csrf, 'name': 'Черновик после конфликта', 'description': 'Не терять описание',
             'category_id': categories[0], 'price': '21.50'}
    # Коллизия PK проходит настоящий SQLite IntegrityError -> rollback -> HTTP 409.
    with monkeypatch.context() as patch:
        patch.setattr(shop, 'uuid4', lambda: SimpleNamespace(hex=baseline[0].id.removeprefix('training-')))
        response = client.post('/admin/products', data=draft, follow_redirects=False)
    assert response.status_code == 409
    form = BeautifulSoup(response.text, 'html.parser').select_one('.study-editor')
    assert form.select_one('input[name="name"]')['value'] == draft['name']
    assert form.select_one('textarea').get_text() == draft['description']
    assert form.select_one('option[selected]')['value'] == draft['category_id']
    assert form.select_one('#product-form-error')
    assert products_snapshot(factory) == baseline
    assert client.post('/admin/products', data=draft, follow_redirects=False).status_code == 303
    assert len(products_snapshot(factory)) == len(baseline) + 1


def test_repeated_draft_is_bounded_and_invalid_input_is_not_silently_saved(editor):
    client, factory, csrf, categories = editor
    baseline = products_snapshot(factory)
    response = client.post('/admin/products', data={
        'csrf': csrf, 'name': 'N' * 501, 'description': 'D' * 6001,
        'category_id': categories[0], 'price': '1' * 100,
    })
    assert response.status_code == 422
    form = BeautifulSoup(response.text, 'html.parser').select_one('.study-editor')
    assert len(form.select_one('input[name="name"]')['value']) == 500
    assert len(form.select_one('textarea').get_text()) == 6000
    assert len(form.select_one('input[name="price"]')['value']) == 32
    assert products_snapshot(factory) == baseline


def test_csrf_and_role_failures_are_not_replaced_by_draft_editor(editor):
    client, factory, csrf, categories = editor
    baseline = products_snapshot(factory)
    draft = {'name': 'Чужой черновик', 'description': 'Не показывать редактор',
             'category_id': categories[0], 'price': '12.345'}
    csrf_denied = client.post('/admin/products', data=draft)
    assert csrf_denied.status_code == 403 and 'study-editor' not in csrf_denied.text
    with factory() as db:
        db.scalar(select(User).where(User.username == 'draft_admin')).role = 'buyer'
        db.commit()
    role_denied = client.post('/admin/products/' + baseline[0].id, data={'csrf': csrf, **draft})
    assert role_denied.status_code == 403 and 'study-editor' not in role_denied.text
    assert products_snapshot(factory) == baseline
