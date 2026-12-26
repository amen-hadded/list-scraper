"""Tests for list_scraper.navigate module: next pages and search boxes."""

import pytest

from list_scraper.extract import parse_html
from list_scraper.navigate import (find_language, find_links, find_next_page, find_refresh, find_search_page, find_sources, next_number, says_complete, says_more,
                                   usual_searches, usual_second_pages, words_asked)

URL = "https://shop.test/list"


@pytest.mark.parametrize("html, expected", [
    ('<a rel="next" href="?page=2">2</a>', "https://shop.test/list?page=2"),
    ('<li class="next"><a href="/list/2">go</a></li>', "https://shop.test/list/2"),
    ('<a href="?p=2">Suivant »</a>', "https://shop.test/list?p=2"),
    ('<div class="pagination"><b>1</b> <a href="?p=2">2</a> <a href="?p=3">3</a></div>', "https://shop.test/list?p=2"),
    ('<a class="next" href="#">Next</a>', None),            # picture slider
    ('<div class="carousel"><a class="next" href="/photo">x</a></div>', None),
    ('<a class="next disabled" href="?page=9">Next</a>', None),
    ('<a rel="next" href="https://other.test/">Next</a>', None),
    ('<a rel="next" href="/list">Next</a>', None),          # leads to the same page
    ('<a href="/news">See more</a>', None),                 # leads somewhere else
])
def test_next_page(html, expected):
    assert find_next_page(parse_html(html), URL) == expected


@pytest.mark.parametrize("html, expected", [
    ('<form action="/find?old=1"><input type="hidden" name="in" value="all"><input type="search" name="q"></form>',
     "https://shop.test/find?in=all&q=red+shoes"),
    ('<script type="application/ld+json">{"@type": "WebSite", "potentialAction": {"@type": "SearchAction",'
     ' "target": "https://shop.test/s/{search_term}"}}</script>', "https://shop.test/s/red+shoes"),
    ('<form method="post"><input type="search" name="q"></form>', None),
    ('<form><input name="q"><input type="password" name="p"></form>', None),
    ('<form action="https://other.test/"><input type="search" name="q"></form>', None),
    ('<p>Hello</p>', None),
])
def test_search_page(html, expected):
    assert find_search_page(parse_html(html), URL, "red shoes") == expected


@pytest.mark.parametrize("text, complete", [
    ("18 products", True), ("1-18 of 18 results", True), ("1-18 of 60 results", False), ("Rated 4 of 5", False)])
def test_page_that_shows_everything(text, complete):
    assert says_complete(parse_html(f"<body><p>{text}</p></body>"), 18) is complete


@pytest.mark.parametrize("url, page, expected", [
    ("https://shop.test/list?a=1&page=2", None, "https://shop.test/list?a=1&page=3"),
    ("https://shop.test/list?offset=24", None, "https://shop.test/list?offset=48"),
    ("https://shop.test/list?start=0&max=24", None, "https://shop.test/list?start=24&max=24"),
    ("https://shop.test/list/page/9/", None, "https://shop.test/list/page/10/"),
    ("https://shop.test/news/2", 2, "https://shop.test/news/3"),  # the data of the page said that it is the second one
    ("https://shop.test/news/2", None, None),                     # nothing says it: maybe the second article
    ("https://shop.test/list?id=7", None, None),
])
def test_address_that_follows(url, page, expected):
    assert next_number(url, 24, page) == expected


@pytest.mark.parametrize("html, expected", [
    ("<p>24 of 300 products</p>", True), ("<p>24 of 24 products</p>", False), ("<button>Load more</button>", True),
    ("<a role='button'>Voir plus</a>", True), ("<nav><a>Show more</a></nav>", False), ("<button aria-expanded='false'>Show more</button>", False),
    ("<ul class='pagination'><li>1</li> <li>2</li> <li>3</li></ul>", True), ("<p>Hello</p>", False)])
def test_page_that_says_there_is_more(html, expected):
    assert says_more(parse_html(f"<body>{html}</body>"), 24) is expected


@pytest.mark.parametrize("html, first", [
    ("<p>Hello</p>", "https://shop.test/list?page=2"),
    ('<link href="/wp-content/a.css">', "https://shop.test/list/page/2/"),
    ('<script src="/static/version17/a.js"></script>', "https://shop.test/list?p=2"),
])
def test_usual_second_page(html, first):
    assert usual_second_pages(parse_html(f"<html><body>{html}</body></html>"), URL)[0] == first


@pytest.mark.parametrize("html, first", [
    ('<script src="//cdn.shopify.com/a.js"></script>', "https://shop.test/search?type=product&q=red+shoes"),
    ('<link href="/wp-content/plugins/woocommerce/a.css">', "https://shop.test/?post_type=product&s=red+shoes"),
    ('<input type="search" name="query">', "https://shop.test/search?query=red+shoes"),
])
def test_usual_searches(html, first):
    assert usual_searches(parse_html(f"<html><body>{html}</body></html>"), URL, "red shoes")[0] == first


def test_links_about_some_words():
    page = parse_html('<body><a href="/c/12">Laptops and tablets</a> <a href="/c/laptop">Laptop</a> <a href="/about">About</a>'
                      '<a href="https://other.test/laptop">Laptop</a> <a href="/shop">All products</a></body>')
    assert find_links(page, URL, ["laptop"])[0] == "https://shop.test/c/laptop"
    assert find_links(page, URL) == ["https://shop.test/shop"]


def test_language_of_the_reader():
    page = parse_html('<body><a href="/en">English</a> <a href="/fr">Français</a> <a href="/18">I am over 18</a></body>')
    assert find_language(page, URL, ["fr", "en"]) == "https://shop.test/fr"


@pytest.mark.parametrize("url, words", [("https://shop.test/s?k=gaming+laptop&page=2", "gaming laptop"), ("https://shop.test/s?id=12", "")])
def test_words_of_an_address(url, words):
    assert words_asked(url) == words


def test_no_usual_search_without_any_sign_of_one():
    assert usual_searches(parse_html("<html><body><p>Hello</p></body></html>"), URL, "red shoes") == []


@pytest.mark.parametrize("html, expected", [
    ('<meta http-equiv="refresh" content="0; url=/en/list">', "https://shop.test/en/list"),
    ('<meta http-equiv="Refresh" content="0;URL=\'https://shop.test/en\'">', "https://shop.test/en"),
    ('<meta http-equiv="refresh" content="300">', None),  # only draws the page again
])
def test_page_that_leads_to_another(html, expected):
    assert find_refresh(parse_html(f"<html><head>{html}</head><body></body></html>"), URL) == expected


def test_addresses_that_the_scripts_ask():
    page = """<html><body><script>track("/api/track"); fetch("/api/login");
        fetch("/api/products?limit=20&page=1"); $.getJSON('/js/menu.json')</script></body></html>"""
    assert find_sources(parse_html(page), URL)[0] == "https://shop.test/api/products?limit=20&page=1"
    assert not any("login" in address or "track" in address for address in find_sources(parse_html(page), URL))
