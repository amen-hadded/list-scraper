"""
What the lists are made of, wherever they are found: in the tags of a page (extract),
or in the data of its scripts (embedded).
"""

import re
from collections import namedtuple
from functools import lru_cache

MIN_ENTRIES = 3   # fewer repeated blocks are not a list
FULL_LIST = 40    # beyond this size, a longer list is hardly better
POOR = 2          # quality of a list that may not be the one a reader sees

# What is known of each item. Those of a table also have its own columns, and
# those of a list in several parts have a "section".
FIELDS = ("title", "price", "amount", "currency", "rating", "url", "image", "details")

# items: the entries read; place: where they were, to find the same list again
# on the next page; quality: how well filled an entry is on average
Listing = namedtuple("Listing", "items place quality")

# The words that programmers use, in the classes of the tags as in the names of the data
PRICE_WORDS = frozenset("price prices pricing prc prix precio preco preis prezzo prijs pris cena fiyat cost tarif amount montant loyer".split())
BEST_PRICE_WORDS = frozenset("sale special promo current final now new selling highlight".split())
OLD_PRICE_WORDS = frozenset("old was strike striked crossed through compare barre before previous original dash rrp msrp secondary".split())
# An amount, but not the price
OTHER_AMOUNT_WORDS = frozenset(
    "save saved saving savings bonus cashback installment installments monthly credit shipping delivery livraison points deposit".split())
TITLE_WORDS = frozenset("title titre titulo name nom headline subject".split())
NOT_TITLE_WORDS = frozenset("sub user author brand store seller shop file company category vendor".split())
RATING_WORDS = frozenset("rating ratings rate star stars review reviews rev avg average score note etoile etoiles".split())
AVERAGE_WORDS = frozenset("rating avg average score".split())
SIDE_WORDS = frozenset(
    "menu nav navbar navigation megamenu breadcrumb breadcrumbs footer sidebar filter filters facet facets "
    "cookie cookies pagination pager toolbar dropdown".split())
# Rows of products that slide sideways: shown next to the list, not the list
CAROUSEL_WORDS = frozenset("carousel slider swiper slick splide glide owl snap slideshow related upsell upsells".split())

_WIDE = re.compile(r"[\u1100-\u11ff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff]")


@lru_cache(maxsize=8192)
def words_in(name: str) -> frozenset:
    """productPrice__old -> product, price, old"""
    return frozenset(re.findall(r"[a-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", name).lower()))


def size_of(text: str) -> int:
    """Length of a text, as if it was written with letters: a word is often a single sign in Chinese"""
    return len(text) if text.isascii() else len(text) + 2 * len(_WIDE.findall(text))


def identity(item: dict) -> tuple:
    """What makes an item different from the others. Without address, all that is known of it."""
    if item["url"] == "N/A":
        return tuple(item.values())
    columns = (value for name, value in item.items() if name not in FIELDS and name != "section")
    return (item["title"], item["price"], item["url"], *columns)


def without_copies(items: list) -> list:
    """Each item once: many pages hold their entries two or three times, for the different sizes of screen"""
    known = {}
    for item in items:
        first = known.setdefault(identity(item), item)
        if first is not item:
            first.update((name, value) for name, value in item.items() if first.get(name) in (None, "N/A"))
    return list(known.values())


# ------------------------------------------------------- how much a list is worth

def worth(marks: list, size: int) -> float:
    """
    Value of a group of blocks, from the mark of each one

    It is judged on its poorer half: all the entries of a real list are good,
    while the pieces of a card are a mix of good and empty ones.
    """
    poorer = sorted(marks)[:(len(marks) + 1) // 2]
    return sum(poorer) / len(poorer) * length_worth(size)


def length_worth(size: int) -> float:
    return min(size, FULL_LIST) ** 0.5 * max(1, size / FULL_LIST) ** 0.1


def filling(item: dict) -> int:
    """How well filled an item is"""
    if item["title"] == "N/A":
        return 0
    return (3 * (item["price"] != "N/A") + 2 * (item["image"] != "N/A") + 2 * (item["rating"] != "N/A")
            + (item["url"] != "N/A") + (size_of(item["title"]) >= 15) + (size_of(item["title"]) >= 40)
            + (item["details"] != "N/A" or len(item) > len(FIELDS)))


def quality(items: list) -> float:
    return sum(map(filling, items)) / len(items) if items else 0


def value_of(items: list, size: int) -> float:
    """Value of a list after reading (a sample of) it"""
    if not items:
        return 0
    # Entries that repeat are not entries, and a list of mere short links is often a menu
    different = len({(item["title"], item["url"]) for item in items}) / len(items)
    return worth([mark if mark > 1 else 0.6 * mark for mark in map(filling, items)], size) * different
