"""Завершаем регистрацию кодом из перехваченного письма, без сети."""
from unittest.mock import patch

from bs4 import BeautifulSoup

from app import mail_delivery
from app.config import ACCESS_COOKIE


def register_api(client, credentials):
    email = credentials['username'] + '@example.com'
    with patch.object(mail_delivery, 'send_registration_code', autospec=True) as sender:
        start = client.post('/api/auth/register', json={**credentials, 'email': email})
    assert start.status_code == 202, start.text
    recipient, code = sender.call_args.args
    assert recipient == email
    return client.post('/api/auth/register/verify', json={
        'registration_id': start.json()['registration_id'], 'code': code,
    })


def register_form(client, fields, url='/register'):
    email = fields['username'] + '@example.com'
    with patch.object(mail_delivery, 'send_registration_code', autospec=True) as sender:
        start = client.post(url, data={**fields, 'email': email}, follow_redirects=False)
    assert start.status_code == 303, start.text
    assert not client.cookies.get(ACCESS_COOKIE)
    recipient, code = sender.call_args.args
    assert recipient == email
    page = BeautifulSoup(client.get(start.headers['location']).text, 'html.parser')
    form = page.select_one('input[autocomplete="one-time-code"]').find_parent('form')
    confirmation = {node['name']: node.get('value', '') for node in form.select('input[name]')}
    return client.post(form['action'], data={**confirmation, 'code': code}, follow_redirects=False)
