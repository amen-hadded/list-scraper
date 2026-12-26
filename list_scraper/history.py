"""
What the window remembers of the lists it has read, to say what changed since then: the
prices that went down or up, and the entries that are new.

One small file for each site, in the folder of the program (see files.own_folder). It holds
dates, prices, and short marks in place of the titles and of the addresses.
"""

import json
import logging
import re
import time
from collections import Counter
from hashlib import blake2b
from threading import Lock
from urllib.parse import urlsplit

from .files import own_folder

logger = logging.getLogger(__name__)

VISIT = 30 * 60          # seconds during which what is new stays new
SHOWN = 30 * 24 * 3600   # how long a change of price is said
MOST_CHANGE = 5          # beyond, it is rather another price of the same product that was read
MOST_MARKS = 6000        # kept for a site: two for each entry
MOST_SITES = 200

_lock = Lock()


def _mark(text: str) -> str:
    return blake2b(text.encode(), digest_size=8).hexdigest()


def _marks(items: list) -> list:
    """For each item, the mark of its address, that of its title, and whether no other item of the page has this title"""
    addresses = []
    for item in items:
        # What follows changes at each visit: /dp/B0C1/ref=sr_1_3?qid=1766...
        path = re.sub(r"/ref=[^/]*$", "", urlsplit(item["url"]).path) if item["url"] != "N/A" else None
        addresses.append((path, item["url"]))
    paths, titles = Counter(path for path, _ in addresses), Counter(item["title"] for item in items)
    links = [path and (path if paths[path] == 1 else url) for path, url in addresses]
    uses = Counter(links)
    return [(_mark(f"address {link}") if link and uses[link] == 1 else None, _mark(f"title {item['title']}"),
             titles[item["title"]] == 1) for item, link in zip(items, links)]


def compare(items: list, site: str, now: float = None) -> None:
    """
    Adds what changed to the items of a page: "was" is their price before, and "fresh" is said of the new ones

    A page only has new entries when at least half of it was known already:
    otherwise it is another list, or another search.
    """
    now = now or time.time()
    items = [item for item in items if item["title"] != "N/A"]
    if not items or not site:
        return
    with _lock:
        file = own_folder() / "history" / (re.sub(r"[^\w.-]", "_", site)[:100] + ".json")
        known = _read(file)
        if now - known["visit"] > VISIT:
            known["visit"] = now
        entries, new, old = known["entries"], [], 0
        for item, (link, title, is_alone) in zip(items, _marks(items)):
            met = [entries[mark] for mark in (link, title) if mark in entries]
            first = min((entry[0] for entry in met), default=now)
            same = entries.get(link) or is_alone and entries.get(title) or (0, 0, None, None, None, 0)
            price, currency, before, changed = same[2:]
            if item["amount"] is not None:
                if currency != item["currency"]:
                    before = None
                elif price is not None and price != item["amount"]:
                    before, changed = price, now
                price, currency = item["amount"], item["currency"]
                if before and now - changed < SHOWN and 1 / MOST_CHANGE < before / price < MOST_CHANGE:
                    item["was"] = before
            if first < known["visit"]:
                old += 1
            elif is_alone:
                new.append(item)
            entry = [first, now, price, currency, before, changed]
            if link:
                entries[link] = entry
            entries[title] = entry if is_alone else [first, now, None, None, None, 0]
        if old >= len(items) / 2:
            for item in new:
                item["fresh"] = True
        _write(file, known)


def _read(file) -> dict:
    """{visit: when it began, entries: {mark: [first seen, last seen, price, currency, price before, when it changed]}}"""
    try:
        known = json.loads(file.read_text(encoding="utf-8"))
        if known["visit"] >= 0 and all(len(entry) == 6 for entry in known["entries"].values()):
            return known
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return {"visit": 0, "entries": {}}


def _write(file, known: dict) -> None:
    entries = known["entries"]
    if len(entries) > MOST_MARKS:  # those that were not seen for the longest time are forgotten
        known["entries"] = dict(sorted(entries.items(), key=lambda entry: entry[1][1])[-MOST_MARKS:])
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(known, separators=(",", ":")), encoding="utf-8")
        for other in sorted(file.parent.glob("*.json"), key=lambda one: one.stat().st_mtime)[:-MOST_SITES]:
            other.unlink()
    except OSError as e:
        logger.debug(e)
