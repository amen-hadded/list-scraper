"""
Sorts and filters the collected items. The same functions serve every site.
"""

import re
import unicodedata
from difflib import SequenceMatcher

from .values import extract_price_value

# Words that say nothing about what is searched for
_EMPTY_WORDS = frozenset(
    "a an the of for with and or in on to by le la les l un une des du de d et ou en au aux pour avec sur "
    "el los las una y o con para der die das und mit für".split())
# After one of these come the products an accessory goes with: "case for iPhone 17"
_GOES_WITH = frozenset("for pour compatible fit para für".split())
# After one of these comes a gift, not the product: "Laptop + mouse", "PC avec sacoche"
_COMES_WITH = frozenset("+ with avec et and inclu includ con mit".split())
_ACCESSORIES = frozenset(
    "case cover sleeve skin protector charger cable adapter mount holder pouch strap lanyard refill replacement "
    "coque etui housse sacoche pochette protecteur film chargeur adaptateur bracelet funda cargador hulle".split())


def remove_duplicates(products: list) -> list:
    """Remove duplicate products based on ASIN, or on URL for the other sites"""
    seen = set()
    unique = []
    for p in products:
        key = p.get('asin', '') if 'asin' in p else p.get('url')
        if key == 'N/A':
            unique.append(p)  # nothing to compare
        elif key and key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


def filter_by_search_term(products: list, search_term: str) -> list:
    """Filter products that contain search term in title"""
    filtered = []
    search_lower = search_term.lower()

    for p in products:
        title = p.get('title', '').lower()
        if search_lower in title:
            filtered.append(p)

    return filtered


def remove_similar_duplicates(products: list, threshold: float = 0.85) -> list:
    """Remove products with very similar titles (likely duplicates)"""
    if not products:
        return products

    unique = []
    matchers = []  # one per kept title, so each title is only indexed once

    for current in products:
        current_title = current.get('title', '').lower()
        is_duplicate = False

        for matcher in matchers:
            matcher.set_seq1(current_title)
            # The two quick ratios are cheap upper bounds of ratio():
            # most pairs are ruled out without the slow comparison
            if (matcher.real_quick_ratio() >= threshold
                    and matcher.quick_ratio() >= threshold
                    and matcher.ratio() >= threshold):
                is_duplicate = True
                break

        if not is_duplicate:
            unique.append(current)
            matchers.append(SequenceMatcher(None, "", current_title))

    return unique


def price_of(product: dict) -> float:
    """Price of a product as a number, or None"""
    if product.get('amount') is not None:
        return product['amount']
    value = extract_price_value(product.get('price', 'N/A'))
    return None if value == float('inf') else value


def filter_by_price_range(products: list, min_price: float = None, max_price: float = None) -> list:
    """Filter products by price range"""
    if not products or (min_price is None and max_price is None):
        return products

    filtered = []
    for p in products:
        price_value = price_of(p)
        if price_value is None:
            continue

        # Check if price is within range
        if min_price is not None and price_value < min_price:
            continue
        if max_price is not None and price_value > max_price:
            continue

        filtered.append(p)

    return filtered


def rating_of(product: dict) -> float:
    """Rating of a product as a number, or None"""
    try:
        return float(product.get('rating', 'N/A').replace(',', '.'))
    except ValueError:
        return None


def filter_by_rating(products: list, min_rating: float = None) -> list:
    """Filter products by minimum rating"""
    if not products or min_rating is None:
        return products
    return [p for p in products if rating_of(p) is not None and rating_of(p) >= min_rating]


ORDERS = ("price", "price-desc", "rating", "title")


def sort_items(products: list, order: str) -> list:
    """Sorts by one of ORDERS ("rating": the best first). What is not known comes last."""
    if order == "title":
        return sorted(products, key=lambda p: p.get('title', '').casefold())
    read = rating_of if order == "rating" else price_of
    known = [p for p in products if read(p) is not None]
    return (sorted(known, key=read, reverse=order != "price")
            + [p for p in products if read(p) is None])


def plain_words(text: str) -> list:
    """Words without accents, case or plural, numbers apart: "Écouteurs 16Go" -> ecouteur, 16, go"""
    plain = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    words = re.findall(r"[^\W\d_]+|\d+|\+", plain)
    return [w[:-1] if len(w) > 3 and w[-1] in "sx" else w for w in words]


def useful_words(search: str) -> set:
    """The words of a search that say what it is about"""
    return set(plain_words(search)) - _EMPTY_WORDS


def has_words(title: str, search: str) -> bool:
    """True if a text has all the words of a search, whatever their accents and their plurals"""
    return useful_words(search) <= set(plain_words(title))


def _is_accessory(title: str, search: str) -> bool:
    """True for "Case for iPhone 17" when "iPhone 17" is searched for"""
    wanted = useful_words(search)
    words = plain_words(title)
    first = next((i for i, w in enumerate(words) if w in wanted), None)
    if first is None or wanted & _ACCESSORIES:
        return False
    if first and words[first - 1] in _GOES_WITH:
        return True
    # Named early in the title, and not as a gift that comes with the product
    return any(w in _ACCESSORIES and not _COMES_WITH & set(words[max(0, i - 3):i])
               for i, w in enumerate(words[:8]))


def filter_off_topic(products: list, search: str, is_searched: bool = True) -> list:
    """
    Keeps what was really searched for

    Shops fill their results with other products and with accessories. Both are
    left out, unless almost nothing would remain: the site then simply uses other
    words than the search ("laptop" giving "Ordinateur portable").

    Args:
        products: Items to filter
        search: What was searched for
        is_searched: False if the site did not search for it: only what has these words is then kept
    """
    if not is_searched:
        products = [p for p in products if has_words(p.get('title', ''), search)]
    for unwanted in (lambda t: not has_words(t, search), lambda t: _is_accessory(t, search)):
        kept = [p for p in products if not unwanted(p.get('title', ''))]
        if len(kept) >= max(3, 0.2 * len(products)):
            products = kept
    return products


def apply_filters(products: list, filters: dict, report=None) -> list:
    """
    Applies the chosen filters, one after the other

    Args:
        products: Items to filter
        filters: Any of clean_duplicates, clean_similar (booleans), search,
                 is_searched (see filter_off_topic), filter_term, min_price,
                 max_price, min_rating
        report: Optional function called with (number removed, reason)
    """
    price = filters.get('min_price'), filters.get('max_price')
    steps = [
        (filters.get('clean_duplicates'), "duplicates", remove_duplicates, ()),
        (filters.get('clean_similar'), "similar products", remove_similar_duplicates, ()),
        (filters.get('search'), "off topic", filter_off_topic, (filters.get('search'), filters.get('is_searched', True))),
        (filters.get('filter_term'), f"without '{filters.get('filter_term')}' in the title",
         filter_by_search_term, (filters.get('filter_term'),)),
        (price != (None, None), "outside the price range", filter_by_price_range, price),
        (filters.get('min_rating') is not None, "rated too low, or not rated",
         filter_by_rating, (filters.get('min_rating'),)),
    ]
    for chosen, reason, function, arguments in steps:
        if chosen:
            kept = function(products, *arguments)
            if report and len(kept) < len(products):
                report(len(products) - len(kept), reason)
            products = kept
    return products
