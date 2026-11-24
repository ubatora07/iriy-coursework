from unittest.mock import Mock

import pytest
from bs4 import BeautifulSoup
from sqlalchemy import select

from app import auth, mail_delivery, setup
from app.config import ACCESS_COOKIE
from app.models import PendingRegistration, User
from test_core import csrf, system


REGISTER = '/api/auth/register'
VERIFY = REGISTER + '/verify'
RESEND = REGISTER + '/resend'
CREDENTIALS = {'username': 'mail_buyer', 'password': 'mail-test-password'}
EMAIL = 'buyer@example.com'


@pytest.fixture
def sender(monkeypatch):
    sender = Mock()
    monkeypatch.setattr(mail_delivery, 'send_registration_code', sender)
    return sender


def start(client, sender):
    response = client.post(REGISTER, json={**CREDENTIALS, 'email': EMAIL})
    assert response.status_code == 202, response.text
    assert set(response.json()) == {'email', 'registration_id'}
    assert response.json()['email'] == EMAIL
    recipient, code = sender.call_args.args
    assert recipient == EMAIL and len(code) == 6 and code.isascii() and code.isdigit()
    return response.json()['registration_id'], code


def test_only_verified_code_creates_account(system, sender):
    client, factory = system
    for fields in (CREDENTIALS, {**CREDENTIALS, 'email': 'missing-at-sign'}):
        assert client.post(REGISTER, json=fields).status_code == 422
    sender.assert_not_called()
    identifier, code = start(client, sender)
    sender.assert_called_once()
    with factory() as db:
        pending = db.get(PendingRegistration, identifier)
        assert pending.code_digest != code and pending.password_hash != CREDENTIALS['password']
        assert db.scalar(select(User)) is None
    assert client.post('/api/auth/token', data=CREDENTIALS).status_code == 401
    wrong_code = f'{(int(code) + 1) % 1000000:06}'
    assert client.post(VERIFY, json={'registration_id': identifier, 'code': wrong_code}).status_code == 422
    assert client.post(VERIFY, json={'registration_id': identifier, 'code': code}).status_code == 201
    assert client.post(VERIFY, json={'registration_id': identifier, 'code': code}).status_code == 410
    assert client.post('/api/auth/token', data=CREDENTIALS).status_code == 200
    with factory() as db:
        assert db.scalar(select(User)).email == EMAIL
        assert db.get(PendingRegistration, identifier) is None


def test_registration_resend_cooldown_and_wrong_attempts(system, sender):
    client, factory = system
    identifier, code = start(client, sender)
    assert client.post(RESEND, json={'registration_id': identifier}).status_code == 429
    assert client.post(REGISTER, json={**CREDENTIALS, 'email': EMAIL}).status_code == 429
    sender.assert_called_once()
    with factory() as db:
        db.get(PendingRegistration, identifier).sent_at -= 61
        db.commit()
    resend = client.post(RESEND, json={'registration_id': identifier})
    assert resend.status_code == 202 and sender.call_count == 2
    identifier = resend.json()['registration_id']
    new_code = sender.call_args.args[1]
    assert code != new_code
    for status in (422, 422, 422, 422, 429):
        assert client.post(VERIFY, json={'registration_id': identifier, 'code': code}).status_code == status
    assert client.post(VERIFY, json={'registration_id': identifier, 'code': new_code}).status_code == 429
    with factory() as db:
        assert db.scalar(select(User)) is None


def test_expired_code_cannot_create_user(system, sender):
    client, factory = system
    identifier, code = start(client, sender)
    with factory() as db:
        db.get(PendingRegistration, identifier).expires_at = 0
        db.commit()
    assert client.post(VERIFY, json={'registration_id': identifier, 'code': code}).status_code == 410
    with factory() as db:
        assert db.scalar(select(User)) is None


def test_web_form_keeps_destination_and_allows_retry_after_bad_code(system, sender):
    client, _ = system
    token = csrf(client, '/register')
    fields = {'csrf': token, 'next': '/cart', 'display_name': 'Анна', **CREDENTIALS}
    missing_email = client.post('/register', data=fields)
    assert missing_email.status_code == 422
    sender.assert_not_called()
    response = client.post('/register', data={**fields, 'email': EMAIL}, follow_redirects=False)
    assert response.status_code == 303
    assert 'httponly' in response.headers['set-cookie'].lower()
    verification = client.get(response.headers['location'])
    assert verification.status_code == 200 and EMAIL in verification.text
    recipient, code = sender.call_args.args
    assert recipient == EMAIL
    assert client.post('/register/verify', data={'code': code}).status_code == 403
    data = {'csrf': token, 'next': '/cart'}
    wrong_code = f'{(int(code) + 1) % 1000000:06}'
    invalid = client.post('/register/verify', data={**data, 'code': wrong_code})
    assert invalid.status_code == 422
    form = BeautifulSoup(invalid.text, 'html.parser').select_one('form[action="/register/verify"]')
    assert form.select_one('input[name="next"]')['value'] == '/cart'
    assert client.post('/register/resend', data=data).status_code == 429 and sender.call_count == 1
    assert not client.cookies.get(ACCESS_COOKIE)
    complete = client.post('/register/verify', data={**data, 'code': code}, follow_redirects=False)
    assert complete.status_code == 303 and complete.headers['location'] == '/cart'
    assert client.cookies.get(ACCESS_COOKIE)


def test_failed_delivery_can_be_retried_without_creating_account(system, sender):
    client, factory = system
    sender.side_effect = mail_delivery.RegistrationMailError('Не удалось отправить письмо.')
    assert client.post(REGISTER, json={**CREDENTIALS, 'email': EMAIL}).status_code == 503
    with factory() as db:
        assert db.scalar(select(User)) is None
    sender.side_effect = None
    identifier, code = start(client, sender)
    with factory() as db:
        db.get(PendingRegistration, identifier).sent_at -= 61
        db.commit()
    sender.side_effect = mail_delivery.RegistrationMailError()
    assert client.post(RESEND, json={'registration_id': identifier}).status_code == 503
    assert client.post(VERIFY, json={'registration_id': identifier, 'code': code}).status_code == 201


def test_existing_account_without_email_can_log_in_after_upgrade(system, sender):
    client, factory = system
    with factory() as db:
        db.add(User(username='old_buyer', display_name='Старый аккаунт',
                    password_hash=auth.hash_password(CREDENTIALS['password'])))
        db.commit()
        conn = db.connection()
        conn.exec_driver_sql('DROP INDEX ix_users_email')
        conn.exec_driver_sql('ALTER TABLE users DROP COLUMN email')
        conn.exec_driver_sql('DROP TABLE pending_registrations')
        conn.exec_driver_sql('PRAGMA user_version=3')
        db.commit()
    setup.initialize_database()
    setup.initialize_database()
    assert client.post('/api/auth/token', data={**CREDENTIALS, 'username': 'old_buyer'}).status_code == 200
    sender.assert_not_called()
    with factory() as db:
        assert db.scalar(select(User)).email is None
