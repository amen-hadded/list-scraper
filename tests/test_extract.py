"""Tests for list_scraper.extract module: finding and reading the list of a page."""

import pytest

from list_scraper.extract import extract_items, find_list, find_lists, parse_html

from .conftest import MENU, SHOP, shop_page


def test_finds_whole_cards_not_menu_nor_pieces():
    items = extract_items(shop_page(range(1, 13)), SHOP)
    assert len(items) == 12
    assert {name: items[0][name] for name in ("title", "price", "amount", "rating", "url", "image")} == {
        "title": "Laptop number 1, 144 Hz",
        "price": "1 001,99 €",
        "amount": 1001.99,
        "rating": "4.5",
        "url": "https://shop.test/p/1",
        "image": "https://shop.test/i/1.jpg",
    }


def lists_of(entries):
    """A small list after a menu that nothing announces"""
    return f"<html><body>{MENU}<ul class='x'>{''.join(entries)}</ul></body></html>"


def test_number_without_currency_is_not_a_price():
    page = lists_of(f'<li><h3><a href="/{n}">Screen 144 Hz 16 Go {n}</a></h3></li>' for n in range(5))
    items = extract_items(page, SHOP)
    assert len(items) == 5 and {i["price"] for i in items} == {"N/A"}


def test_discounted_price_after_the_old_one():
    page = lists_of(f'<li><h3><a href="/{n}">Shoes {n}</a></h3><del>50 €</del> 30 €</li>' for n in range(5))
    assert {i["price"] for i in extract_items(page, SHOP)} == {"30 €"}


def test_same_picture_everywhere_is_not_the_picture():
    """A logo, or a blank while the real picture loads."""
    page = lists_of(f'<li><img src="/blank.gif"><h3><a href="/{n}">Shoes {n}</a></h3> {n} €</li>' for n in range(1, 6))
    assert {i["image"] for i in extract_items(page, SHOP)} == {"N/A"}


def test_reads_structured_data():
    page = """<script type="application/ld+json">{"@type": "ItemList", "itemListElement": [
        {"item": {"@type": "Product", "name": "Phone A", "url": "/a",
                  "offers": {"price": 850, "priceCurrency": "TND"}, "aggregateRating": {"ratingValue": "4.2"}}},
        {"item": {"@type": ["Product"], "name": "Phone B", "url": "/b", "offers": [{"lowPrice": "99.5"}]}}
    ]}</script><p>Loading</p>"""
    items = extract_items(page, SHOP)
    assert [(i["title"], i["price"], i["rating"]) for i in items] == [
        ("Phone A", "850 TND", "4.2"), ("Phone B", "99.5", "N/A")]


@pytest.mark.parametrize("entry", [
    '<li><a href="/{n}" title="Chase me, part {n}">Chase me, ...</a> {n} €</li>',
    '<li><img src="/{n}.jpg" alt="Chase me, part {n}"><a href="/{n}">Chase me…</a> {n} €</li>',
])
def test_title_cut_short_on_the_page(entry):
    page = lists_of(entry.format(n=n) for n in range(1, 6))
    assert [i["title"] for i in extract_items(page, SHOP)] == [f"Chase me, part {n}" for n in range(1, 6)]


def test_table_keeps_its_columns():
    rows = "".join(f"<tr><td><a href='/t/{n}'>Team {n}</a></td><td>{1990 + n}</td><td>{40 - n}</td></tr>" for n in range(8))
    page = f"<html><body>{MENU}<table><tr><th>Name</th><th>Year</th><th>Wins</th></tr>{rows}</table></body></html>"
    items = extract_items(page, SHOP)
    assert len(items) == 8
    assert items[2]["title"] == "Team 2"
    assert (items[2]["Year"], items[2]["Wins"]) == ("1992", "38")


def test_several_lists_the_best_first():
    news = "".join(f"<li class='news'><a href='/n/{n}'>Some news of the shop, number {n}</a> <i>{n} days ago</i></li>"
                   for n in range(1, 7))
    root = parse_html(shop_page(range(1, 13), f"<div><ul>{news}</ul></div>"))
    first, second = find_lists(root, SHOP)[:2]
    assert (len(first.items), len(second.items)) == (12, 6)
    assert second.items[0]["title"].startswith("Some news of the shop")
    assert find_list(root, SHOP, rank=1).items == second.items


def test_place_of_the_list_is_found_again():
    """The last page of a list may be shorter than the menu next to it."""
    place = find_list(parse_html(shop_page(range(1, 13))), SHOP).place
    items = find_list(parse_html(shop_page([13])), SHOP, known=place).items
    assert [i["title"] for i in items] == ["Laptop number 13, 144 Hz"]


@pytest.mark.parametrize("html", ["", "<html></html>", "<p>Hello</p>",
                                  '<script type="application/ld+json">{broken</script>'])
def test_page_without_list(html):
    assert extract_items(html, SHOP) == []


def test_card_selector():
    page = '<p class="x"><a href="/1">One</a></p><p class="x"><a href="/2">Two</a></p>'
    assert [i["title"] for i in extract_items(page, SHOP, card="p.x")] == ["One", "Two"]


def test_entries_written_for_each_size_of_screen():
    """Many pages hold each entry two or three times, and hide the others."""
    page = lists_of(f'<li><h3><a href="/{n}">Shoes number {n}</a></h3> <b>{n} €</b><i>{word}</i></li>'
                    for n in range(1, 9) for word in ("", "In stock"))
    items = extract_items(page, SHOP)
    assert [item["title"] for item in items] == [f"Shoes number {n}" for n in range(1, 9)]


def test_number_in_a_title_is_not_a_price():
    """The box that holds the title and the price is often called after both."""
    page = lists_of(f'<li><div class="title-price"><h3><a href="/{n}">Live {n}2 Suite</a></h3><span class="price">€ {90 + n},00</span></div></li>'
                    for n in range(1, 7))
    assert [item["amount"] for item in extract_items(page, SHOP)] == [91, 92, 93, 94, 95, 96]


def test_entries_on_two_rows_of_a_table():
    rows = "".join(f"""<tr class="a"><td>{n}.</td><td><a href="/story/{n}">Some story of the day, number {n}</a></td></tr>
        <tr><td></td><td>{n} points by <a href="/user/{n % 3}">paul</a> <a href="/talk/{n}">{n} comments</a></td></tr>
        <tr class="space"></tr>""" for n in range(1, 13))
    items = extract_items(f"<html><body>{MENU}<table>{rows}</table></body></html>", SHOP)
    assert len(items) == 12
    assert items[0]["title"] == "Some story of the day, number 1" and "1 points by paul" in items[0]["details"]


def test_currency_of_the_page():
    page = lists_of(f'<li><h3><a href="/{n}">Shoes {n}</a></h3><b>${n}0.00</b></li>' for n in range(1, 6))
    assert {item["currency"] for item in extract_items(page, SHOP)} == {"USD"}
    assert {item["currency"] for item in extract_items(page.replace("<html>", '<html lang="en-CA">'), SHOP)} == {"CAD"}
    assert {item["currency"] for item in extract_items(page, "https://shop.com.mx/")} == {"MXN"}
