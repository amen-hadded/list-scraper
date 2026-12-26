"""A web made of prepared pages, so that no test needs the network."""

import io

import pytest
import requests

from list_scraper import scraper

SHOP = "https://shop.test/list"
MENU = "<ul>" + "".join(f'<li><a href="/m{i}">Menu {i}</a></li>' for i in range(40)) + "</ul>"


def shop_page(numbers, extra=""):
    """A page with a big menu and one card per number, made of three blocks"""
    cards = "".join(f"""
        <div class="item"><div class="left"><a href="/p/{n}"><img src="/i/{n}.jpg"></a></div>
        <div class="middle"><h2><a href="/p/{n}">Laptop number {n}, 144 Hz</a></h2>
          <span title="4,5 sur 5"></span></div>
        <div class="right"><del>2 000,00 €</del> <span class="price">1 {n:03d}<i>,99</i> €</span></div>
        </div>""" for n in numbers)
    return f'<html><body>{MENU}<div class="list">{cards}</div>{extra}</body></html>'


def shop_data(numbers):
    """The same entries, as the scripts of a site receive them"""
    return [{"id": n, "name": f"Laptop number {n}, 144 Hz", "slug": str(n), "url": f"/p/{n}", "inStock": True,
             "price": {"current": 1000 + n + 0.99, "previous": 2000, "currency": "EUR"},
             "images": [{"src": f"/i/{n}.jpg"}], "rating": {"average": 4.5, "count": 12}} for n in numbers]


class Web:
    """
    Address -> answer, or a list of answers given one after the other

    An answer is a text, a status, an exception, (address after redirections, type,
    body), or a dict with "status", "headers" and "body".
    """

    def __init__(self):
        self.pages = {}
        self.asked = []    # every address that was requested, in order
        self.waits = []    # every pause longer than nothing, in seconds
        self.sent = {}     # the headers of the last request
        self.forms = []    # what was sent with a request, when it was a form

    def __setitem__(self, url, answer):
        self.pages[url] = answer

    def get(self, session, url, headers=None, **_):
        self.asked.append(url)
        self.sent = {**session.headers, **(headers or {})}
        answer = self.pages.get(url, 404)
        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        if isinstance(answer, Exception):
            raise answer
        response = requests.Response()
        response.url = url
        response.headers["Content-Type"] = "text/html; charset=utf-8"
        if isinstance(answer, dict):
            response.headers.update(answer.get("headers", {}))
            response.status_code, body = answer.get("status", 200), answer.get("body", "")
        else:
            response.status_code, body = (answer, "") if isinstance(answer, int) else (200, answer)
        if not isinstance(body, (str, bytes)):
            response.url, response.headers["Content-Type"], body = body  # address after redirections, type, body
        response.raw = io.BytesIO(body.encode() if isinstance(body, str) else body)
        return response


@pytest.fixture(autouse=True)
def empty_folder(tmp_path_factory, monkeypatch):
    """The program keeps what it remembers in a folder of the tests, not in that of the person who runs them"""
    for name in ("LOCALAPPDATA", "XDG_DATA_HOME", "HOME"):
        monkeypatch.setenv(name, str(tmp_path_factory.mktemp("remembered")))


@pytest.fixture
def web(monkeypatch):
    web = Web()

    really_pause = scraper.ListScraper._pause

    def pause(self, seconds):
        if seconds > 0:
            web.waits.append(seconds)
        really_pause(self, 0)

    def post(session, url, data=None, **options):
        web.forms.append(data)
        return web.get(session, url, **options)

    monkeypatch.setattr(requests.Session, "get", lambda session, url, **options: web.get(session, url, **options))
    monkeypatch.setattr(requests.Session, "post", post)
    monkeypatch.setattr(scraper.ListScraper, "_pause", pause)
    monkeypatch.setattr(scraper, "_sites", {})
    return web
