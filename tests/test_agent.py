"""Tests for list_scraper.agent module: what is decided when a site gives nothing."""

import json

import pytest

from list_scraper import agent, scraper
from list_scraper.agent import Agent, other_sites, search_address
from list_scraper.files import own_folder
from list_scraper.popup import Closed

from .conftest import SHOP, shop_page

AMAZON = "https://www.amazon.co.uk/"
SCAN = "https://www.scan.co.uk/search?q=laptop"
CHECK = {"status": 202, "headers": {"x-amzn-waf-action": "challenge"}}
CONTINUE = """<html><title>Amazon.co.uk</title><body><h4>Click the button below to continue shopping</h4>
    <form action="/errors/validateCaptcha"><button>Continue shopping</button></form></body></html>"""


@pytest.fixture(autouse=True)
def browser(monkeypatch):
    """No window is ever opened by the tests"""
    monkeypatch.setattr(agent, "find_browser", lambda: "chrome")
    monkeypatch.setattr(agent, "LOOK_EVERY", 0)


def show(monkeypatch, *screens):
    """A window that shows these pages one after the other, then is closed. Returns the addresses that it opened."""
    opened, left = [], list(screens)

    class Window:
        def __init__(self, url, stop=None):
            opened.append(url)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def look(self):
            if not left:
                raise Closed()
            return left.pop(0)

        def go(self, url):
            opened.append(url)

    monkeypatch.setattr(agent, "Popup", Window)
    return opened


def first(reader, *order):
    return next(reader.pages(*order), None)


def test_a_site_that_answers_is_read_as_usual(web):
    web[SHOP] = shop_page(range(1, 11), '<a rel="next" href="?page=2">Next</a>')
    web[SHOP + "?page=2"] = shop_page(range(11, 16))
    reader = Agent()
    pages = list(reader.pages(SHOP))
    assert [(page.number, len(page.items)) for page in pages] == [(1, 10), (2, 5)]
    assert reader.elsewhere is None and not reader.is_for_people


def test_a_closed_site_is_left_for_another_one(web):
    web[AMAZON], web[SCAN] = CHECK, shop_page(range(1, 11))
    reader = Agent()
    assert len(first(reader, AMAZON, "laptop").items) == 10
    assert reader.elsewhere == "www.scan.co.uk" and reader.searched
    assert web.asked.count(AMAZON) == 1  # it is not asked again


def test_asks_the_person_first_when_there_is_one(web):
    web[AMAZON], web[SCAN] = CHECK, shop_page(range(1, 11))
    reader = Agent(asks=True)
    assert first(reader, AMAZON, "laptop") is None
    assert (reader.ended, reader.is_for_people) == ("check", True) and SCAN not in web.asked
    reader = Agent(asks=True, answer="elsewhere")
    assert first(reader, AMAZON, "laptop") and reader.elsewhere == "www.scan.co.uk"
    assert web.asked.count(AMAZON) == 1


def test_can_stay_on_the_site(web):
    web[AMAZON], web[SCAN] = CHECK, shop_page(range(1, 11))
    reader = Agent(stays=True)
    assert first(reader, AMAZON, "laptop") is None and reader.ended == "check" and SCAN not in web.asked


def test_two_sites_are_never_replaced_by_the_same_one(web):
    web[AMAZON] = web["https://www.argos.co.uk/"] = CHECK
    web[SCAN] = shop_page(range(1, 11))
    taken = {}
    assert first(Agent(taken=taken), AMAZON, "laptop")
    assert first(Agent(taken=taken), "https://www.argos.co.uk/", "laptop") is None


def test_the_person_answers_the_site(web, monkeypatch):
    results = AMAZON + "s?k=laptop"
    screen = shop_page(range(1, 11), '<a rel="next" href="/s?k=laptop&amp;page=2">Next</a>')
    opened = show(monkeypatch, *[(results, CONTINUE)] * 5, *[(results, screen)] * 3)
    reader = Agent(answer="open")
    pages = list(reader.pages(AMAZON, "laptop"))
    assert [len(page.items) for page in pages] == [10] and pages[0].following == results + "&page=2"
    assert opened == [results]  # opened once: the program neither answers the question nor asks again
    assert web.asked == [] and reader.ended == "shown" and reader.elsewhere is None


def test_a_question_that_nobody_answers(web, monkeypatch):
    web[SCAN] = shop_page(range(1, 11))
    show(monkeypatch, *[(AMAZON + "s?k=laptop", CONTINUE)] * 5)
    reader = Agent(answer="open")
    assert first(reader, AMAZON, "laptop") and reader.elsewhere == "www.scan.co.uk"


def test_opens_the_results_after_the_home_page(web, monkeypatch):
    home = f'<html><body><form action="/find"><input type="search" name="q"></form>{shop_page([1, 2, 3]).replace("Laptop", "Sofa")}</body></html>'
    results = "https://shop.test/find?q=laptop"
    found = home.replace("Sofa", "Laptop")
    opened = show(monkeypatch, ("https://shop.test/", home), *[(results, found)] * 3)
    assert len(first(Agent(answer="open"), "https://shop.test/", "laptop").items) == 3
    assert opened == ["https://shop.test/", results]
    assert search_address("https://shop.test/x", "red shoes") == "https://shop.test/find?q=red+shoes"  # learnt


def test_no_result_is_an_answer(web):
    web["https://www.shop.co.uk/"] = '<html><body><form action="/s"><input type="search" name="q"></form></body></html>'
    web["https://www.shop.co.uk/s?q=laptop"] = "<html><body><h1>Search</h1><p>Sorry, no results were found for your search.</p></body></html>"
    reader = Agent()
    assert first(reader, "https://www.shop.co.uk/", "laptop") is None and reader.ended == "empty" and SCAN not in web.asked


def test_a_refusal_on_a_later_page_may_be_opened(web):
    web[SHOP] = shop_page(range(1, 11), '<a rel="next" href="?page=2">Next</a>')
    web[SHOP + "?page=2"] = 403
    reader = Agent()
    assert len(list(reader.pages(SHOP))) == 1 and reader.ended == "refused" and reader.is_for_people


@pytest.mark.parametrize("url, words, expected", [
    ("https://www.amazon.co.uk/", "laptop", ("www.scan.co.uk", "laptop")),
    ("https://www.amazon.fr/", "laptop", ("www.ldlc.com", "pc portable")),   # said in the language of the site
    ("https://www.indeed.com/", "developer", ("remoteok.com", "developer")),  # not a shop
])
def test_other_sites(url, words, expected):
    site, said = other_sites(url, words)[0]
    assert (scraper.site_of(site.url), said) == expected


def test_no_other_site_without_knowing_what_is_wanted():
    assert other_sites("https://www.unknown.test/") == []


def test_what_is_learnt_may_be_broken(web):
    file = own_folder() / "agent.json"
    file.parent.mkdir(parents=True, exist_ok=True)
    for text in ("nonsense", "[1]", json.dumps({"searches": 3, "good": {"a.test": 1}, "closed": {"scan.co.uk": "x"}})):
        file.write_text(text, encoding="utf-8")
        assert other_sites(AMAZON, "laptop")
