"""
Finds the list shown by a page, whatever the site, and reads its entries.

No rule is written for any site. One walk over the page notes what each block
holds: a price, a picture, a link, a heading, how much text. The entries of a
list are the blocks that repeat at the same place and are all well filled. They
are then read together, which tells what belongs to one entry from what is
printed on all of them ("Add to cart").
"""

import copy
import html
import json
import logging
import random
import re
from collections import Counter, defaultdict, namedtuple
from functools import lru_cache
from urllib.parse import urljoin

from lxml import etree
from lxml.cssselect import CSSSelector

from .embedded import DataPlace, find_data, lists_in
from .items import (AVERAGE_WORDS, BEST_PRICE_WORDS, CAROUSEL_WORDS, MIN_ENTRIES, NOT_TITLE_WORDS, OLD_PRICE_WORDS, OTHER_AMOUNT_WORDS,
                    POOR, PRICE_WORDS, RATING_WORDS, SIDE_WORDS, TITLE_WORDS, Listing, filling, length_worth, quality, size_of,
                    value_of, without_copies, words_in, worth)
from .navigate import base_of
from .values import (CURRENCY, FREE, NUMBER, PRICE, RATING, announced_currency, country_of, currency_of, extract_price_value,
                     halved, parse_rating, price_values, rating_in)

logger = logging.getLogger(__name__)

# worth: value of the group before reading it; weight: how much it counts, by the
# part of the page it is in; name: the class its blocks share, if it is needed
_Group = namedtuple("_Group", "worth weight blocks name")

# Where a list is, said in a way that stays true from one page to the next.
# climbed: how much higher the entries are than the blocks that were found;
# layout: what completes an entry that has no box of its own (see _complete)
_Place = namedtuple("_Place", "path parent_class tag name climbed layout")

# What a block can hold
_PRICE, _IMAGE, _RATING, _LINK, _HEADING, _NUMBER, _CURRENCY = (1 << n for n in range(7))

HEADINGS = frozenset("h1 h2 h3 h4 h5 h6".split())
IGNORED = frozenset("script style template noscript svg head select iframe".split())
_IGNORED_ROLES = frozenset("navigation menu menubar listbox banner contentinfo dialog search tablist".split())
# Tags that start a new line; the others continue the current one
BLOCKS = frozenset(
    "address article aside blockquote br button dd details div dl dt fieldset figcaption figure footer form "
    "h1 h2 h3 h4 h5 h6 header hr li main ol p pre section summary table tbody td tfoot th thead tr ul".split())
# Too small to be an entry, unless they carry its link or its title
_SMALL = frozenset("p span b i em strong font td th small time label code pre u tt data".split())

_NOT_THE_PRICE = re.compile(
    r"livraison|shipping|delivery|frais|économi|\bsav(?:e|ing)|remise|réduction|cashback|spedizione|versand|envío", re.I)
# What is written before the price that it had: "Was 899,-"
_OLD_PRICE_SAID = re.compile(
    r"\W*(?:was|rrp|msrp|uvp|prp|pvpr?|pvc|srp|statt|adviesprijs|list price|regular price|recommended|prix (?:conseillé|public|de comparaison|"
    r"de référence|barré|normal)|au lieu de|ancien prix|avant|antes|precio (?:anterior|recomendado)|prezzo consigliato|prima|"
    r"vejl\.?|veil\.?|cena (?:katalogowa|regularna)|najniższa cena|старая цена|بدلا من)\b", re.I)
# And after what is not the whole price: one month of it, a kilo, or without the taxes
_PART_OF_PRICE = re.compile(
    r"[^\w/]*(?:(?:/|x|per|par|por|al|в|im|a)\s*(?:mo|month|mois|mes|mese|monat|maand|mån|mies|мес|ay|luna|lună|kg|g|100|l|litre|liter|m²|m2|unit|"
    r"st|stk|pcs?|pièce|unité)\b|мес\b|le kilo|le litre|ht\b|h\.t|excl|ex\.? (?:vat|tax)|zzgl|netto|\+ iva|sin iva|\+ ?tax)", re.I)
_TIMES = re.compile(r"\d\s?[x×]\s?$", re.I)  # 4 x 24,99
_NOT_A_RATING = re.compile(r"(?:image|photo|picture|slide|page|foto|bild|kuva|step|étape|imagen|imagem|фото|画像|사진|图片)\W*$", re.I)
_SPELLED = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5"}

_WORDED_RATING = re.compile(r"\b([0-5][.,]\d{1,2})\s*(?:avg|average)?\.?\s*(?:rating|stars?|étoiles?|estrellas|sterne)\b", re.I)
_TWICE = re.compile(r"^(\d[.,]\d+)\s+(?=\1\b)")  # 4,3 4,3 sur 5 étoiles
_ONLY_NUMBER = re.compile(rf"\s*{NUMBER}\s*")
_NAMED_PRICE = re.compile(rf"[^\d%]{{0,8}}{NUMBER}[^\d%]{{0,8}}")  # in a tag called "price", any currency will do
_COUNTED_RATING = re.compile(  # 4.5 (176), 4 | 29,118 ratings & 2,108 reviews
    r"([1-5](?:[.,]\d\d?)?)\s*(?:\(\s*\d[\d.,\s]*[kKmM]?\+?\s*\)|\|?\s*\d[\d.,\s]*[kKmM]?\+?\s*(?:ratings?|reviews?|avis|reseñas|opiniones|"
    r"bewertungen|recensioni|avaliações|beoordelingen|opinii|отзыв\w*|відгук\w*|değerlendirme|yorum|件|评价|리뷰|تقييم\w*)).*", re.I)
_RANK = re.compile(r"(?:#|n°)?\s?(\d{1,6})\s?[.):]?", re.I)
_ONLY_CURRENCY = re.compile(rf"\s*{CURRENCY}\s*")
_NO_PICTURE = re.compile(r"blank|placeholder|spacer|loader")
_EMPTY_BOX = re.compile(r"skeleton|shimmer|(?<!pre)loader", re.I)
_ICON = re.compile(r"(?:^|[/_.-])(?:icons?|ico|sprites?|badges?|flags?|logos?|svg|arrow|cart|heart|stars?)(?:[/_.\d-]|$)", re.I)


# ------------------------------------------------------------------ small tools

def parse_html(page: str):
    """Returns the root of the page, or None if there is nothing to read"""
    body = page.strip().replace("\x00", "").encode("utf-8", "replace")
    if not body:
        return None
    return etree.fromstring(body, etree.HTMLParser(encoding="utf-8", recover=True, huge_tree=True))


@lru_cache(maxsize=4096)
def _no_digits(classes: str) -> str:
    """Classes without the numbers that change from one entry to the next"""
    return re.sub(r"\d+", "", classes)


def _words_of(node) -> frozenset:
    return words_in(node.get("class", ""))


def _is_link(node) -> bool:
    href = (node.get("href") or "").strip().lower()
    return bool(href) and not href.startswith(("#", "javascript:", "mailto:", "tel:", "data:"))


def _is_old_price(node) -> bool:
    """True for a crossed-out price, the one before the discount"""
    words = _words_of(node)
    return (node.tag in ("del", "s", "strike") or "line-through" in node.get("style", "")
            or bool(words & OLD_PRICE_WORDS and not words & BEST_PRICE_WORDS))


def frame_of(root, url: str) -> str:
    """
    The beginning of a page like this one

    What its scripts get afterwards is read inside: the links start from the same
    address, the language is the same, and "$" is the same currency.
    """
    language, currency = html.escape(root.get("lang") or ""), announced_currency(root)
    known = f'<meta property="product:price:currency" content="{currency}">' if currency else ""
    return (f'<html data-piece="yes" lang="{language}"><head><base href="{html.escape(base_of(root, url))}">{known}</head><body>')


def _lines(block, skip=None) -> list:
    """Lines of text of a block, as a reader sees them: [(tag that holds it, text)]"""
    lines, line, holder = [], "", None

    def end_line():
        nonlocal line, holder
        if line.strip():
            lines.append((holder, " ".join(line.split())))
        line, holder = "", None

    todo = [block]  # tags to open, (text, tag) to add, or None to end the line
    while todo:
        step = todo.pop()
        if step is None:
            end_line()
        elif isinstance(step, tuple):
            text, tag = step
            if not text.strip():
                line += " "
                continue
            if line and line[-1].isalnum() and text[0].isalnum():
                # Two tags side by side: "769" "DT", or "129" "99" for 129.99
                cents = tag.tag == "sup" or _words_of(tag) & {"cents", "fraction", "decimal", "decimals"}
                line += "." if cents and line[-1].isdigit() and re.fullmatch(r"\d\d", text.strip()) else " "
            line += text
            holder = tag if holder is None else holder
        else:
            if step.tag in BLOCKS:
                end_line()
                todo.append(None)
            for child in reversed(step):
                if child.tail:
                    todo.append((child.tail, step))
                if (isinstance(child.tag, str) and child.tag not in IGNORED and not (skip and skip(child))
                        and not _is_footnote(child)):
                    todo.append(child)
            if step.text:
                todo.append((step.text, step))
    end_line()
    return lines


def _is_footnote(node) -> bool:
    return node.tag == "sup" and "".join(node.itertext()).strip().startswith("[")


def _text(node) -> str:
    return " ".join(text for _, text in _lines(node))


# ------------------------------------------------------------- finding the list

def _measure(root) -> tuple:
    """One walk over the page: the blocks, their parents, their paths, their marks and weights"""
    # A page has one header, one footer... but each entry may have its own
    parts = {tag for tag in ("header", "footer", "aside") if sum(1 for _ in root.iter(tag)) < MIN_ENTRIES} | {"nav"}
    size = root.xpath("count(//*)")

    def is_side(node) -> bool:
        return node.tag in parts or node.get("role") in _IGNORED_ROLES

    def is_ignored(node) -> bool:
        if is_side(node):
            # With more than half of the page in it, it may be a tag that was never closed
            return node.xpath("count(.//*)") < size / 2
        return not isinstance(node.tag, str) or node.tag in IGNORED

    nodes, parents, paths, holds, lengths, headings, sides = [], [], [], [], [], [], []
    path_ids = {}
    todo = [(root, -1)]
    while todo:
        node, parent = todo.pop()
        rank = len(nodes)
        tag, words = node.tag, _words_of(node)

        text = node.text or ""
        children = []
        for child in node:
            if child.tail:
                text = f"{text} {child.tail}"
            if not is_ignored(child):
                children.append((child, rank))
        todo.extend(reversed(children))

        text = " ".join(text.split())
        hold = 0
        if text:
            if PRICE.search(text):
                hold |= _PRICE
            elif _ONLY_NUMBER.fullmatch(text):
                hold |= _NUMBER
            elif _ONLY_CURRENCY.fullmatch(text):
                hold |= _CURRENCY
            if ("5" in text or "10" in text) and RATING.search(text):
                hold |= _RATING
        if tag in HEADINGS:
            hold |= _HEADING
        elif tag == "a" and _is_link(node):
            hold |= _LINK
        elif tag == "img" or "background-image" in node.get("style", ""):
            hold |= _IMAGE
        if words & RATING_WORDS or node.get("itemprop") == "ratingValue":
            hold |= _RATING
        if node.get("itemprop") == "price":
            hold |= _PRICE

        nodes.append(node)
        parents.append(parent)
        # Two tables are two lists, even at the same place
        path = (paths[parent] if parent >= 0 else 0, tag, rank if tag == "table" else 0)
        paths.append(path_ids.setdefault(path, len(path_ids)))
        holds.append(hold)
        lengths.append(size_of(text))
        headings.append(tag in HEADINGS)
        sides.append(0 if tag in ("html", "body", "main") else
                     2 if words & CAROUSEL_WORDS or is_side(node) else 1 if words & SIDE_WORDS else 0)

    # From the leaves to the root: a block holds what its children hold
    for i in range(len(nodes) - 1, 0, -1):
        if holds[i] & _NUMBER and lengths[i] <= 25 and (
                holds[i] & _CURRENCY or _words_of(nodes[i]) & PRICE_WORDS):
            holds[i] |= _PRICE
        parent = parents[i]
        holds[parent] |= holds[i]
        lengths[parent] += lengths[i]
        headings[parent] += headings[i]

    # From the root to the leaves: what is inside a menu is a menu. A class such
    # as "has-sidebar" on a block with most of the page says nothing.
    marks, weights = [], []
    for i, node in enumerate(nodes):
        sides[i] = i > 0 and (sides[parents[i]] or sides[i] == 2 or sides[i] == 1 and lengths[i] < lengths[0] / 2)
        weights.append(0.5 if sides[i] else 1)
        marks.append(_mark(node, holds[i], lengths[i], headings[i]))
    return nodes, parents, paths, marks, weights


def _mark(node, holds: int, length: int, headings: int) -> float:
    """How much a block looks like the entry of a list"""
    if length < 2 or node.tag in _SMALL and not holds & (_LINK | _HEADING):
        return 0
    mark = (3 * bool(holds & _PRICE) + 2 * bool(holds & _IMAGE) + 2 * bool(holds & _RATING)
            + bool(holds & _LINK) + bool(holds & _HEADING) + (length >= 15) + (length >= 40))
    if headings > 3 or length > 4000:
        mark *= 0.4  # several entries in one block
    return mark


def _parent_class(node) -> str:
    parent = node.getparent()
    return "" if parent is None else _no_digits(parent.get("class", ""))


def _path(block) -> str:
    return "/".join(a.tag for a in block.iterancestors())


def _find_again(root, place: _Place) -> list:
    """The blocks at the same place on another page"""
    blocks = [block for block in root.iter(place.tag)
              if (not place.name or place.name in block.get("class", "").split())
              and _parent_class(block) == place.parent_class and _path(block) == place.path]
    return _outermost(blocks, place.climbed)[0] if blocks else []


def _groups(root) -> list:
    """Groups of blocks that repeat at the same place, the best ones first"""
    nodes, parents, paths, marks, weights = _measure(root)
    places = defaultdict(list)
    for i in range(1, len(nodes)):
        parent = parents[i]
        if nodes[i].tag == "tr" and nodes[i].find("td") is None:
            continue  # the header of a table is not one of its rows
        kind = _no_digits(nodes[parent].get("class", ""))
        places[paths[parent], kind, nodes[i].tag].append(i)
        places[paths[parent], None, nodes[i].tag].append(i)

    found = {}
    for (_, kind, _), members in places.items():
        if len(members) < MIN_ENTRIES:
            continue
        # Blocks at the same place may be of several kinds (entries and ads, or
        # the columns of a card): each class shared by some is also a group
        names = defaultdict(list)
        for i in members:
            for name in set(nodes[i].get("class", "").split()):
                names[name].append(i)
        for name, part in [("", members), *names.items()]:
            if len(part) >= MIN_ENTRIES and (name == "" or len(part) < len(members)):
                found.setdefault(tuple(part), name)

    groups = []
    for members, name in found.items():
        weight = min(weights[i] for i in members)
        value = weight * worth([marks[i] for i in members], len(members))
        groups.append(_Group(value, weight, [nodes[i] for i in members], name))
    return sorted(groups, key=lambda group: group.worth, reverse=True)


def _outermost(blocks: list, levels: int = None) -> tuple:
    """
    The largest blocks that still hold one entry each, and how much higher they are

    A card is often a box in a box in a box: the outer one misses nothing.
    """
    climbed = 0
    while climbed != levels:
        parents = [block.getparent() for block in blocks]
        if None in parents or len(set(parents)) < len(parents):
            break
        blocks, climbed = parents, climbed + 1
    return blocks, climbed


def _neighbours(block, chosen: set, preceding: bool = False) -> tuple:
    """The blocks up to the next entry (or the previous one), and whether there is one"""
    parts = []
    for sibling in block.itersiblings("*", preceding=preceding):
        if sibling in chosen:
            return parts, True
        if sibling.tag not in IGNORED:
            parts.append(sibling)
    return parts, False


def _kind(node) -> tuple:
    return node.tag, _no_digits(node.get("class", ""))


def _spot(node) -> tuple:
    """Where a tag is in its entry"""
    parent = node.getparent()
    return _kind(node), ("", "") if parent is None else _kind(parent)


def _find_layout(blocks: list, chosen: set) -> tuple:
    """
    Tells whose is what stands between two entries: a title, its text, the next title...

    It belongs to the entry above if it also follows the last entry, or to the
    one below if it also precedes the first entry.

    Returns:
        (preceding, how many blocks at most, their kinds), or None if entries are complete
    """
    if 3 * len({block.getparent() for block in blocks}) > len(blocks):
        return None  # each in its own box, or a few per box: like the cells of a row
    after = [_neighbours(block, chosen) for block in blocks]
    between = [parts for parts, ended in after if ended]
    if len(between) < 2 or sum(map(bool, between)) < 0.7 * len(between):
        return None
    if not any(_text(part) or part.find(".//img") is not None for parts in between for part in parts):
        return None  # mere lines and spaces
    longest, kinds = max(map(len, between)), frozenset(_kind(part) for parts in between for part in parts)
    before = [_neighbours(block, chosen, preceding=True) for block in blocks]
    # Both parts of an entry often lead to the same page
    links = [_links(block) for block in blocks]
    same_after, same_before = (
        sum(not hrefs.isdisjoint(_links(*parts)) for hrefs, (parts, _) in zip(links, around)) for around in (after, before))
    if max(same_after, same_before) >= len(blocks) / 2 and same_after != same_before:
        return same_before > same_after, longest, kinds

    ends = {_kind(parts[-1]) for parts in between if parts}
    last = [parts[:longest] for parts, ended in after if not ended]
    if sum(any(_kind(part) in ends for part in parts) for parts in last) >= len(last) / 2:
        return False, longest, kinds
    first = [parts for parts, ended in before if not ended]
    if sum(bool(parts) and _kind(parts[0]) in ends for parts in first) >= len(first) / 2:
        return True, longest, kinds
    return None


def _links(*blocks) -> set:
    return {a.get("href") for block in blocks for a in block.iter("a") if _is_link(a)}


def _parts(blocks: list, layout: tuple) -> list:
    """The blocks that make each entry, in the order of the page"""
    if layout is None:
        return [[block] for block in blocks]
    preceding, longest, kinds = layout
    chosen, entries = set(blocks), []
    for block in blocks:
        parts, ended = _neighbours(block, chosen, preceding)
        parts = parts[:longest]
        if not ended:  # the first or the last entry: what is beyond the list is not its own
            parts = parts[:next((i for i, part in enumerate(parts) if _kind(part) not in kinds), longest)]
        entries.append([*reversed(parts), block] if preceding else [block, *parts])
    return entries


def _complete(blocks: list, layout: tuple) -> list:
    """Puts each entry of a list without boxes in a box"""
    if layout is None:
        return blocks
    entries = []
    for parts in _parts(blocks, layout):
        entry = etree.Element("div")
        entry.extend(copy.deepcopy(part) for part in parts)
        if layout[0]:
            entry[-1].tail = None  # the text after it goes with the next entry
        entries.append(entry)
    return entries


def _alike(entries: list) -> tuple:
    """
    Tells which entries are built like the others, and how much they look alike

    Returns:
        The numbers of the entries to keep (a banner among products is not one
        of them), and their likeness from 0 to 1
    """
    shapes = [{_kind(node) for node in entry.iterdescendants("*")} for entry in entries]
    uses = Counter(part for shape in shapes for part in shape)
    usual = {part for part, count in uses.items() if count > len(entries) / 2}
    kept = [i for i, shape in enumerate(shapes) if len(shape & usual) >= 0.3 * len(usual)]
    if len(usual) < 3 or len(kept) < 0.75 * len(entries):
        kept = list(range(len(entries)))  # too simple to judge, or too many exceptions
    parts = sum(len(shapes[i]) for i in kept)
    if parts < 3 * len(kept):
        return kept, 1  # a word or a link each: nothing to compare
    return kept, sum(len(shapes[i] & usual) for i in kept) / parts


def _entries(blocks: list, layout: tuple) -> tuple:
    """Returns the blocks kept, the entry of each one, and their likeness"""
    entries = _complete(blocks, layout)
    kept, likeness = _alike(entries)
    return [blocks[i] for i in kept], [entries[i] for i in kept], likeness


# ------------------------------------------------------------ reading an entry

def _is_title(node) -> bool:
    words = _words_of(node)
    return bool(words & TITLE_WORDS and not words & NOT_TITLE_WORDS)


def _main_link(entry, shared: set):
    """The link to the page of the entry"""
    links = [a for a in entry.iter("a") if _is_link(a) and a.get("href") not in shared]
    if not links:
        return None
    titled = Counter()
    for node in entry.iter("*"):
        points = 2 if node.tag in HEADINGS else 1 if _is_title(node) else 0
        if points:
            for a in (*node.iter("a"), *node.iterancestors("a")):
                titled[a] = max(titled[a], points)
    # The picture and the name of an entry usually lead to the same page
    uses = defaultdict(set)
    for a in links:
        uses[a.get("href")].add(a.find(".//img") is not None)
    main = max(links, key=lambda a: (titled[a], len(uses[a.get("href")])))  # the first one if equal
    if not _text(main):  # the picture: its name is better
        main = next((a for a in links if a.get("href") == main.get("href") and _text(a)), main)
    # "owner / project": the second link goes further than the first one
    return next((a for a in links if titled[a] == titled[main] and _is_above(main, a)), main)


def _is_above(one, other) -> bool:
    """True if a link leads to a part of what another one leads to"""
    one, other = one.get("href").rstrip("/"), other.get("href").rstrip("/")
    return bool(one) and other.startswith(one + "/")


def _is_price(text: str) -> bool:
    """True for "1 299 €", and for "1 299 € Price" """
    match = PRICE.search(text)
    return bool(match) and len(text) < len(match.group()) + 10


def _find_title(entry, lines: list, main, repeated: set) -> tuple:
    """Returns the title and the tag that holds it"""
    near = set() if main is None else {main, *main.iter(), *main.iterancestors()}
    # When the whole entry is one link, its title is only one of its lines
    is_whole = main is not None and len(_lines(main)) > 3 and PRICE.search(_text(main))
    best, best_points, best_node = "", 0, None

    def propose(text, points, node=None):
        nonlocal best, best_points, best_node
        if text in repeated or _is_price(text):
            points -= 6
        elif points < 4 and (size_of(text) < 3 or _ONLY_NUMBER.fullmatch(text)):
            points -= 6  # a rank or a quantity, unless it is clearly the title ("1984")
        inside = best_node is not None and node is not None and best_node in node.iterancestors()
        if text and (not best or points > best_points or points == best_points and inside):
            best, best_points, best_node = text, points, node

    for node in entry.iter("*"):
        if node.get("itemprop") == "name":
            owner = next((a.get("itemprop") for a in node.iterancestors() if a.get("itemprop")), None)
            points = 0 if owner in ("brand", "manufacturer", "author", "seller", "publisher") else 6
        elif _words_of(node) & PRICE_WORDS:
            points = 0  # "Make an offer"
        elif node.tag in HEADINGS:
            points = 5
        elif _is_title(node):
            points = 4
        else:
            points = 1 if node is main and not is_whole else 0
        if points:
            propose(_text(node), points + 2 * (node in near), node)

    holder, first = next(((h, t) for h, t in lines if size_of(t) >= 3 and t not in repeated
                          and not PRICE.search(t) and not _ONLY_NUMBER.fullmatch(t)), (None, ""))
    if holder is not None and holder is not entry and 15 <= size_of(_text(holder)) < size_of(first):
        first = _text(holder)  # without what follows on the same line
    propose(first, 1 + (size_of(first) >= 15), holder)

    if main is not None:
        label = _text(main)
        others = [] if best_node is None else [a for a in best_node.iter("a") if _is_link(a) and _is_above(a, main)]
        if label in best and size_of(label) >= min(15, 0.6 * size_of(best)) and not others:
            best, best_node = label, main  # without the small notes next to the title link
    return ("", None) if best_points < 1 and _is_price(best) else (best, best_node)


def _find_titles(entries: list, texts: list, mains: list, repeated: set) -> list:
    found = [_find_title(*entry, repeated) for entry in zip(entries, texts, mains)]
    titles = [title for title, _ in found]
    # What holds the title of most entries holds that of the others too, even if they begin with a "New!"
    spots = [None if node is None else _spot(node) for _, node in found]
    spot, count = Counter(spots).most_common(1)[0] if spots else (None, 0)
    if 0.6 * len(entries) <= count < len(entries) and spot and any(classes for _, classes in spot):
        for i, entry in enumerate(entries):
            if spots[i] != spot:
                titles[i] = next(filter(None, (_text(node) for node in entry.iter(spot[0][0]) if _spot(node) == spot)), titles[i])
    labels = ["" if main is None else _text(main) for main in mains]
    # When the title is just the link almost everywhere, it is so everywhere
    if sum(title == label for title, label in zip(titles, labels)) > 0.7 * len(titles):
        titles = [label if label and label in title else title for title, label in zip(titles, labels)]
    for i, (entry, main) in enumerate(zip(entries, mains)):
        pictures = [" ".join(img.get("alt").split()) for img in entry.iter("img") if img.get("alt")]
        if titles[i]:
            # When it was cut short on the page, the whole title is often written next to it
            short, is_cut = titles[i].rstrip(".… "), titles[i].endswith(("…", "..."))
            others = [" ".join((main.get("title") or "").split())] if main is not None else []
            titles[i] = next((text for text in others + pictures * is_cut
                              if len(text) > len(short) and text.startswith(short)), titles[i])
        else:
            titles[i] = pictures[0] if pictures else ""
        titles[i] = re.sub(r"^(?:title|titre|name|nom)\s*:\s*", "", titles[i], flags=re.I) or "N/A"
    return titles


def _number_attribute(node, *names):
    for name in names:
        try:
            return float(node.get(name, "").replace(",", "."))
        except ValueError:
            pass
    return None


def _price_rank(holder, entry) -> tuple:
    """How likely an amount is the price, from the tags around it (1 is the best), and whether one of them is called a price"""
    named, said, node = False, 0, holder
    while node is not None and node is not entry:
        words = _words_of(node)
        # A box called "title-price" does not say which of its texts is the price
        named = named or bool(words & PRICE_WORDS) and (node is holder or not words & TITLE_WORDS)
        said = said or (4 if words & OTHER_AMOUNT_WORDS else 1 if words & BEST_PRICE_WORDS else 0)  # the nearest one is right
        node = node.getparent()
    return said if said == 4 else said or 2 if named else 3, named


def _find_price(entry) -> tuple:
    """Returns the price as it is written, its value if the page gives it to machines, and if it stands alone"""
    found = []  # (rank, price, tag that holds it, alone, number of its line)
    for node in entry.iter("*"):
        if node.get("itemprop") == "price":
            text = _text(node) or node.get("content", "")
            if not PRICE.search(text):
                currency = entry.xpath("string(.//*[@itemprop='priceCurrency']/@content)")
                text = f"{node.get('content') or text} {currency}".strip()
            match = PRICE.search(text) or re.search(NUMBER, text)
            if match:
                found.append((0, match.group(), node, True, 0))
            break

    before = ""
    for number, (holder, text) in enumerate(_lines(entry, skip=_is_old_price)):
        label, before = before, text
        rank, named = _price_rank(holder, entry)
        match = PRICE.search(text) or ((_NAMED_PRICE.fullmatch(text) or FREE.fullmatch(text)) if named else None)
        if match and match.re is FREE and rank > 3:
            continue
        if not match or _NOT_THE_PRICE.search(text) or text[:match.start()].rstrip()[-1:] in ("-", "−", "+"):
            continue
        if (_OLD_PRICE_SAID.match(text) or len(label) < 40 and not PRICE.search(label) and _OLD_PRICE_SAID.match(label)
                or _PART_OF_PRICE.match(text[match.end():]) or _TIMES.search(text[:match.start()])):
            rank += 5  # only if there is no other one
        found.append((rank, match.group().strip(), holder, named or len(text) < len(match.group()) + 15, number))
    if not found:
        return "N/A", None, False

    best = min(found, key=lambda f: f[0])
    # Two prices one after the other are those before and after the discount
    after = next((f for f in found if f[0] == best[0] and 0 < f[4] - best[4] <= 2), None)
    if best[0] and after and 0.4 * extract_price_value(best[1]) <= extract_price_value(after[1]) < extract_price_value(best[1]):
        best = after
    _, price, node, alone, _ = best
    hint = None
    while hint is None and node is not None and node is not entry:
        hint = _number_attribute(node, "content", "data-price", "data-price-amount", "data-amount",
                                 *(["value"] if node.tag == "data" else []))
        node = node.getparent()
    return price, hint, alone


def _find_prices(entries: list) -> tuple:
    """Returns the prices as they are written, and the values that the page gives to machines"""
    found = [_find_price(entry) for entry in entries]
    prices, hints = [price for price, _, _ in found], [hint for _, hint, _ in found]
    # An amount in the sentences of a few entries is not their price ("Thieves steal $500")
    if not any(alone for _, _, alone in found) and prices.count("N/A") > 0.7 * len(prices):
        return ["N/A"] * len(prices), [None] * len(prices)
    return prices, hints


def _find_ranks(texts: list) -> list:
    """The number printed before each entry, if they are numbered: 1. 2. 3."""
    numbers = [{text: int(match.group(1)) for _, text in lines for match in [_RANK.fullmatch(text)] if match}
               for lines in texts]
    first, count = max(Counter(n - i for i, found in enumerate(numbers) for n in set(found.values())).items(),
                       key=lambda pair: pair[1], default=(0, 0))
    if count < max(MIN_ENTRIES, 0.8 * len(texts)) or 1800 < first < 2100:  # these are years
        return [()] * len(texts)
    return [[text for text, n in found.items() if n == first + i] for i, found in enumerate(numbers)]


def _find_rating(entry, lines: list) -> tuple:
    """Returns the best clue that was found, from 0 to 5, and the rating it gives"""
    found = {}  # kind of clue -> rating
    for node in entry.iter("*"):
        if node.get("itemprop") == "ratingValue":
            found.setdefault(0, parse_rating(node.get("content") or _text(node)))
        for name in ("aria-label", "title", "alt"):
            match = RATING.search(node.get(name, ""))
            if match and not _NOT_A_RATING.search(node.get(name)[:match.start()]):
                found.setdefault(1, rating_in(match))
        words = _words_of(node)
        if not len(node) and node.getparent() is not None and not words & RATING_WORDS:
            words |= _words_of(node.getparent())
        value = _number_attribute(node, "data-rating", "data-score", "data-stars", "data-rate")
        if value is not None and 0 < value <= 10:
            found.setdefault(2, f"{value:g}")
        if words & RATING_WORDS:
            for word in words & set(_SPELLED):
                found.setdefault(3, _SPELLED[word])
            if not len(node) and not words & PRICE_WORDS and re.fullmatch(
                    r"\s*(?:\d[.,]\d\d?|10[.,]0|[1-5])\s*" if words & AVERAGE_WORDS else r"\s*(?:\d[.,]\d\d?|10[.,]0)\s*",
                    node.text or ""):
                found.setdefault(3, node.text.strip().replace(",", "."))
        # Stars drawn by a bar: 90% of the width is 4.5 out of 5
        width = re.search(r"width:\s*([\d.]+)%", node.get("style", ""))
        if width and (words | _words_of(node.getparent()) if node.getparent() is not None else words) & RATING_WORDS:
            found.setdefault(4, f"{float(width.group(1)) / 20:g}")
    if not found:
        for _, text in lines:
            match, worded = RATING.search(text), _WORDED_RATING.search(text)
            if match or worded:
                found[5] = rating_in(match) if match else worded.group(1).replace(",", ".")
                break
        for (_, text), (_, after) in zip(lines, [*lines[1:], (None, "")]) if not found else ():
            match = _COUNTED_RATING.fullmatch(text) or len(text) < 5 and _COUNTED_RATING.fullmatch(f"{text} {after}")
            if match:
                found[5] = match.group(1).replace(",", ".")
                break
    return min(found.items(), default=(5, "N/A"))


def _find_ratings(entries: list, texts: list) -> list:
    found = [_find_rating(*entry) for entry in zip(entries, texts)]
    # A mere number is out of 10 when others of the same list are beyond 5
    out_of_ten = {clue for clue, rating in found if clue in (0, 2, 3) and rating != "N/A" and float(rating) > 5}
    ratings = [halved(rating) if clue in out_of_ten and rating != "N/A" else rating for clue, rating in found]
    return ["N/A" if rating in ("0", "0.0", "0.00") else rating for rating in ratings]  # nobody has rated it


def _find_image(entry, unwanted=frozenset()) -> str:
    icon = ""  # better than nothing: it may be a list of applications
    for img in entry.iter("img", "source"):
        if img.get("width") in ("0", "1") or img.get("height") in ("0", "1"):
            continue  # there only to count the visits, or to fill a space
        for name in ("data-src", "data-original", "data-lazy-src", "data-lazy", "src", "data-srcset", "srcset"):
            src = (img.get(name) or "").split(" ")[0].strip(",")
            if src and src not in unwanted and not src.startswith("data:") and not _NO_PICTURE.search(src):
                if not _ICON.search(src.rpartition("/")[2]):
                    return src
                icon = icon or src
    for node in entry.xpath(".//*[contains(@style, 'background-image')]"):
        match = re.search(r"url\(['\"]?([^'\")]+)", node.get("style"))
        if match and match.group(1) not in unwanted and not match.group(1).startswith("data:"):
            return match.group(1)
    return icon


def _find_images(entries: list) -> list:
    images = [_find_image(entry) for entry in entries]
    # The same picture almost everywhere is a decoration, or what is shown while the real one is loaded
    common = {src for src, count in Counter(images).items() if src and count > max(2, 0.5 * len(entries))}
    return [_find_image(entry, common) if image in common else image for entry, image in zip(entries, images)]


def read_entries(entries: list, base: str) -> list:
    """Reads the entries of a list, together"""
    texts = [_lines(entry) for entry in entries]
    links = [{a.get("href") for a in entry.iter("a") if _is_link(a)} for entry in entries]
    often = max(1, 0.3 * len(entries))
    uses = Counter(text for lines in texts for text in {text for _, text in lines})
    repeated = {text for text, count in uses.items() if count > often}
    everywhere = {text for text, count in uses.items() if count >= max(MIN_ENTRIES, 0.9 * len(entries))}
    shared = {href for href, count in Counter(h for hrefs in links for h in hrefs).items() if count > often}

    mains = [_main_link(entry, shared) for entry in entries]
    titles = _find_titles(entries, texts, mains, repeated)
    prices, hints = _find_prices(entries)

    items = []
    for lines, main, title, price, amount, ranks, image, rating in zip(
            texts, mains, titles, prices, price_values(prices, hints), _find_ranks(texts), _find_images(entries),
            _find_ratings(entries, texts)):
        details = []
        for _, text in lines:
            half = len(text) // 2
            if len(text) > 7 and text[:half].strip() == text[-half:].strip():
                text = text[:half].strip()  # written twice: for the eyes and for screen readers
            text = _TWICE.sub("", text)
            if text in everywhere or text in ranks or PRICE.fullmatch(text) or price != "N/A" and price in text:
                continue
            note = text[len(title):].strip() if text.startswith(title) else ""
            if len(title) >= 0.6 * len(text) or note[:1] in tuple("([|"):
                text = text.replace(title, "").strip()  # what follows the title on its line
            short = text.rstrip(".… ")  # the title again, cut short
            if len(text) > 1 and short not in title and text not in details and not text.endswith(":"):
                details.append(text)
        items.append({
            "title": html.unescape(title),
            "price": price,
            "amount": amount,
            "currency": None,  # see _add_currency
            "rating": rating,
            "url": urljoin(base, main.get("href").strip()) if main is not None else "N/A",
            "image": urljoin(base, image) if image else "N/A",
            "details": html.unescape(" | ".join(details))[:500] or "N/A",
        })
    return items


# ---------------------------------------------------------------------- tables

def _table_rows(table) -> list:
    """Rows of a table, with the merged cells repeated: [(row, [cells])]"""
    rows, merged = [], {}
    for row in table.iter("tr"):
        if next(row.iterancestors("table")) is not table:
            continue
        cells = [c for c in row if c.tag in ("td", "th")]
        texts, column = [], 0
        while cells or any(c >= column for c in merged):
            if column in merged:
                left, text = merged.pop(column)
                if left > 1:
                    merged[column] = left - 1, text
                texts.append(text)
                column += 1
                continue
            cell = cells.pop(0) if cells else None
            text = "" if cell is None else _text(cell)
            for _ in range(1 if cell is None else _span(cell, "colspan")):
                if cell is not None and _span(cell, "rowspan") > 1:
                    merged[column] = _span(cell, "rowspan") - 1, text
                texts.append(text)
                column += 1
        rows.append((row, texts))
    return rows


def _span(cell, name: str) -> int:
    value = cell.get(name, "")
    return min(int(value), 200) if value.isdigit() and int(value) else 1


def _header(rows: list, first) -> list:
    """The names of the columns of a table, or None"""
    before = []
    for row, texts in rows:
        if row is first:
            size = len(texts)
            break
        before.append((row, texts))
    else:
        return None
    for row, texts in before:
        if len(row.findall("th")) >= 2 and row.find("td") is None and len(set(texts)) >= 2:
            return texts
    # Old pages use ordinary cells: short words, all different, just above the first row
    for row, texts in reversed(before[-2:]):
        names = [text for text in texts if text]
        if (len(texts) == size and len(names) >= 2 and len(set(names)) == len(names)
                and all(len(name) < 30 and not re.search(r"\d", name) for name in names)):
            return texts
    return None


def _read_table(entries: list, items: list, base: str, whole: bool = True) -> list:
    """
    Adds one column per column of the table, named after its header

    whole: whether each entry is just one row, so that its title is in a column
    """
    table = next(entries[0].iterancestors("table"), None)
    if entries[0].tag != "tr" or table is None:
        return items
    rows = _table_rows(table)
    header = _header(rows, entries[0])
    if not header:
        return items
    cells = dict(rows)
    columns = {}
    for number, name in enumerate(header):
        values = [cells[e][number] if number < len(cells.get(e, ())) else "" for e in entries]
        if name and any(values):
            columns.setdefault(name if name not in columns else f"{name} ({number + 1})", values)

    # The title of a row is in the column with that name, or in its header cell,
    # or else in the first column that changes and is not a mere numbering
    titles = next((values for name, values in columns.items()
                   if words_in(name) & TITLE_WORDS and len(name) < 20), None) if whole else ()
    if whole and not titles and entries[0].find("th") is not None:
        titles = ["" if e.find("th") is None else _text(e.find("th")) for e in entries]
    if whole and not titles and not any(True for _ in entries[0].iter(*HEADINGS)):
        titles = next((values for values in columns.values() if len(set(values)) > 0.8 * len(values)
                       and not all(_ONLY_NUMBER.fullmatch(v) for v in values if v)), None)
    for entry, item, title in zip(entries, items, titles or ()):
        if title:
            item["title"] = title
            link = next((a for a in entry.iter("a") if _is_link(a) and _text(a) and _text(a) in title), None)
            if link is not None:
                item["url"] = urljoin(base, link.get("href").strip())

    # A column called "Price" needs no currency
    prices = next((values for name, values in columns.items() if words_in(name) & PRICE_WORDS), None)
    if prices and all(item["price"] == "N/A" for item in items):
        for item, price, amount in zip(items, prices, price_values(prices, [None] * len(prices))):
            if amount is not None:
                item["price"], item["amount"] = price, amount

    for name, values in columns.items():
        if any(value != item["title"] and value != item["price"] for value, item in zip(values, items)):
            for value, item in zip(values, items):
                item[name] = value
    for item in items:
        item["details"] = "N/A"  # already in the columns
    return items


# -------------------------------------------------------------------- sections

def _add_sections(root, blocks: list, items: list) -> list:
    """When the list is in several parts, each under its heading, says which part each item is in"""
    parents = {block.getparent() for block in blocks}
    if not 2 <= len(parents) <= len(blocks) / 2:
        return items
    inside = {heading for block in blocks for heading in block.iter(*HEADINGS)}
    chosen, sections, section = set(blocks), {}, ""
    for node in root.iter("*"):
        if node.tag in HEADINGS and node not in inside:
            section = _text(node) or section
        elif node in chosen:
            sections[node] = section
    if len(set(sections.values())) >= 2 and all(sections.values()):
        for block, item in zip(blocks, items):
            item["section"] = sections[block]
    return items


def _add_currency(root, page: str, items: list) -> list:
    """Says in which currency each price is: "$" and "kr" are not the same everywhere"""
    if any(item["price"] != "N/A" and not item["currency"] for item in items):
        country, usual = country_of(page, root.get("lang")), announced_currency(root)
        for item in items:
            if item["price"] != "N/A" and not item["currency"]:
                item["currency"] = currency_of(item["price"], country, usual)
    return items


# ------------------------------------------------------------- structured data

def _first(value):
    return value[0] if isinstance(value, list) and value else value


def _published(root, base: str) -> list:
    """Products published as structured data (JSON-LD), for search engines"""
    items = []

    def visit(data):
        if isinstance(data, list):
            for entry in data:
                visit(entry)
        elif isinstance(data, dict):
            kind = data.get("@type")
            if "Product" in (kind if isinstance(kind, list) else [kind]) and data.get("name"):
                items.append(product(data))
            else:
                for value in data.values():
                    visit(value)

    def product(data):
        offer = _first(data.get("offers"))
        offer = offer if isinstance(offer, dict) else {}
        price = next((p for p in (offer.get("price"), offer.get("lowPrice")) if p and str(p).strip("0.,")), None)
        rating = data.get("aggregateRating")
        image = _first(data.get("image"))
        image = image.get("url") if isinstance(image, dict) else image
        url = data.get("url") or offer.get("url")
        brand = data.get("brand")
        brand = brand.get("name") if isinstance(brand, dict) else brand
        return {
            "title": " ".join(str(data["name"]).split()),
            "price": f"{price} {offer.get('priceCurrency') or ''}".strip() if price else "N/A",
            "amount": _number_attribute({"price": str(price)}, "price"),
            "currency": currency_of(str(offer.get("priceCurrency") or "")),
            "rating": parse_rating(str(rating.get("ratingValue") or "")) if isinstance(rating, dict) else "N/A",
            "url": urljoin(base, url) if isinstance(url, str) else "N/A",
            "image": urljoin(base, image) if isinstance(image, str) else "N/A",
            "details": str(brand) if brand else "N/A",
        }

    for script in root.iter("script"):
        if script.get("type") == "application/ld+json" and script.text:
            try:
                visit(json.loads(script.text, strict=False))
            except ValueError:
                logger.debug("Unreadable structured data, ignored")
    return items


def _by_name(items: list) -> dict:
    """The items by their address and by their title"""
    known = {}
    for item in items:
        for name in (item["url"].split("?")[0], item["title"].lower()):
            if name.lower() != "n/a":
                known.setdefault(name, item)
    return known


def _same(item: dict, known: dict) -> dict:
    """The item of another source that is about the same thing, or None"""
    return known.get(item["url"].split("?")[0]) or known.get(item["title"].lower())


def _merge(items: list, others: list) -> list:
    """Fills the holes of the entries with what the same page says of them elsewhere"""
    known = _by_name(others)
    for item in items if known else ():
        for name, value in (_same(item, known) or {}).items():
            if item.get(name) in (None, "N/A"):
                item[name] = value
    return items


def waits(root) -> bool:
    """True if a page shows the empty boxes of what is not there yet"""
    empty = sum(1 for node in root.iter("*") if isinstance(node.tag, str) and _EMPTY_BOX.search(node.get("class", ""))
                and not "".join(node.itertext()).strip())
    return empty >= 3


def _is_better(found: Listing, shown: Listing, root) -> bool:
    """True if a list that a page does not show is more likely to be the one wanted: what it shows comes first"""
    if shown.quality < POOR:
        return True
    if value_of(found.items, len(found.items)) < 2 * value_of(shown.items, len(shown.items)):
        return False
    return waits(root) or len(shown.items) < 10 and shown.quality < 4.5  # a few links to the parts of the site


def _add_data(root, page: str, lists: list, count: int) -> list:
    """
    Adds what the page holds for its scripts (see embedded): the end of a list that is
    only begun, what is missing in its entries, and the lists that are not shown yet
    """
    text, base = None, base_of(root, page)
    for found in lists_in(find_data(root), base):
        _add_currency(root, page, found.items)
        known = _by_name(found.items)
        shown = next((n for n, one in enumerate(lists) if 2 * sum(1 for item in one.items if _same(item, known))
                      >= min(len(one.items), len(found.items))), None)
        if shown is None:
            lists.insert(0 if not lists or _is_better(found, lists[0], root) else len(lists), found)
            continue
        items = lists[shown].items
        if any(item["price"] != "N/A" for item in items):  # an entry without a price was left so on purpose
            _merge(items, [{**item, "price": "N/A", "amount": None, "currency": None} for item in found.items])
        else:
            _merge(items, found.items)
        lists[shown] = lists[shown]._replace(quality=quality(items))
        text = text or " ".join(" ".join(root.xpath("//body//text()[not(parent::script or parent::style)]")).split())
        known = _by_name(items)
        hidden = sum(1 for item in found.items if not _same(item, known) and item["title"] not in text)
        if len(found.items) > len(items) and hidden > 0.2 * len(items) and found.quality >= 0.6 * lists[shown].quality:
            items = [_same(item, known) or item for item in found.items]
            lists[shown] = Listing(items, found.place, quality(items))
    return lists[:count]


# ----------------------------------------------------------------- entry point

_Candidate = namedtuple("_Candidate", "value blocks entries place cover")


def _candidates(root, base: str) -> list:
    """The different lists of the page, the best one first"""
    groups = _groups(root)
    pick = random.Random(0)
    read = {}
    for group in groups:
        if len(read) == 8 or not group.worth or group.worth < 0.2 * groups[0].worth:
            break
        found, climbed = _outermost(group.blocks)
        layout = _find_layout(found, set(found))
        blocks, entries, likeness = _entries(found, layout)
        if tuple(blocks) in read:
            continue
        # Now that few groups are left, judge them on what is really read in a sample
        first, sample = group.blocks[0], pick.sample(range(len(entries)), min(len(entries), 12))
        if first.tag == "tr":
            sample = sorted({0, *sample})  # the names of the columns are above the first row
        items = _read_table([blocks[i] for i in sample], read_entries([entries[i] for i in sample], base), base, layout is None)
        if group.weight < 1 and max(map(filling, items)) <= 1:
            continue  # the menu of the site, and it says so
        value = group.weight * min(1, likeness / 0.6) * value_of(items, len(entries))
        place = _Place(_path(first), _parent_class(first), first.tag, group.name, climbed, layout)
        cover = {part for parts in _parts(blocks, layout) for part in parts}
        read[tuple(blocks)] = _Candidate(value, blocks, entries, place, cover)

    lists = []
    left = sorted(read.values(), key=lambda c: c.value, reverse=True)
    while left:
        best = left[0]
        # The best entries of a list may form a group of their own (the products
        # on sale): take the whole list when it is nearly as good, and its entries too
        best = max((c for c in left if c.value >= 0.7 * best.value and c.cover >= best.cover
                    and _entry_worth(c) >= 0.5 * _entry_worth(best) and _adds_entries(c, best, base)), key=lambda c: len(c.blocks))
        lists.append(best)
        left = [c for c in left if not _overlap(c, best)]
    return lists


def _adds_entries(larger: _Candidate, smaller: _Candidate, base: str) -> bool:
    """True if what a larger list has more looks like its other entries, and not like the menu of the site"""
    more = [entry for block, entry in zip(larger.blocks, larger.entries) if block not in smaller.cover][:12]
    return not more or (quality(read_entries(more, base))
                        >= 0.4 * quality(read_entries(smaller.entries[:12], base)))


def _entry_worth(candidate: _Candidate) -> float:
    return candidate.value / length_worth(len(candidate.entries))


def _overlap(one: _Candidate, other: _Candidate) -> bool:
    """True if two groups are parts of the same list"""
    return any(node in b.cover for a, b in ((one, other), (other, one))
               for block in (a.blocks[0], a.blocks[-1]) for node in (block, *block.iterancestors()))


def find_list(root, base: str = "", card: str = None, known: _Place = None, rank: int = 0) -> Listing:
    """
    Finds the list of a page and reads it

    Args:
        root: Page, from parse_html
        base: Address of the page, to complete relative links
        card: Optional CSS selector of one entry, when the automatic choice is wrong
        known: Optional place of the list on the previous page, looked at first
        rank: 0 for the best list of the page, 1 for the second one...
    """
    if root is None:
        return Listing([], None, 0)
    page, base = base, base_of(root, base)
    if card:
        entries = CSSSelector(card, translator="html")(root)
        items = _add_currency(root, page, _read_table(entries, read_entries(entries, base), base)) if entries else []
        return Listing(items, None, quality(items))

    if isinstance(known, DataPlace):
        found = lists_in(find_data(root), base, known, 1)
        if found and found[0].place == known:
            return found[0]._replace(items=_add_currency(root, page, found[0].items))
    elif known:
        blocks = _find_again(root, known)
        if blocks:
            blocks, entries, _ = _entries(blocks, known.layout)
            return _add_data(root, page, [_listing(root, page, blocks, entries, known, _published(root, base))], 1)[0]
    lists = find_lists(root, page, rank + 1)
    return lists[min(rank, len(lists) - 1)]


def find_lists(root, base: str = "", count: int = 4) -> list:
    """The different lists of a page, the best one first. There is always at least one, maybe empty."""
    if root is None:
        return [Listing([], None, 0)]
    page, base = base, base_of(root, base)
    published = _published(root, base)
    kind = root.xpath("string(//meta[@property='og:type']/@content)")
    if len(published) == 1 and "product" in kind:
        # The page of a single product: ignore the "you may also like" list
        if published[0]["url"] == "N/A":
            published[0]["url"] = page or "N/A"
        return [Listing(published, None, quality(published))]

    lists = [_listing(root, page, c.blocks, c.entries, c.place, published) for c in _candidates(root, base)[:count]]
    if published and value_of(published, len(published)) > (value_of(lists[0].items, len(lists[0].items)) if lists else 0):
        lists.insert(0, Listing(published, None, quality(published)))
    lists = _add_data(root, page, [listing for listing in lists if listing.items], count)
    return lists or [Listing([], None, 0)]


def _listing(root, page: str, blocks: list, entries: list, place: _Place, published: list) -> Listing:
    base = base_of(root, page)
    items = _merge(_read_table(blocks, read_entries(entries, base), base, place.layout is None), published)
    items = _add_sections(root, blocks, _add_currency(root, page, items))
    items = without_copies([item for item in items if item["title"] != "N/A"])
    return Listing(items, place, quality(items))


def extract_items(page: str, base_url: str = "", card: str = None) -> list:
    """
    Extracts the items of the list shown by a page

    Returns:
        List of dicts with title, price, amount (the price as a number), currency
        (its three letters), rating (out of 5), url, image and details, plus the
        columns of the list if it is a table. What is missing is "N/A" (None for
        amount and currency).
    """
    return find_list(parse_html(page), base_url, card).items
