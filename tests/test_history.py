"""Tests for list_scraper.history module: what changed since the last time."""

from list_scraper.files import own_folder
from list_scraper.history import compare

NOW, DAY = 1_800_000_000, 24 * 3600


def page(changes=None, numbers=range(10), currency="EUR"):
    """The entries of a page, where the end of the addresses is never the same twice"""
    page.visits += 1
    return [{"title": f"Laptop {n}", "price": "", "amount": (changes or {}).get(n, 100 + n), "currency": currency, "rating": "N/A",
             "url": f"https://shop.test/p/{n}/ref=sr_{page.visits}?visit={page.visits}", "image": "N/A", "details": "N/A"} for n in numbers]


page.visits = 0


def changes(items, now):
    compare(items, "shop.test", now)
    return {item["title"]: item.get("was") or "new" for item in items if "was" in item or "fresh" in item}


def test_prices_that_changed():
    assert changes(page(), NOW) == {}
    assert changes(page({3: 90, 4: 110}), NOW + DAY) == {"Laptop 3": 103, "Laptop 4": 104}
    assert changes(page({3: 90, 4: 110}), NOW + 2 * DAY) == {"Laptop 3": 103, "Laptop 4": 104}  # still said some days later
    assert changes(page({3: 90, 4: 110}), NOW + 40 * DAY) == {}


def test_prices_that_cannot_be_compared():
    changes(page(), NOW)
    assert changes(page(currency="USD"), NOW + DAY) == {}
    assert changes(page({3: 5}, currency="USD"), NOW + 2 * DAY) == {}   # rather another price of the same product
    assert changes(page({3: None}, currency="USD"), NOW + 3 * DAY) == {}


def test_new_entries():
    changes(page(), NOW)
    assert changes(page(numbers=range(1, 12)), NOW + DAY) == {"Laptop 10": "new", "Laptop 11": "new"}
    assert changes(page(numbers=range(1, 12)), NOW + DAY + 600) == {"Laptop 10": "new", "Laptop 11": "new"}  # the same visit
    assert changes(page(numbers=range(1, 13)), NOW + DAY + 7200) == {"Laptop 12": "new"}


def test_another_search_is_not_a_list_of_new_entries():
    changes(page(), NOW)
    assert changes(page(numbers=range(8, 30)), NOW + DAY) == {}


def test_entries_with_the_same_title_are_not_confused():
    def ads(more):
        return [{**one, "title": "Flat to rent", "url": f"https://shop.test/ad?id={n}", "amount": 500 + n + more * (n == 2)}
                for n, one in enumerate(page())]

    compare(ads(0), "shop.test", NOW)
    second = ads(50)
    compare(second, "shop.test", NOW + DAY)
    assert [(n, one["was"]) for n, one in enumerate(second) if "was" in one] == [(2, 502)]
    assert not any("fresh" in one for one in second)


def test_address_whose_end_changes_at_each_visit():
    def ads(changes=None):
        return [{**one, "title": "Flat to rent"} for one in page(changes)]

    compare(ads(), "shop.test", NOW)
    second = ads({4: 90})
    compare(second, "shop.test", NOW + DAY)
    assert [one.get("was") for one in second] == [None] * 4 + [104] + [None] * 5


def test_what_is_kept_says_nothing_of_the_entries():
    changes(page(), NOW)
    text = (own_folder() / "history" / "shop.test.json").read_text(encoding="utf-8")
    assert "Laptop" not in text and "/p/" not in text


def test_broken_file():
    changes(page(), NOW)
    file = own_folder() / "history" / "shop.test.json"
    for text in ("", "{", "[]", '{"visit": 1, "entries": {"a": [1]}}'):
        file.write_text(text, encoding="utf-8")
        assert changes(page(), NOW + DAY) == {}
