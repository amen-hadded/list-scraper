"""Tests for list_scraper.server module: the window, served to this computer only."""

import http.client
import json
import re
import select
import threading

import pytest
import requests

from list_scraper import agent, server

from .conftest import SHOP, shop_page


@pytest.fixture
def window():
    """The address of a window that is open during the test"""
    program = server._Server(("127.0.0.1", 0), server.Window)
    program.token, program.rests, program.rounds = "secret", {}, {}
    threading.Thread(target=program.serve_forever, args=(0.05,), daemon=True).start()
    yield program
    program.shutdown()
    program.server_close()


def ask(window, method="GET", path="/", order=None, **headers):
    connection = http.client.HTTPConnection("127.0.0.1", window.server_address[1], timeout=10)
    connection.request(method, path, None if order is None else json.dumps(order),
                       {name.replace("_", "-"): value for name, value in headers.items()})
    answer = connection.getresponse()
    body = answer.read().decode()
    connection.close()
    return answer, body


def read(window, **order):
    answer, body = ask(window, "POST", "/read", order, X_Token="secret")
    assert answer.status == 200
    return [json.loads(line) for line in body.splitlines()]


def test_page_and_its_files(window):
    answer, page = ask(window)
    assert answer.status == 200 and 'content="secret"' in page
    assert "script-src 'self'" in answer.headers["Content-Security-Policy"]
    # Nothing comes from the internet, and nothing is written in the page itself
    assert not re.search(r"https?://(?![^\"]*\" data-word)|<style|\sstyle=|\son\w+=", page)
    for name in re.findall(r'(?:href|src)="([^"]+)"', page):
        assert ask(window, path=f"/{name}")[0].status == 200
    scripts = [path.name for path in server.FOLDER.glob("*.js")]
    for name in scripts:
        for other in re.findall(r'from "\./([^"]+)"', (server.FOLDER / name).read_text(encoding="utf-8")):
            assert other in scripts


def test_both_languages_say_the_same_things():
    words = (server.FOLDER / "words.js").read_text(encoding="utf-8")
    english, french = words.split("\n  fr: {")
    keys = [re.findall(r'^    "?([\w ]+?)"?: ', part, re.M) for part in (english, french)]
    assert len(keys[0]) > 50 and keys[0] == keys[1]
    assert len(set(keys[0])) == len(keys[0])  # of two sentences with the same name, only one is ever said


def test_the_page_says_nothing_unknown():
    words = (server.FOLDER / "words.js").read_text(encoding="utf-8")
    keys = set(re.findall(r'^    "?([\w ]+?)"?: ', words, re.M))
    page = (server.FOLDER / "index.html").read_text(encoding="utf-8")
    used = set(re.findall(r'data-word="([^"]+)"', page))
    for script in server.FOLDER.glob("*.js"):
        used |= set(re.findall(r'\bsay\("([^"]+)"', script.read_text(encoding="utf-8")))
    assert len(used) > 50 and used <= keys


def test_choices_keep_their_value_once_written_in_words():
    page = (server.FOLDER / "index.html").read_text(encoding="utf-8")
    ratings = re.search(r'<select id="rated">.*?</select>', page, re.S)[0]
    assert re.findall(r"<option([^>]*)>([^<]*)</option>", ratings) == [
        (' value="0" data-word="anyRating"', ""), (' value="3"', ""), (' value="3.5"', ""), (' value="4"', ""), (' value="4.5"', "")]


@pytest.mark.parametrize("path", ["/server.py", "/../server.py", "/..%2fserver.py", "/page/", "/nothing.js", "//etc/passwd"])
def test_nothing_else_is_served(window, path):
    assert ask(window, path=path)[0].status == 404


@pytest.mark.parametrize("headers", [
    {},                                                             # another program
    {"X_Token": "wrong"},
    {"X_Token": "secret", "Origin": "https://bad.test"},            # a site open in the same browser
    {"X_Token": "secret", "Host": "bad.test"},                      # a name that leads to this computer
])
def test_requests_from_elsewhere_are_refused(window, web, headers):
    answer, _ = ask(window, "POST", "/read", {"url": SHOP}, **headers)
    assert answer.status == 403
    assert web.asked == []


def test_a_refusal_waits_for_the_whole_request(window):
    """Windows may cut the connection otherwise, and lose the answer."""
    connection = http.client.HTTPConnection("127.0.0.1", window.server_address[1], timeout=10)
    connection.putrequest("POST", "/read")
    connection.putheader("Content-Length", "2")
    connection.endheaders()
    assert not select.select([connection.sock], [], [], 0.2)[0]
    connection.send(b"{}")
    assert connection.getresponse().status == 403
    connection.close()


def test_reads_a_list_page_by_page(window, web):
    web[SHOP] = shop_page(range(1, 11), '<a rel="next" href="?page=2">Next</a>')
    web[SHOP + "?page=2"] = shop_page(range(11, 21), '<a rel="next" href="?page=3">Next</a>')
    first, second, end = (event for event in read(window, url=SHOP, count=15) if event["what"] != "wait")
    assert (first["number"], len(first["items"]), len(second["items"])) == (1, 10, 10)
    assert end == {"what": "end", "why": "enough", "detail": ""}

    # Going on: the list is looked for at the same place
    web[SHOP + "?page=3"] = shop_page([21])
    events = read(window, url=second["following"], following=True, count=15)
    page = next(event for event in events if event["what"] == "page")
    assert [item["title"] for item in page["items"]] == ["Laptop number 21, 144 Hz"]


def test_a_closed_site_waits_for_the_answer_of_the_person(window, web, monkeypatch):
    monkeypatch.setattr(agent, "find_browser", lambda: "chrome")
    order = {"url": "www.amazon.co.uk", "search": "laptop", "round": 1, "beside": ["www.amazon.co.uk", "a b", 3]}
    web["https://www.amazon.co.uk"] = 403
    web["https://www.scan.co.uk/search?q=laptop"] = shop_page(range(1, 6))
    assert read(window, **order)[-1] == {"what": "end", "why": "refused", "detail": "403", "confirm": True}
    page, end = pages(read(window, **order, answer="elsewhere")) + [read(window, **order, answer="elsewhere")[-1]]
    assert page["elsewhere"] == "www.scan.co.uk" and "confirm" not in end
    # Another list of the page that was read, and not of the site that was asked for
    web.asked.clear()
    read(window, **{**order, "url": page["url"]}, here=True, list=2)
    assert "https://www.amazon.co.uk" not in web.asked


def test_search_puts_aside_what_does_not_match(window, web):
    web[SHOP] = shop_page(range(1, 11)).replace("Laptop number 4", "Bag for laptop 4")
    page = next(event for event in read(window, url=SHOP, search="laptop") if event["what"] == "page")
    assert page["aside"] == [3]


@pytest.mark.parametrize("order, why", [
    ({"url": "iphone 17"}, "not an address"),
    ({"url": SHOP + "/missing"}, "missing"),
    ({"url": SHOP, "card": "div["}, "card"),
    ({"url": SHOP + "/bug"}, "broken"),
    ({}, "not an address"),
])
def test_says_what_went_wrong(window, web, order, why):
    web[SHOP] = shop_page(range(5))
    web[SHOP + "/bug"] = PermissionError("something that nobody thought of")
    assert read(window, **order)[-1]["why"] == why


def test_order_that_is_not_one(window):
    for body in ("[1, 2]", "nonsense"):
        connection = http.client.HTTPConnection("127.0.0.1", window.server_address[1], timeout=10)
        connection.request("POST", "/read", body, {"X-Token": "secret"})
        assert connection.getresponse().status == 400
        connection.close()


def pages(events):
    return [event for event in events if event["what"] == "page"]


def test_says_when_the_next_page_is_only_supposed(window, web):
    web[SHOP] = shop_page(range(1, 13))
    page, end = read(window, url=SHOP, count=50)
    assert not page["sure"] and page["following"] == SHOP + "?page=2" and end["why"] == "all"
    # The reader asks for it: it is looked for, and nothing is found
    assert read(window, url=page["following"], following=True)[-1]["why"] in ("all", "lost")

    web[SHOP] = shop_page(range(1, 13), '<a rel="next" href="?page=2">Next</a>')
    page = read(window, url=SHOP, count=12)[0]
    assert page["sure"] and page["following"] == SHOP + "?page=2"


def test_reads_a_page_given_by_hand(window, web):
    """Copied or saved by a person, from a site that accepts only people."""
    copied = shop_page(range(1, 6)).replace('href="/', 'href="https://shop.test/')
    page, end = read(window, url=SHOP, page=copied)
    assert len(page["items"]) == 5 and web.asked == []
    assert read(window, url=SHOP, page="<p>Hello</p>")[-1]["why"] in ("no list", "nothing")


def test_adds_what_the_texts_say_and_what_changed(window, web):
    web[SHOP] = shop_page(range(1, 6)).replace("Laptop", "Lenovo 16 Go RAM laptop")
    items = pages(read(window, url=SHOP))[0]["items"]
    assert items[0]["features"] == {"brand": "Lenovo", "memory": "16 GB"} and "was" not in items[0]
    web[SHOP] = shop_page(range(1, 6)).replace("Laptop", "Lenovo 16 Go RAM laptop").replace("1 003", "1 000")
    items = pages(read(window, url=SHOP))[0]["items"]
    assert [item.get("was") for item in items] == [None, None, 1003.99, None, None]


def test_makes_files(window):
    order = {"columns": [["title", "Titre"], ["amount", "Montant"]], "rows": [["Écran", 99.5]]}
    assert ask(window, "POST", "/save", {**order, "kind": "csv", "french": True}, X_Token="secret")[1] == "\ufeffTitre;Montant\r\nÉcran;99,5\r\n"
    assert json.loads(ask(window, "POST", "/save", {**order, "kind": "json"}, X_Token="secret")[1]) == [{"title": "Écran", "amount": 99.5}]
    for wrong in ({}, {**order, "kind": "exe"}, {"kind": "csv", "columns": [], "rows": []}):
        assert ask(window, "POST", "/save", wrong, X_Token="secret")[0].status == 400


def test_exchange_rates_are_asked_for_once_a_day(window, monkeypatch):
    asked = []

    class Answer:
        def raise_for_status(self):
            pass

        def json(self):
            return {"rates": {"EUR": 1, "TND": 3.4, "XXX": 0}, "time_last_update_unix": 1_798_243_200}

    monkeypatch.setattr(requests, "get", lambda url, **_: asked.append(url) or Answer())
    for _ in range(2):
        said = json.loads(ask(window, "POST", "/rates", {}, X_Token="secret")[1])
        assert said["rates"] == {"EUR": 1, "TND": 3.4} and said["date"] == "2026-12-26"
    assert len(asked) == 1


def test_no_exchange_rates_without_internet(window, monkeypatch):
    def fail(url, **_):
        raise requests.ConnectionError()

    monkeypatch.setattr(requests, "get", fail)
    assert ask(window, "POST", "/rates", {}, X_Token="secret")[0].status == 503
