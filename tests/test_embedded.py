"""Tests for list_scraper.embedded module: the data that pages hold for their own scripts."""

import json

import pytest

from list_scraper.embedded import find_data, html_in, lists_in, next_page_in
from list_scraper.extract import extract_items, find_list, parse_html

from .conftest import MENU, SHOP, shop_data, shop_page

DATA = {"props": {"menu": [{"label": "Home"}, {"label": "Help"}, {"label": "Cart"}], "products": shop_data(range(1, 6))}}
TEXT = json.dumps(DATA)


@pytest.mark.parametrize("script", [
    f'<script type="application/json" id="__NEXT_DATA__">{TEXT}</script>',
    f"<script>window.__STATE__ = {TEXT}; start();</script>",
    f"<script>window.__STATE__ = JSON.parse({json.dumps(TEXT)});</script>",
    f"<script>self.__next_f.push([1,{json.dumps('5:' + TEXT + chr(10))}])</script>",
    # Not JSON, but the language of the scripts: names without quotes, commas at the end...
    "<script>var list = {products: [" + ",".join(
        f"{{name: 'Laptop number {n}, 144 Hz', url: '/p/{n}', price: {1000 + n}.99, sold: undefined, new: !0,}}" for n in range(1, 6)) + "]};</script>",
    f"<div data-page='{TEXT}'></div>",
])
def test_every_way_to_hold_data(script):
    items = extract_items(f"<html><body>{MENU}{script}</body></html>", SHOP)
    assert [item["title"] for item in items] == [f"Laptop number {n}, 144 Hz" for n in range(1, 6)]
    assert (items[0]["amount"], items[0]["url"]) == (1001.99, "https://shop.test/p/1")


def read(objects):
    return lists_in([objects], "https://shop.test/")[0].items


def test_chooses_what_a_reader_would_see():
    """Among the many values of an entry: its price today, its own name, its picture."""
    item = read([{
        "id": n, "sku": f"REF-{n}-XL", "brand": {"name": "Acme", "logo": "/logo.png"}, "category": {"name": "Shoes", "url": "/shoes"},
        "displayName": f"Running shoes model {n}", "seller": {"name": "Shop of Paul", "rating": 2.1},
        "prices": {"original": 120 + n, "sale": 80 + n, "saving": 40, "currencyCode": "GBP"},
        "reviews": {"averageRating": 4.4, "ratingCount": 31}, "media": [{"url": f"/i/{n}.jpg"}], "link": f"/shoes/{n}",
    } for n in range(1, 7)])[0]
    assert (item["title"], item["amount"], item["currency"], item["rating"]) == ("Running shoes model 1", 81, "GBP", "4.4")
    assert (item["url"], item["image"]) == ("https://shop.test/shoes/1", "https://shop.test/i/1.jpg")
    assert item["details"].startswith("Acme")


@pytest.mark.parametrize("name", ["score", "votes", "reviews", "reviewCount"])
def test_votes_are_not_ratings(name):
    items = read([{"title": f"Some article number {n}", "url": f"/a/{n}", name: n % 5} for n in range(1, 9)])
    assert {item["rating"] for item in items} == {"N/A"}


def test_what_is_shown_wins_over_other_data():
    """A page also holds lists that its reader does not see as the list: other shops, other products."""
    others = [{"name": f"Phone that others looked at {n}", "price": 100 + n, "url": f"/o/{n}", "image": f"/o/{n}.jpg", "rating": 4} for n in range(30)]
    page = shop_page(range(1, 13), f"<script>window.recommendations = {json.dumps(others)}</script>")
    assert [item["title"] for item in extract_items(page, SHOP)] == [f"Laptop number {n}, 144 Hz" for n in range(1, 13)]


def test_end_of_a_list_that_is_only_begun():
    page = shop_page(range(1, 5), f"<script>window.all = {json.dumps(shop_data(range(1, 41)))}</script>")
    assert len(extract_items(page, SHOP)) == 40


def test_data_fills_what_the_page_does_not_say():
    page = "".join(f'<li><a href="/p/{n}">Laptop number {n}, 144 Hz</a></li>' for n in range(1, 6))
    page = f"<html><body>{MENU}<ul class='x'>{page}</ul><script>window.all = {json.dumps(shop_data(range(1, 6)))}</script></body></html>"
    items = find_list(parse_html(page), SHOP).items
    assert [item["amount"] for item in items] == [1001.99, 1002.99, 1003.99, 1004.99, 1005.99]
    assert items[0]["rating"] == "4.5" and items[0]["image"] == "https://shop.test/i/1.jpg"


@pytest.mark.parametrize("script", ["", "window.a = {", "window.a = {'name': [}", "var name = 'x'; if (a) { b: [1, 2] }", "x" * 200])
def test_scripts_without_list(script):
    assert find_data(parse_html(f"<html><body><script>{script}{' ' * 100}</script></body></html>")) == []


@pytest.mark.parametrize("values, expected", [
    ({"next": "/api?page=3", "results": []}, ("/api?page=3", True, None)),
    ({"next": None, "results": []}, (None, False, None)),
    ({"pagination": {"currentPage": 2, "totalPages": 5}}, (None, True, 2)),
    ({"meta": {"page": 5, "page_count": 5}}, (None, False, 5)),
    ({"page": 1, "has_next": True}, (None, True, 1)),
    ({"reviews": {"page": 1, "pages": 9}, "products": []}, (None, None, None)),  # pages of something else
    ([{"name": "a"}], (None, None, None)),
])
def test_next_page_that_the_data_announces(values, expected):
    assert tuple(next_page_in([values])) == expected


def test_piece_of_page_inside_the_data():
    assert "<li>" in html_in([{"status": "ok", "html": "<ul>" + "<li><a href='/a'>One</a></li>" * 20 + "</ul>"}])
    assert not html_in([{"status": "ok", "text": "nothing"}])
