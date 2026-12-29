#!/usr/bin/env python3
"""WebKit regression. Serve the real page with a stub of the public catalog, offline."""
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


PAGE = Path(__file__).with_name('store-catalog') / 'index.html'


def test_webkit():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        browser = playwright.webkit.launch(executable_path=playwright.webkit.executable_path)
        page = browser.new_page(viewport={'width': 320, 'height': 780})
        errors, terms = [], []
        page.on('pageerror', lambda error: errors.append(str(error)))

        def serve(route):
            url = urlsplit(route.request.url)
            if route.request.url == 'http://phone.test/':
                return route.fulfill(path=PAGE)
            assert (url.scheme, url.netloc, url.path) == ('https', 'itunes.apple.com', '/search')
            query = parse_qs(url.query)
            assert query['callback'] == ['catalog'] and query['entity'] == ['software']
            assert query['country'] == ['br']
            term = query['term'][0]
            terms.append(term)
            if term == 'offline':
                return route.abort()
            if term == 'timeout':
                return route.fulfill(content_type='text/javascript', body='/* no callback */')
            rows = [{'trackName': term, 'trackId': 12, 'minimumOsVersion': '16.7.16',
                     'trackViewUrl': 'https://example.invalid'},
                    {'trackName': 'Newer', 'trackId': 13, 'minimumOsVersion': '16.7.17'},
                    {'trackName': 'Duplicate', 'trackId': 12},
                    {'trackName': 'Invalid', 'trackId': -1}]
            if term == 'none':
                rows = []
            result = {'resultCount': len(rows), 'results': rows} if term != 'bad' else {}
            route.fulfill(content_type='text/javascript', body='catalog(' + json.dumps(result) + ')')

        page.route('**/*', serve)
        page.goto('http://phone.test/')
        assert not terms

        def submit(term, state):
            page.fill('#term', term)
            page.click('#go')
            page.locator('#state[data-state=' + state + ']').wait_for(timeout=16000)
            assert not page.is_disabled('#go') and not page.locator('iframe').count()
            assert page.evaluate('document.body.scrollWidth <= innerWidth')

        submit('VLC', 'ok')
        assert page.locator('.row').count() == 2
        assert page.locator('.requires').count() == 1
        assert page.locator('.row').first.locator('.requires').count() == 0
        assert page.locator('.open').first.get_attribute('href') == 'https://apps.apple.com/br/app/id12'
        submit('none', 'empty')
        assert page.locator('.row').count() == 0
        submit('bad', 'error')
        submit('offline', 'error')
        submit('timeout', 'error')
        assert '12 segundos' in page.inner_text('#state')
        page.set_viewport_size({'width': 390, 'height': 820})
        term = '<b>marca</b> & + " çã'
        submit(term, 'ok')
        assert terms[-1] == term and page.locator('.row b').first.inner_text() == term
        assert not page.locator('.row b b').count() and not errors
        browser.close()
    print('WebKit OK: response, links, iOS minimum, empty, malformed, offline, timeout and retry')


if __name__ == '__main__':
    test_webkit()
