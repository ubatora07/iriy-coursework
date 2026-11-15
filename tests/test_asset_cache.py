"""Новый HTML должен обновлять весь JS-граф даже при тёплом браузерном кэше."""
import json
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup

from app import rendering
from test_pages import client


def test_content_change_updates_every_own_module_and_css(tmp_path, monkeypatch):
    public = tmp_path / 'public'
    (public / 'js').mkdir(parents=True)
    (public / 'vendor').mkdir()
    (public / 'locales').mkdir()
    (public / 'js/app.js').write_text("import './details.js'", encoding='utf-8')
    details = public / 'js/details.js'
    details.write_text("export const panel = 'old'", encoding='utf-8')
    (public / 'style.css').write_text('body { color: blue }', encoding='utf-8')
    (public / 'vendor/vendor.js').write_text('vendor', encoding='utf-8')
    (public / 'locales/en.json').write_text('{"Войти":"Sign in"}', encoding='utf-8')
    (public / 'locales/kk.json').write_text('{"Войти":"Кіру"}', encoding='utf-8')
    monkeypatch.setattr(rendering, 'PUBLIC_ASSET_DIR', public)

    before = rendering.asset_context()
    old_urls = before['import_map']['imports']
    assert rendering.asset_context()['import_map'] == before['import_map']
    assert before['static_url']('/vendor/vendor.js') == '/vendor/vendor.js'
    assert before['static_url']('/.env') == '/.env'
    assert before['static_url']('/locales/unknown.json') == '/locales/unknown.json'

    details.write_text("export const panel = 'new panel'", encoding='utf-8')
    after = rendering.asset_context()
    new_urls = after['import_map']['imports']
    assert old_urls.keys() == new_urls.keys() == {'/js/app.js', '/js/details.js'}
    assert all(old_urls[path] != new_urls[path] for path in new_urls)
    versions = {urlsplit(url).query for url in new_urls.values()}
    versions.add(urlsplit(after['static_url']('/style.css')).query)
    assert len(versions) == 1
    assert before['static_url']('/style.css') != after['static_url']('/style.css')

    # Изменение vendor не обновляет наши URL; запись того же контента тоже стабильна.
    (public / 'vendor/vendor.js').write_text('vendor changed', encoding='utf-8')
    details.write_text("export const panel = 'new panel'", encoding='utf-8')
    assert rendering.asset_context()['import_map'] == after['import_map']
    (public / 'style.css').write_text('body { color: green }', encoding='utf-8')
    before_dictionary = rendering.asset_context()
    assert before_dictionary['import_map'] != after['import_map']
    (public / 'locales/kk.json').write_text('{"Войти":"Кіру","Корзина":"Себет"}', encoding='utf-8')
    after_dictionary = rendering.asset_context()
    assert after_dictionary['import_map'] != before_dictionary['import_map']
    assert all(after_dictionary['locale_assets'][language] != before_dictionary['locale_assets'][language]
               for language in ('en', 'kk'))
    assert urlsplit(after_dictionary['locale_assets']['kk']).query == urlsplit(
        after_dictionary['import_map']['imports']['/js/app.js']).query


def test_ssr_versions_import_graph_and_revalidates_own_assets(client):
    response = client.get('/catalog')
    document = BeautifulSoup(response.text, 'html.parser')
    import_map = document.select_one('script[type="importmap"]')
    imports = json.loads(import_map.string)['imports']
    entry = document.select_one('script[type="module"][src]')['src']
    assert entry == imports['/js/app.js']
    assert response.text.index('type="importmap"') < response.text.index('type="module"')
    assert {'/js/details.js', '/js/commerce.js', '/js/dialogs.js'} <= imports.keys()
    versions = {parse_qs(urlsplit(url).query)['v'][0] for url in imports.values()}
    assert len(versions) == 1
    styles = [link['href'] for link in document.select('link[rel="stylesheet"]')]
    assert all(parse_qs(urlsplit(url).query).get('v') == list(versions)
               for url in styles if not url.startswith('/vendor/'))
    assert all('?' not in url for url in styles if url.startswith('/vendor/'))
    state = json.loads(document.select_one('#iriy-state').string)
    dictionaries = state['localeAssets']
    assert dictionaries.keys() == {'en', 'kk'}
    assert all(urlsplit(url).path == '/locales/' + language + '.json'
               and parse_qs(urlsplit(url).query)['v'] == list(versions)
               for language, url in dictionaries.items())

    for path in (entry, imports['/js/details.js'], '/js/details.js', '/static/js/details.js',
                 '/public/js/details.js', *dictionaries.values(), '/locales/en.json', '/static/locales/kk.json',
                 '/public/locales/en.json', *[url for url in styles if not url.startswith('/vendor/')]):
        asset = client.get(path)
        assert asset.status_code == 200
        assert asset.headers['cache-control'] == 'no-cache, must-revalidate'
        cached = client.get(path, headers={'If-None-Match': asset.headers['etag']})
        # StaticFiles handles conditional requests; FileResponse root CSS stays HTTP 200.
        assert cached.status_code in (200, 304)
        assert cached.headers['cache-control'] == 'no-cache, must-revalidate'

    vendor = client.get('/vendor/leaflet.js')
    assert vendor.status_code == 200
    assert 'no-cache' not in vendor.headers.get('cache-control', '')
