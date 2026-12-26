"""
Reads the lists that a page holds in its data rather than in its tags.

Many pages arrive almost empty: their scripts draw the list afterwards, from JSON
written in a script or in an attribute of a tag, or asked from another address of
the site. Nothing is run here: this data is read where it is.

The objects of a list have the same keys. They are read like the rows of a table,
whose columns are the paths to each value (price, current, value). The best column is
chosen for the title, for the price... by its name and by what it holds.
"""

import html
import json
import re
from collections import Counter, deque, namedtuple
from functools import lru_cache
from itertools import islice
from urllib.parse import urljoin

from .items import (BEST_PRICE_WORDS, CAROUSEL_WORDS, MIN_ENTRIES, NOT_TITLE_WORDS, OLD_PRICE_WORDS, OTHER_AMOUNT_WORDS, POOR,
                    PRICE_WORDS, SIDE_WORDS, TITLE_WORDS, Listing, quality, size_of, value_of, without_copies, words_in)
from .values import CURRENCY, NUMBER, PRICE, RATING, currency_of, extract_price_value, rating_in

SMALLEST = 200      # characters: a shorter text does not hold a list
MOST_TRIES = 3000   # places of a script where a value may start
DEEPEST = 40        # keys above a list
SAMPLE = 12         # objects looked at to know what a list is worth

# Where a list is in the data of a page: the keys that lead to it
DataPlace = namedtuple("DataPlace", "path")

# What some data says of the pages. address: of the next one, or None; goes_on: whether there
# is one (None when nothing is said); number: of the current one, or None
Said = namedtuple("Said", "address goes_on number")


# ------------------------------------------------------- the data of the page

_TITLE_KEY = re.compile(r"""(?:[Nn]ame|[Tt]itle|NAME|TITLE|titre|nom|[Hh]eadline|[Ll]abel|[Tt]ext|[Ss]ubject)\\?["']?\s*:""")
_START = re.compile(r"""JSON\.parse\(\s*(?=["'`])|(?:[=(,:]|\breturn)\s*(?=[\[{])""")
_STRING = re.compile(r'''"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|`(?:[^`\\]|\\.)*`''', re.S)
_TOKEN = re.compile(_STRING.pattern + r"|[\[\]{}]", re.S)
_LITERAL = re.compile(r"""[\[{]\s*(?:\{\s*)?(?:["'][^"'\n]*["']|[\w$]+)\s*:""")
_JAVASCRIPT = re.compile(
    rf"({_STRING.pattern})|/\*.*?\*/|//[^\n]*|(?<![\w$.])([A-Za-z_$][\w$]*|\d+)(?=\s*:)"
    r"|new Date\(([^()]*)\)|(?<![\w$.])(?:undefined|NaN|void 0)(?![\w$])|(!0)|(!1)|,(?=\s*[\]}])", re.S)
_PUSHED = re.compile(r'__next_f\.push\(\[1,\s*("(?:[^"\\]|\\.)*")\s*\]\)', re.S)
_ROW = re.compile(r"^[0-9a-f]+:(?=[\[{])", re.M)

_decoder = json.JSONDecoder(strict=False)


def find_data(root) -> list:
    """The values that a page holds for its own scripts"""
    found, pushed = [], []
    for node in root.iter("*"):
        if node.tag == "script":
            text, kind = node.text or "", node.get("type") or ""
            if "__next_f" in text:
                pushed += _PUSHED.findall(text)
            elif "ld+json" in kind or len(text) < SMALLEST:
                pass  # already read: see extract
            elif "NUXT_DATA" in (node.get("id") or ""):
                found.append(_unfold(_loads(text)))
            elif _names_things(text):
                found += values_in(text)
        else:
            for text in node.attrib.values():
                if len(text) > SMALLEST and text.lstrip()[:1] in ("[", "{") and _names_things(text):
                    found += values_in(text)
    # Next.js sends its data in pieces, one row for each part of the page
    flow = "".join(filter(None, map(_loads, pushed)))
    for row in _ROW.finditer(flow):
        value, end = _read_value(flow, row.end())
        if end - row.end() > SMALLEST:
            found.append(value)
    return [value for value in found if value]


def _names_things(text: str) -> bool:
    return sum(1 for _ in islice(_TITLE_KEY.finditer(text), MIN_ENTRIES)) == MIN_ENTRIES


def _loads(text: str):
    try:
        return json.loads(text, strict=False)
    except (ValueError, RecursionError):
        return None


def values_in(text: str) -> list:
    """The values written in a script, or in any other text, that may hold a list"""
    text = text.strip()
    value = _loads(text) if text[:1] in ("[", "{") else None
    if value is not None:
        return [value]
    found, place = [], 0
    for _ in range(MOST_TRIES):
        match = _START.search(text, place)
        if not match:
            break
        value, end = _read_value(text, match.end())
        if end - match.end() > SMALLEST:
            found.append(value)
        place = max(end, match.end())
    return found


def _read_value(text: str, start: int) -> tuple:
    """The value that starts at a place of a script, and where it ends (0 if there is none)"""
    if text[start] not in "[{":  # JSON.parse("...")
        match = _STRING.match(text, start)
        value = match and _loads(_loads(match.group()) or _loads(_quoted(match.group()[1:-1])) or "")
        return value, match.end() if value is not None else 0
    try:
        return _decoder.raw_decode(text, start)
    except (ValueError, RecursionError):
        pass
    if _LITERAL.match(text, start):  # JavaScript is not as strict as JSON
        end = _end_of(text, start)
        value = _loads(_as_json(text[start:end])) if end - start > SMALLEST else None
        if value is not None:
            return value, end
    return None, 0


def _end_of(text: str, start: int) -> int:
    """Where the brackets that open at a place are all closed"""
    depth = 0
    for token in _TOKEN.finditer(text, start):
        if token.group() in ("[", "{"):
            depth += 1
        elif token.group() in ("]", "}"):
            depth -= 1
            if not depth:
                return token.end()
    return 0


def _as_json(text: str) -> str:
    """Writes a value of JavaScript in JSON: {name: 'x', on: !0,} becomes {"name": "x", "on": true}"""
    def write(match):
        string, name, date, yes, no = match.groups()
        if string:
            return _quoted(string[1:-1])
        if name:
            return f'"{name}"'
        if yes or no:
            return "true" if yes else "false"
        if date is not None:
            return _quoted(date.strip("\"'` "))
        return "" if match.group()[0] in "/," else "null"

    return _JAVASCRIPT.sub(write, text)


def _quoted(inside: str) -> str:
    """The inside of a string of JavaScript, as JSON writes it"""
    def write(match):
        sign = match.group(1)
        if sign is None:
            return '\\"'
        if len(sign) > 1:
            return f"\\u00{sign[1:]}"
        return match.group() if sign in '"\\/bfnrtu' else sign.strip("\n")

    return '"' + re.sub(r'\\(x[0-9a-fA-F]{2}|.)|"', write, inside, flags=re.S) + '"'


def _unfold(values):
    """Puts back together what Nuxt writes flat: in its objects, each value is the number of another one"""
    if not isinstance(values, list):
        return None
    done = {}

    def get(number):
        if not isinstance(number, int) or not 0 <= number < len(values):
            return None
        if number in done:
            return done[number]
        value = done[number] = values[number]
        if isinstance(value, dict):
            built = done[number] = {}
            built.update((key, get(one)) for key, one in value.items())
        elif isinstance(value, list) and value and isinstance(value[0], str):  # ["Reactive", 12], ["Date", "2026-..."]
            done[number] = None
            done[number] = value[-1] if value[0] == "Date" else [get(one) for one in value[1:]] if value[0] == "Set" else get(value[-1])
        elif isinstance(value, list):
            built = done[number] = []
            built.extend(get(one) for one in value)
        return done[number]

    try:
        return get(0)
    except RecursionError:
        return None


def html_in(values: list) -> str:
    """The longest piece of page in some data: many sites send the next entries this way"""
    best, todo = "", list(values)
    while todo:
        value = todo.pop()
        if isinstance(value, (dict, list)):
            todo.extend(value.values() if isinstance(value, dict) else value)
        elif isinstance(value, str) and len(value) > len(best) and value.count("</") > 5:
            best = value
    return best


_NEXT = frozenset("next nexturl nextpage nextpageurl nextlink nexthref nextpagelink".split())
_GOES_ON = frozenset("hasnext hasnextpage hasmore hasmorepages hasmoreitems hasmoreresults morepages".split())
_PAGES = ("totalpages", "pagecount", "numberofpages", "numpages", "nbpages", "lastpage", "maxpage", "pages")
_PAGE = ("currentpage", "page", "pagenumber", "pagenum", "pageno", "pageindex", "current")
_OTHER_PAGES = frozenset("rating ratings review reviews gallery tooltip cart order orders modal comment comments history related".split())


def next_page_in(values: list) -> Said:
    """What some data says of the next page"""
    address = goes_on = number = None
    is_last, seen, todo = False, set(), deque((value, 0) for value in values)
    while todo and not (address and goes_on):  # what is close to the top is about the whole page
        value, depth = todo.popleft()
        if id(value) in seen or depth > 9:
            continue
        seen.add(id(value))
        if isinstance(value, list):
            todo.extend((one, depth + 1) for one in value[:30] if isinstance(one, dict))
        if not isinstance(value, dict):
            continue
        keys = {re.sub(r"[^a-z]", "", str(key).lower()): one for key, one in value.items()}
        for name in _NEXT & set(keys):
            one = keys[name].get("href") or keys[name].get("url") if isinstance(keys[name], dict) else keys[name]
            if isinstance(one, str) and _ADDRESS.fullmatch(one):
                address = address or one
            elif one is None and any(isinstance(other, list) for other in value.values()):
                is_last = True
        goes_on = next((keys[name] for name in _GOES_ON if isinstance(keys.get(name), bool)), None) if goes_on is None else goes_on
        page, pages = (next((int(keys[name]) for name in names if str(keys.get(name)).isdigit()), None) for names in (_PAGE, _PAGES))
        if page is not None and (pages or number is None):
            number = page
        if page is not None and pages and goes_on is None:
            goes_on = page < pages
        todo.extend((one, depth + 1) for key, one in value.items()
                    if isinstance(one, (dict, list)) and not words_in(str(key)) & _OTHER_PAGES)
    if goes_on is None and (address or is_last):
        goes_on = bool(address)
    return Said(address, goes_on, number)


# ------------------------------------------------------------ lists of objects

def _groups(values: list) -> dict:
    """The lists of objects in some data: {keys that lead to it: [objects]}"""
    groups, seen, kept = {}, set(), []
    known = {}  # objects written once, and called elsewhere by their name
    todo = [((), value) for value in reversed(values)]
    while todo:
        path, value = todo.pop()
        if isinstance(value, str):
            value = _loads(value)  # data in a text of the data
        if not isinstance(value, (dict, list)) or id(value) in seen or len(path) > DEEPEST:
            continue
        seen.add(id(value))
        kept.append(value)  # as long as it is there, no other one has its id
        if isinstance(value, list):
            inside, objects = [(path, one) for one in value], [one for one in value if isinstance(one, dict)]
        elif _are_alike(value.values()):
            if any("__typename" in one for one in value.values() if isinstance(one, dict)):
                known.update(value)
            inside = [((*path, _kind_of(one)), one) for one in value.values()]
            objects = []
            for where, one in inside:
                if isinstance(one, dict):
                    groups.setdefault(where, []).append(one)
        else:
            inside, objects = [((*path, key), one) for key, one in value.items()], []
        if objects:
            groups.setdefault(path, []).extend(objects)
        todo.extend((where, one) for where, one in reversed(inside)
                    if isinstance(one, (dict, list)) or isinstance(one, str) and len(one) > SMALLEST and one[:1] in "[{")
    if known:
        groups = {path: [known.get(one["__ref"], one) if isinstance(one.get("__ref"), str) else one for one in objects]
                  for path, objects in groups.items()}
    return {path: objects for path, objects in groups.items() if len(objects) >= MIN_ENTRIES}


def _kind_of(one) -> str:
    return f"*{one.get('__typename') or ''}" if isinstance(one, dict) else "*"


def _are_alike(values) -> bool:
    """True for the values of {"12": {...}, "15": {...}}, which is a list too"""
    objects = [one for one in values if isinstance(one, dict)]
    if len(objects) < max(MIN_ENTRIES, 0.8 * len(values)):
        return False
    keys = Counter(key for one in objects for key in one)
    usual = sum(count for count in keys.values() if count >= 0.6 * len(objects))
    return usual >= 2 * len(objects) and usual >= 0.5 * sum(keys.values())


def _leaves(one: dict, path: tuple = ()):
    """What an object holds, as (keys, value). Of its own lists, only one entry is looked at."""
    for key, value in one.items():
        if isinstance(value, list):
            value = _entry_of(key, value)
        if isinstance(value, dict):
            if len(path) < 4:
                yield from _leaves(value, (*path, key))
        elif value is not None and value != "" and not isinstance(value, (bool, list)):
            yield (*path, key), value


def _entry_of(key: str, values: list):
    """The first entry of a list, or the lowest price: the other ones are those before the discount"""
    values = [value for value in values if value or value == 0]
    if len(values) > 1 and words_in(key) & PRICE_WORDS and all(isinstance(value, dict) for value in values):
        def amount(value):
            return min((n for n in value.values() if isinstance(n, (int, float)) and n > 1), default=float("inf"))
        return min(values, key=amount)
    return values[0] if values else None


# ----------------------------------------------------------- what a column holds

# These keys say nothing: what is above them does
_NEUTRAL = frozenset(
    "value text rendered raw default content node attributes fields data source item product products formatted display plain "
    "html en fr es de it pt label info details base basic main general core".split())
_NOT_TITLES = NOT_TITLE_WORDS | frozenset(
    "image images img picture photo alt meta seo id url link slug type group parent variant variants option options attribute attributes "
    "property properties badge badges tag tags city region country location area currency unit status availability breadcrumb "
    "breadcrumbs filter filters facet facets agent agency owner publisher manufacturer merchant campaign promotion promotions "
    "offer offers first last given family legal key icon color colour size sizes delivery shipping stock warranty".split())
_TITLES_TOO = frozenset("label text question caption description designation libelle model".split())
_PLAIN_TITLE = TITLE_WORDS | frozenset("product item full display long page main".split())

_NOT_AMOUNTS = frozenset(
    "currency id ids type unit units per count symbol sign code percent percentage discount tax vat difference diff range format prefix "
    "suffix date time valid until name decimals fraction digits precision key position status visible rounded level label".split())
_LESS_LIKELY = frozenset(
    "regular list base full initial crossed suggested recommended normal retail market reference basic without public max maximum "
    "highest high".split())
_MORE_LIKELY = BEST_PRICE_WORDS | frozenset("discounted reduced actual actuel lowest min minimum net".split())
_PLAIN_PRICE = PRICE_WORDS | _MORE_LIKELY | frozenset(
    "value amount formatted display text string str raw number numeric unformatted product item with currency data info node "
    "attributes offer offers localized html content".split())
_CENTS = frozenset("cent cents minor pennies".split())

_RATED, _REVIEWED = frozenset("rating ratings star stars".split()), frozenset("review reviews note feedback".split())
_OVERALL = frozenset("average avg mean overall".split())
_NOT_RATED = frozenset(
    "count counts total number num nb quantity max maximum best worst min id distribution one two three four five label url date "
    "seller shop store merchant vendor user author text histogram percentage out base scale color colour".split())

_LINKS = frozenset("url urls link links href permalink uri canonical path".split())
_PLAIN_LINK = _LINKS | frozenset("product item page web detail details full seo pdp absolute html ad".split())
_PICTURES = frozenset(
    "image images img imgs picture pictures photo photos thumbnail thumbnails thumb cover poster visual media gallery bild foto".split())
_NOT_LINKS = _PICTURES | frozenset(
    "logo icon video avatar api self collection brand seller shop store category categories author user company add cart basket wishlist "
    "compare review reviews share login tracking impression pixel breadcrumb breadcrumbs parent next previous prev badge flag "
    "promotion campaign seller cdn".split())
_NOT_PICTURES = frozenset("logo icon badge badges flag brand seller shop store avatar author user video count width height alt id swatch".split())

_ASIDE = SIDE_WORDS | CAROUSEL_WORDS | frozenset(
    "recommendation recommendations recommended similar banner banners categories brands stores suggestions recently viewed "
    "header translations messages cart wishlist compare options config settings premium sponsored promoted feature featured".split())

# What completes an entry, in this order
_DETAILS = [frozenset(words.split()) for words in (
    "brand manufacturer marque vendor maker", "author artist director company employer",
    "description summary excerpt subtitle abstract teaser intro caption", "location city region address neighborhood",
    "date published created posted")]

_NOT_DETAILS = _PICTURES | _LINKS | frozenset("id ids type code count slug logo icon color colour key email phone name_url".split())

_TAGS = re.compile(r"<[^<>]+>")
_ADDRESS = re.compile(r"(?:https?:)?//[^\s/]\S*|/\S*|[\w%.~-]+(?:/[\w%.~-]+)+/?(?:\?\S*)?|[\w%.~-]+\.html?")
_PICTURE = re.compile(r"(?:https?:)?//[^\s/]\S*|/\S+\.(?:jpe?g|png|webp|avif|gif)\S*", re.I)
_ONLY_NUMBER = re.compile(rf"\s*{NUMBER}\s*")
_IS_CURRENCY = re.compile(rf"\s*{CURRENCY}\s*")
_DAY = re.compile(r"(\d{4}-\d\d-\d\d)[T ]\d\d:\d\d\S*")


def _named(path: tuple) -> list:
    """The words of the keys that say something"""
    names = [words_in(key) for key in path]
    return [words for words in names if not words <= _NEUTRAL] or names[-1:]


def _text_of(value) -> str:
    """A value as a reader would see it, or None"""
    if not isinstance(value, str):
        return None
    text = html.unescape(_TAGS.sub(" ", value)) if "<" in value or "&" in value else value
    return " ".join(text.split()) or None


@lru_cache(maxsize=8192)
def _title_points(path: tuple) -> float:
    names = _named(path)
    if any(words & _NOT_TITLES for words in names):
        return 0
    last = names[-1]
    points = (10 if last <= _PLAIN_TITLE else 7) if last & TITLE_WORDS else 3 if last & _TITLES_TOO else 0
    return points and max(0.5, points - 2 * (len(names) - 1))


def _title(value):
    text = _text_of(value)
    return text if text and size_of(text) >= 2 and not (_ADDRESS.fullmatch(text) and "/" in text) else None


@lru_cache(maxsize=8192)
def _price_points(path: tuple) -> float:
    names = [words_in(key) for key in path]
    words, last = frozenset().union(*names), names[-1]
    if not words & PRICE_WORDS or last & _NOT_AMOUNTS or words & OTHER_AMOUNT_WORDS:
        return 0
    points = 12 + 2 * bool(words & _MORE_LIKELY) - 5 * bool(words & OLD_PRICE_WORDS or words & _LESS_LIKELY and not words & _MORE_LIKELY)
    return points - 0.3 * len(path) - 0.4 * len(words - _PLAIN_PRICE)  # "price" rather than "firstPriceForTenDays"


def _price(value):
    """An amount, or a price as it is written. 0 is for the prices that are not said."""
    if isinstance(value, str):
        text = _text_of(value) or ""
        match = PRICE.search(text)
        if match:
            return match.group().strip() if len(text) < len(match.group()) + 25 else None
        if not _ONLY_NUMBER.fullmatch(text):
            return None
        value = extract_price_value(text)
    return value if isinstance(value, (int, float)) and 0 <= value < 1e12 else None


@lru_cache(maxsize=8192)
def _rating_points(path: tuple) -> float:
    names = [words_in(key) for key in path]
    words = frozenset().union(*names)
    if names[-1] & _NOT_RATED or words & {"seller", "shop", "store", "merchant", "vendor", "user"}:
        return 0
    # A "score" alone may be that of anything: the votes for an article...
    is_rating = words & _REVIEWED and words & (_OVERALL | {"score", "value"}) or words & _OVERALL and "score" in words
    points = 10 if words & _RATED else 6 if is_rating else 0
    return points and points + 2 * bool(words & {"average", "avg", "value", "overall"}) - 0.5 * len(path)


def _rating(value):
    """A number, whose scale is not known yet. 0 is for what nobody has rated."""
    if isinstance(value, str):
        match = RATING.search(value)
        try:
            value = float(rating_in(match) if match else value.replace(",", "."))
        except ValueError:
            return None
    return value if isinstance(value, (int, float)) and 0 <= value <= 100 else None


@lru_cache(maxsize=8192)
def _link_points(path: tuple) -> float:
    names = _named(path)
    if any(words & _NOT_LINKS for words in names) or not names[-1] & _LINKS:
        return 0
    return max(0.5, (10 if names[-1] <= _PLAIN_LINK else 6) - 2 * (len(names) - 1))


def _link(value):
    if not isinstance(value, str) or not _ADDRESS.fullmatch(value.strip()):
        return None
    value = value.strip()
    return value if value.startswith(("http", "/")) else f"/{value}"


@lru_cache(maxsize=8192)
def _picture_points(path: tuple) -> float:
    words = frozenset().union(*map(words_in, path))
    if not words & _PICTURES or words & _NOT_PICTURES:
        return 0
    return 10 - 0.5 * len(path) + bool(words & {"url", "src", "large", "medium", "main"})


def _picture(value):
    if not isinstance(value, str) or not _PICTURE.fullmatch(value.strip()) or ".svg" in value.lower():
        return None
    # Some leave the size to be filled in: /image/{@width}/{@height}/x.jpeg?q={@quality}
    return re.sub(r"\{[^{}]*\}", lambda hole: "80" if "q" in hole.group().lower() else "400", value.strip())


@lru_cache(maxsize=8192)
def _currency_points(path: tuple) -> float:
    return 1 if any("currency" in words_in(key) or "devise" in words_in(key) for key in path) else 0


def _currency(value):
    return currency_of(value) if isinstance(value, str) and _IS_CURRENCY.fullmatch(value) else None


# ------------------------------------------------------------- reading a list

class _Table:
    """The objects of a list, as rows: {path: value}"""

    def __init__(self, objects: list, columns: dict = None):
        self.rows = [dict(_leaves(one)) for one in objects]
        self.columns = columns or self._choose()

    def _best(self, points, read, bonus=None) -> list:
        """The columns that hold something, the best one first, as [(points, path)]"""
        found = []
        for path in {path: None for row in self.rows for path in row}:
            mark = points(path)
            if mark <= 0:
                continue
            values = [read(row[path]) for row in self.rows if path in row]
            good = [value for value in values if value is not None]
            if good and len(good) >= 0.7 * len(values):
                found.append((mark + 3 * len(good) / len(self.rows) + (bonus(good) if bonus else 0), path))
        return sorted(found, key=lambda one: -one[0])

    def _choose(self) -> dict:
        """The columns to read for each field, the best one first"""
        def for_title(values):  # a code, or the same words everywhere, are not a title
            return min(40, sum(map(size_of, values)) / len(values)) / 13 - 6 * (len(set(values)) < 0.5 * len(values))

        def for_price(values):  # better with its currency, and not when it is always 0
            return any(isinstance(value, str) for value in values) - 8 * (not any(values))

        chosen = {
            "title": self._best(_title_points, _title, for_title),
            "price": self._best(_price_points, _price, for_price),
            "rating": self._best(_rating_points, _rating, lambda values: -8 * (not any(values))),
            "url": self._best(_link_points, _link, lambda values: -6 * (len(set(values)) < 0.5 * len(values))),
            "image": self._best(_picture_points, _picture, lambda values: -3 * (len(set(values)) < 0.3 * len(values))),
            "currency": self._best(_currency_points, _currency),
        }
        # The price before the discount only counts when there is no other one
        prices = chosen["price"]
        chosen["price"] = [one for one in prices if one[0] >= prices[0][0] - 4]
        columns = {name: [path for _, path in paths[:4]] for name, paths in chosen.items()}
        if columns["price"]:
            price = columns["price"][0]
            columns["currency"].sort(key=lambda path: -sum(1 for one, other in zip(path, price) if one == other))
        paths = {path: None for row in self.rows for path in row}
        columns["details"] = [[path for path in paths if any(words & name for name in _named(path)[-2:])
                               and not words_in(path[-1]) & _NOT_DETAILS][:3] for words in _DETAILS]
        return columns

    def _first(self, row: dict, name: str, read):
        for path in self.columns[name]:
            value = read(row[path]) if path in row else None
            if value:
                return value, path
        return None, None

    def items(self, base: str) -> list:
        ratings = [self._first(row, "rating", _rating) for row in self.rows]
        most = {}  # the ratings of a column are out of 5, 10 or 100
        for value, path in ratings:
            most[path] = max(most.get(path, 0), value or 0)
        # Shopify counts in cents where it also gives the price before the discount
        in_cents = any(("compare_at_price",) == path[-1:] for row in self.rows for path in row)
        scales = {path: 20 if value > 10 else 2 if value > 5 else 1 for path, value in most.items()}
        return [self._item(row, base, value and value / scales[path], in_cents) for row, (value, path) in zip(self.rows, ratings)]

    def _item(self, row: dict, base: str, rating, in_cents: bool) -> dict:
        title, _ = self._first(row, "title", _title)
        price, path = self._first(row, "price", _price)
        currency, _ = self._first(row, "currency", _currency)
        amount = extract_price_value(price) if isinstance(price, str) else price
        if amount and not isinstance(price, str):
            if in_cents and isinstance(row[path], int) or any(words_in(key) & _CENTS for key in path):
                amount = amount / 100
            amount = round(amount, 3)
            price = f"{amount:.2f}" if amount % 1 else f"{amount:.0f}"
            price = f"{price} {currency or ''}".strip()
        url, _ = self._first(row, "url", _link)
        image, _ = self._first(row, "image", _picture)
        return {
            "title": title or "N/A",
            "price": price or "N/A",
            "amount": amount or None,
            "currency": currency if price else None,
            "rating": f"{rating:.2f}".rstrip("0").rstrip(".") if rating else "N/A",
            "url": urljoin(base, url) if url else "N/A",
            "image": urljoin(base, image) if image else "N/A",
            "details": " | ".join(self._details(row, title or ""))[:500] or "N/A",
        }

    def _details(self, row: dict, title: str) -> list:
        found = []
        for paths in self.columns["details"]:
            text = next(filter(None, (_text_of(row.get(path)) for path in paths)), None)
            if text and text not in found and text != title and not _ADDRESS.fullmatch(text) and not re.fullmatch(r"[\w-]{20,}", text):
                found.append(_DAY.sub(r"\1", text)[:300])
        return found


def lists_in(values: list, base: str = "", known: DataPlace = None, count: int = 3) -> list:
    """
    The different lists of some data, the best one first

    Args:
        values: From find_data, or the answer of an address that gives JSON
        base: Address of the page, to complete relative links
        known: Where the list was on the previous page, looked at first
    """
    groups = _groups(values)
    if known and known.path in groups:
        return [_listing(groups[known.path], base, known)]
    found = []
    for path, objects in groups.items():
        table = _Table(objects[::max(1, len(objects) // SAMPLE)][:SAMPLE])
        if table.columns["title"]:
            aside = any(words_in(str(key)) & _ASIDE for key in path)
            found.append((value_of(table.items(base), len(objects)) * (0.5 if aside else 1), path))
    lists, titles = [], set()
    for value, path in sorted(found, key=lambda one: -one[0]):
        if len(lists) == count or not value:
            break
        if any(path and place.path and (path[:len(place.path)] == place.path or place.path[:len(path)] == path) for _, place, _ in lists):
            continue  # the pictures of a product, or the page that holds them all
        listing = _listing(groups[path], base, DataPlace(path))
        mine = {item["title"] for item in listing.items}
        if len(mine) >= MIN_ENTRIES and listing.quality >= POOR and len(mine & titles) < 0.5 * len(mine):
            lists.append(listing)
            titles |= mine
    return lists


def _listing(objects: list, base: str, place: DataPlace) -> Listing:
    sample = _Table(objects[::max(1, len(objects) // 40)][:40])
    items = [item for item in _Table(objects, sample.columns).items(base) if item["title"] != "N/A"]
    items = without_copies(items)
    return Listing(items, place, quality(items))
