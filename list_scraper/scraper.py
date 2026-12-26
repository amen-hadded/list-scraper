"""
Reads a whole list, from its first page to the number of results asked for.

Pages are simply downloaded, one at a time, at a pace that follows the speed of the
site. When the scripts of a page draw its list, it is read in their data (see
embedded), or asked at the address where they get it.
"""

import json
import logging
import random
import re
import threading
import time
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from urllib.parse import urljoin, urlsplit

import requests
from cssselect import SelectorError

from .embedded import find_data, html_in, next_page_in
from .extract import find_list, find_lists, frame_of, parse_html, waits
from .filters import apply_filters, has_words
from .guards import asks_to_sign_in, is_check, words_of
from .items import FIELDS, POOR, identity
from .kinds import kind_of
from .navigate import (find_next_page, find_refresh, find_search_description, find_search_form, find_search_page, find_sources,
                       next_number, read_search_description, same_site, says_complete, says_more, usual_searches,
                       usual_second_pages)
from .robots import RobotRules
from .saved import address_of, unpack

logger = logging.getLogger(__name__)

VERSION = "2.0.0"
ROBOT_NAME = "list-scraper"
SIGNATURE = f"{ROBOT_NAME}/{VERSION}"
USER_AGENT = f"Mozilla/5.0 (compatible; {SIGNATURE})"

MIN_DELAY = 1.0          # shortest time between two requests to a site, in seconds
LONGEST_WAIT = 60        # a site that asks to wait longer is left alone
MAX_PAGES = 50           # when a number of results is asked for, but no number of pages
MAX_SIZE = 20_000_000    # of a page, in bytes
RULES_LAST = 3600        # the robots.txt of a site is read again after this time
SITES_AT_ONCE = 6
MOST_TRIES = 3           # addresses that are only supposed to be right, asked for one list
A_PAGE = 10              # a shorter list is probably whole, when its page says nothing

_PAGES = "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8"
_DATA = "application/json,text/html;q=0.9,*/*;q=0.8"

# Why a reading stops. The codes are for the programs, the sentences for the readers.
ENDINGS = {
    "all": "This is the end of the list.",
    "lost": "The list goes on, but the address of its next page could not be found.",
    "same": "The next pages show nothing new.",
    "enough": "As many results as asked for.",
    "pages": "As many pages as asked for.",
    "shown": "Only the page that was shown is read.",
    "stopped": "Stopped.",
    "no list": "No list was found on this page.",
    "nothing": "No list was found in what this site gives for these words.",
    "drawn": "The scripts of this page draw its list, and what they use could not be read.",
    "partial": "The scripts of this page draw its list, and what they use could not be read: this may not be the right one.",
    "robots": "The robots.txt of this site does not allow this page to be read automatically.",
    "robots later": "The robots.txt of this site cannot be read for now. Try again later.",
    "too slow": "This site asks for {} s between two pages.",
    "refused": "The site refuses automatic reading ({}).",
    "check": "This site first checks that its visitors are people, and a program does not get through.",
    "account": "This page is only shown to those who sign in.",
    "choice": "This site first asks to choose a country, or to confirm an age.",
    "empty": "This site has no result for this.",
    "missing": "This page does not exist ({}).",
    "error": "This site shows an error instead of a list. Check the address, or try again later.",
    "slow down": "The site asks to slow down (429). Try again later.",
    "trouble": "The site has a problem ({}). Try again later.",
    "silent": "The site does not answer. Check the address and your connection.",
    "heavy": "This page is too heavy.",
    "not a page": "This is not a web page ({}).",
    "card": "This is not a CSS selector: {}",
}


class _Site:
    """What all the readings of a site share: its rules, and when it may be asked again"""

    def __init__(self):
        self.turn = threading.RLock()  # one request at a time
        self.free_at = 0
        self.rules, self.rules_until = None, 0


_sites = {}  # "https://www.example.com" -> _Site

# items: the new ones only; following: address of the next page, if there may be one;
# is_sure: whether the page says that its list goes on; rest: what is needed to go on
# later; others: all the lists of the first page, as (number of items, first item)
Page = namedtuple("Page", "number url items seconds following is_sure rest others")
# ways: addresses where the next page may be, as (address, whether scripts ask for it);
# is_link: whether the page itself gives this address; is_sure: whether it says that its
# list goes on; ending: what to say if none of the ways is right; words: what the site
# was asked for, and searched: whether these pages are its answer
Rest = namedtuple("Rest", "ways is_link is_sure ending place quality frame seen words searched")
# lists: all those of the page; listing: the one that is read
Shown = namedtuple("Shown", "url root data listing lists")
# data: the content of an answer in JSON; is_piece: whether it is only a part of a page
_Answer = namedtuple("_Answer", "url root html data is_piece")


def ending_of(code: str, detail="") -> str:
    """The sentence of an ending, without its brackets when there is nothing to put in them"""
    return ENDINGS[code].format(detail) if detail else ENDINGS[code].replace(" ({})", "").format("")


class PageRefused(Exception):
    """The page cannot be read, or the site does not allow it"""

    def __init__(self, code: str, detail=""):
        super().__init__(ending_of(code, detail))
        self.code, self.detail = code, detail


def full_address(url: str) -> str:
    """Completes an address typed by hand, and refuses what is not a web page"""
    url = url.strip()
    if "://" not in url:
        url = f"https://{url}"
    try:
        parts = urlsplit(url)
        is_right = (parts.scheme in ("http", "https") and parts.hostname and not re.search(r"\s", parts.netloc)
                    and parts.port != 0)
    except ValueError:  # an impossible port
        is_right = False
    if not is_right:
        raise ValueError(f"This is not the address of a web page: {url}")
    return url


def site_of(url: str) -> str:
    return urlsplit(url).hostname or ""


def decode(body: bytes, content_type: str = "") -> str:
    """Text of a page, in the encoding it declares"""
    declared = re.search(r"charset=[\"']?([\w-]+)", content_type, re.I)
    if not declared:
        start = body[:3000].decode("ascii", "ignore")
        declared = re.search(r"<meta[^>]+charset=[\"']?([\w-]+)|<\?xml[^>]+encoding=[\"']([\w-]+)", start, re.I)
    names = [next(filter(None, declared.groups()))] if declared else []
    for name in (*names, "utf-8"):
        try:
            return body.decode(name)
        except (LookupError, UnicodeDecodeError):
            pass
    try:
        return body.decode(names[0], "replace")  # a few wrong letters in a page that is otherwise right
    except (LookupError, IndexError):
        return body.decode("cp1252", "replace")


class ListScraper:
    """Reads the lists of one site after the other"""

    def __init__(self, card: str = None, rank: int = 0, delay: float = MIN_DELAY, report=None, languages: str = None):
        """
        Args:
            card: Optional CSS selector of one entry, when the automatic choice is wrong
            rank: Which list of the page to read: 0 for the main one, 1 for the next one...
            delay: Shortest time between two requests, in seconds
            report: Optional function called with (what happens, details as a dict)
            languages: Those that the reader prefers, as browsers write them: "fr-FR,fr;q=0.9,en;q=0.8"
        """
        self.card = card
        self.rank = rank
        self.delay = delay
        self.report = report or (lambda what, details: None)
        self.ended = None       # why the last reading stopped: a code of ENDINGS
        self.ending = ""        # the same, as a sentence
        self.detail = ""        # what completes the sentence
        self.words = None       # what the site was asked for...
        self.searched = False   # ... and whether it gave its results for these words
        self.search_page = None  # their address, when there is one
        self.elsewhere = None   # the site that was read instead of this one: see agent.py
        self.first, self.last = None, None  # the first page that was seen, and the last one
        self._stop = threading.Event()
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": USER_AGENT, "Accept": _PAGES})
        if languages:
            self._session.headers["Accept-Language"] = languages
        self._start_over()

    def _start_over(self, rest: Rest = None, words: str = None):
        self._end(None)
        self.first = self.last = self.search_page = None
        self.words, self.searched = (rest.words, rest.searched) if rest else (words, False)
        self._visited = set()
        self._place = rest and rest.place      # where the list was on the last page
        self._frame = rest.frame if rest else ""  # the page that the pieces belong to
        self._seen = set(rest.seen) if rest else set()  # what tells an item from the others

    # ------------------------------------------------------------ public part

    def pages(self, url: str, search: str = None, rest: Rest = None):
        """
        Reads a list page by page

        Args:
            url: Address of the first page
            search: Optional words to search for on the site first
            rest: What the last Page read before says, to go on from there

        Yields:
            Page, with only the items that were not on the previous ones. Stop
            the loop when you have enough: nothing is read in advance. When the
            list ends by itself, .ending tells why.
        """
        self._start_over(rest, search)
        is_later, first_url = bool(rest), full_address(url)
        try:
            start, number, idle = time.monotonic(), 1, 0
            shown = self._next(rest) if rest else self._first(first_url, search, "://" in url)
            while shown:
                self._place = shown.listing.place or self._place
                new = self._new(shown.listing.items)
                rest = self._rest(shown)
                seconds = time.monotonic() - start
                logger.info(f"Page {number}: {len(new)} new items")
                self.report("page", {"number": number, "new": len(new), "url": shown.url, "seconds": seconds})
                yield Page(number, shown.url, new, seconds, rest.ways[0][0] if rest.ways else None,
                           rest.is_sure, rest, [] if is_later or number > 1 else _sizes(shown.lists))
                # Some sites call "next" a page that is the same as the first one
                idle = 0 if new else idle + 1
                if idle == 2 or not self._seen:
                    return self._end("same" if self._seen else "drawn" if _is_incomplete(shown)
                                     else "nothing" if self.searched else "no list")
                start = time.monotonic()
                shown = self._next(rest)
                number += 1
            self._end(rest.ending)
        except PageRefused as e:
            self._end(e.code, e.detail)
        except requests.RequestException as e:
            logger.debug(f"{type(e).__name__}: {e}")
            self._end("silent")

    def given(self, text: str, url: str = "", is_shown: bool = False):
        """
        Reads a page that a person has saved, copied, or has on the screen, as pages does

        Args:
            text: What the file holds, or what was copied
            url: Its address, if it is known
            is_shown: True when this address is sure
        """
        self._start_over()
        start = time.monotonic()
        html, address = (text, url) if is_shown else unpack(text)
        root = parse_html(html)
        url = address or address_of(root) or url
        answer = self.last = _Answer(url, root, html, None, False)
        try:
            shown = self._read(answer)
            _refuse_walls(answer, shown)
            _refuse_others(answer, shown)
            new = self._new(shown.listing.items)
            if new:
                following = find_next_page(root, url, {url}) if is_shown else None
                yield Page(1, url, new, time.monotonic() - start, following, bool(following), None, _sizes(shown.lists))
            self._end("all" if new else "no list")
        except PageRefused as e:
            self._end(e.code, e.detail)

    def stop(self):
        """Ends the reading in progress, from another thread. This scraper cannot be used again."""
        self._stop.set()

    def _end(self, code: str, detail=""):
        self.ended, self.detail = code, str(detail)
        self.ending = ending_of(code, detail) if code else ""

    def scrape(self, url: str, max_pages: int = None, max_results: int = None, search: str = None,
               filters: dict = None) -> list:
        """
        Reads a list and returns its items

        Args:
            url: Address of the first page
            max_pages: Number of pages to read (by default 1, or as many as needed
                       if max_results is given)
            max_results: Stop once this many items are found. Only those that pass
                         the filters count.
            search: Words to search for on the site first
            filters: See apply_filters

        Returns:
            List of items, without repeats
        """
        filters = dict(filters or {})
        if search:
            filters.setdefault("search", search)
        # Comparing all the titles is slow: only when there may be enough
        quick = {**filters, "clean_similar": False}
        max_pages = max_pages or (MAX_PAGES if max_results else 1)

        items, kept = [], []
        for page in self.pages(url, search):
            items += page.items
            quick["is_searched"] = filters["is_searched"] = self.searched
            if self.words and filters.get("search"):
                quick["search"] = filters["search"] = self.words
            kept = apply_filters(items, quick)
            if max_results and len(kept) >= max_results and filters.get("clean_similar"):
                kept = apply_filters(items, filters)
            if max_results and len(kept) >= max_results:
                self._end("enough")
                break
            if page.number >= max_pages and items:
                self._end("pages")
                break
        kept = apply_filters(items, filters, lambda n, why: self.report("removed", {"count": n, "why": why}))
        self.report("ended", {"code": self.ended, "why": self.ending, "read": len(items), "kept": len(kept)})
        return kept[:max_results]

    # ---------------------------------------------------------- from page to page

    def _new(self, items: list) -> list:
        new = []
        for item in items:
            key = identity(item)
            if key not in self._seen:
                self._seen.add(key)
                new.append(item)
        return new

    def _read(self, answer: _Answer, place=None) -> Shown:
        """The lists of an answer, or the one that is at a place"""
        if self.card or place:
            try:
                lists = [find_list(answer.root, answer.url, self.card, place, self.rank)]
            except SelectorError:
                raise PageRefused("card", self.card)
            listing = lists[0]
        else:
            lists = find_lists(answer.root, answer.url)
            listing = lists[min(self.rank, len(lists) - 1)]
        return Shown(answer.url, answer.root, answer.data, listing, lists)

    def _open(self, url: str, form: list = None, is_source: bool = False) -> Shown:
        """Reads a page, and says why if it cannot be read"""
        if not self._rules_of(url).allows(url):
            raise PageRefused("robots")
        self._visited.add(url)
        return self._complete(self._download(url, form, is_source))

    def _complete(self, answer: _Answer) -> Shown:
        """The list of a page, wherever it is: in its tags, in its data, or where its scripts get it"""
        self._visited.add(answer.url)
        self.last = answer
        if not answer.is_piece and answer.root is not None:
            self._frame = frame_of(answer.root, answer.url)
        shown = self._read(answer, self._place)
        _refuse_walls(answer, shown)
        if shown.listing.quality < POOR or _is_short(shown.listing.items):
            following = find_refresh(answer.root, answer.url)
            if following and following not in self._visited:
                return self._open(following)
        if _is_incomplete(shown):
            for address in find_sources(answer.root, answer.url)[:MOST_TRIES]:
                found = self._try(address, is_source=True)
                if found and found.listing.quality > shown.listing.quality:
                    return found
        _refuse_others(answer, shown)
        return shown

    def _try(self, address: str, place=None, is_source: bool = False) -> Shown:
        """Reads an address that is only supposed to be right. None if it is not."""
        try:
            if address not in self._visited and self._rules_of(address).allows(address):
                self._visited.add(address)
                return self._read(self._download(address, is_source=is_source, is_patient=False), place)
        except (PageRefused, requests.RequestException) as e:
            if isinstance(e, PageRefused) and e.code in ("stopped", "slow down"):
                raise
            logger.debug(f"{address}: {e}")
        return None

    # ----------------------------------------------------------- the next pages

    def _rest(self, shown: Shown) -> Rest:
        """Where the list may go on"""
        root, url, count = shown.root, shown.url, len(shown.listing.items)
        ending, ways, goes_on = "all", [], False
        address = find_next_page(root, url, self._visited)
        if not address and count:
            said = next_page_in(find_data(root) if shown.data is None else [shown.data])
            address = said.address and urljoin(url, said.address)
            address = address if address and same_site(address, url) and address not in self._visited else None
            goes_on = said.goes_on or says_more(root, len(self._seen))
            is_whole = said.goes_on is False or says_complete(root, count)
            if not address and (goes_on or not is_whole):
                numbered = next_number(url, count, said.number)
                if numbered:
                    ways = [(numbered, shown.data is not None)]
                else:
                    ending = "lost" if goes_on else "all"
                    usual = MOST_TRIES if goes_on else 1 if count >= A_PAGE else 0
                    ways = [(one, True) for one in find_sources(root, url, count)[:MOST_TRIES]]
                    ways += [(one, False) for one in usual_second_pages(root, url)[:usual]]
                ways = [way for way in ways if way[0] not in self._visited]
        if address:
            ways = [(address, shown.data is not None)]
        if ending == "all" and _is_incomplete(shown):
            ending = "partial"
        return Rest(ways, bool(address), bool(ways and (address or goes_on)), ending, self._place, shown.listing.quality,
                    self._frame, self._seen, self.words, self.searched)

    def _next(self, rest: Rest) -> Shown:
        """The next page, or None if there is none where it may be"""
        if rest.is_link:
            return self._open(rest.ways[0][0], is_source=rest.ways[0][1])
        for address, is_source in rest.ways:
            found = self._try(address, rest.place, is_source)
            if found and self._is_next(found, rest):
                return found
        return None

    def _is_next(self, found: Shown, rest: Rest) -> bool:
        """True if a page has more of the same list. Many sites show their first page again, or something else."""
        items, place = found.listing.items, found.listing.place
        new = sum(1 for item in items if identity(item) not in self._seen)
        is_same_list = place == rest.place or found.data is not None or _is_piece(found.root)
        return new >= max(1, len(items) / 2) and is_same_list and found.listing.quality >= rest.quality / 2

    # -------------------------------------------------------------- the search

    def _first(self, url: str, words: str, is_whole: bool) -> Shown:
        """The page of an address, or the results of its site for some words"""
        start = self.first = self.last = self._start(url, is_whole)
        if not words:
            return self._complete(start)
        if is_check(start.root, start.html, url=start.url):
            raise PageRefused("check")
        address = find_search_page(start.root, start.url, words) or self._described_search(start.root, start.url, words)
        form = None if address else find_search_form(start.root, start.url, words)
        address, values = form or (address, None)
        is_forbidden = bool(address) and not self._rules_of(address).allows(address)
        if address and not is_forbidden:
            self.report("search", {})
            try:
                found = self._open(address, values)
                self._has_searched(None if values else address)
                return found
            except PageRefused as e:
                if e.code not in ("missing", "trouble", "not a page", "error"):
                    raise
        for address in () if is_forbidden else usual_searches(start.root, start.url, words)[:MOST_TRIES]:
            found = self._try(address)
            if found and self._is_about(found, words, start):
                self.report("search", {})
                self._has_searched(address)
                return found
        why = "asks robots not to use its search" if is_forbidden else "has no search that can be used"
        logger.info(f"This site {why}: reading the page itself, and keeping what matches.")
        self.report("no search", {"forbidden": is_forbidden})
        return self._complete(start)

    def _has_searched(self, address: str):
        self.searched, self.search_page = True, address

    def _start(self, url: str, is_whole: bool) -> _Answer:
        """Asks for the first page. Typed without its beginning, an address may need another one, as in browsers."""
        host = urlsplit(url).netloc
        others = [] if is_whole else [url.replace("https:", "http:", 1)]
        if others and not host.startswith("www."):
            others.append(url.replace(host, f"www.{host}", 1))
        for address in (url, *others):
            try:
                if not self._rules_of(address).allows(address):
                    raise PageRefused("robots")
                self._visited.add(address)
                return self._download(address)
            except requests.ConnectionError:
                if address == (url, *others)[-1]:
                    raise

    def _is_about(self, found: Shown, words: str, start: _Answer) -> bool:
        """True if a page supposed to have the results for some words really has them"""
        titles = [item["title"] for item in found.listing.items]
        if found.listing.quality < POOR or found.root is None:
            return False
        before = {item["title"] for item in self._read(start).listing.items}
        if sum(1 for title in titles if title in before) > len(titles) / 2:
            return False  # these words were ignored
        said = found.root.xpath("//title//text() | //h1//text() | //h2//text() | //input/@value")
        return has_words(" ".join(said), words) or sum(1 for title in titles if has_words(title, words)) >= len(titles) / 5

    def _described_search(self, root, url: str, words: str) -> str:
        """The search that a site describes to browsers, for their address bar"""
        address = find_search_description(root, url)
        if address and same_site(address, url) and self._rules_of(address).allows(address):
            try:
                with self._turn(address):
                    answer = self._session.get(address, timeout=(10, 20))
                if answer.status_code == 200:
                    return read_search_description(answer.content[:200_000], address, words)
            except requests.RequestException as e:
                logger.debug(e)
        return None

    # ---------------------------------------------------------------- requests

    @staticmethod
    def _site(url: str) -> _Site:
        parts = urlsplit(url)
        return _sites.setdefault(f"{parts.scheme}://{parts.netloc}", _Site())

    def _rules_of(self, url: str) -> RobotRules:
        """The robots.txt of the site, read once in a while"""
        site = self._site(url)
        with self._alone(site):
            if time.monotonic() > site.rules_until:
                text = ""
                answer = self._session.get(urljoin(url, "/robots.txt"), timeout=(10, 20))
                if answer.status_code == 429 or answer.status_code >= 500:
                    raise PageRefused("robots later")
                if answer.status_code == 200:
                    text = answer.content[:1_000_000].decode("utf-8", "replace")
                site.rules, site.rules_until = RobotRules(text, ROBOT_NAME), time.monotonic() + RULES_LAST
                if site.rules.crawl_delay > self.delay:
                    logger.info(f"This site asks for {site.rules.crawl_delay:g} s between two pages")
        if site.rules.crawl_delay > LONGEST_WAIT:
            raise PageRefused("too slow", f"{site.rules.crawl_delay:g}")
        return site.rules

    @contextmanager
    def _alone(self, site: _Site):
        """Never two requests at the same time to a site"""
        while not site.turn.acquire(timeout=0.25):
            self._pause(0)
        try:
            yield
        finally:
            site.turn.release()

    @contextmanager
    def _turn(self, url: str):
        """Waits until the site may be asked again: never faster than it wants, nor than it answers"""
        site, rules = self._site(url), self._rules_of(url)
        with self._alone(site):
            self._pause(site.free_at - time.monotonic())
            start = time.monotonic()
            try:
                yield
            finally:
                now = time.monotonic()
                asked = max(self.delay * random.uniform(1, 1.2), rules.crawl_delay)
                site.free_at = max(start + asked, now + min(now - start, 5))

    def _pause(self, seconds: float):
        if seconds > 0:
            self.report("wait", {"seconds": seconds})
        if self._stop.wait(max(0, seconds)):
            raise PageRefused("stopped")

    def _check(self, status: int):
        """A refusal is a refusal: it is not worked around"""
        if status in (401, 403, 407, 451):
            raise PageRefused("refused", status)
        if status in (404, 410):
            raise PageRefused("missing", status)
        if status == 429:
            raise PageRefused("slow down")
        if status >= 400:
            raise PageRefused("trouble", status)

    def _download(self, url: str, form: list = None, is_source: bool = False, is_patient: bool = True) -> _Answer:
        """Asks for a page, and once more after a passing problem"""
        headers = {"Accept": _DATA} if is_source else {}
        for last_try in (False, True) if is_patient else (True,):
            try:
                with self._turn(url), self._send(url, form, headers) as answer:
                    body = b""
                    for piece in answer.iter_content(65536):
                        body += piece
                        if len(body) > MAX_SIZE:
                            raise PageRefused("heavy")
            except (requests.ConnectionError, requests.Timeout):
                if last_try:
                    raise
                self._pause(2)
                continue

            kind = answer.headers.get("Content-Type", "")
            if answer.status_code >= 400 or answer.status_code == 202:
                html = decode(body, kind)
                self.last = _Answer(answer.url, parse_html(html), html, None, False)
                if is_check(self.last.root, html, answer.status_code, answer.headers, answer.url):
                    raise PageRefused("check")
            if answer.status_code in (429, 500, 502, 503, 504) and not last_try:
                asked = answer.headers.get("Retry-After", "")
                pause = int(asked) if asked.isdigit() else 5
                if pause <= LONGEST_WAIT:
                    self._pause(pause)
                    continue
            self._check(answer.status_code)
            if kind and not re.search(r"html|xml|text/plain|json|javascript", kind, re.I):
                raise PageRefused("not a page", kind.split(";")[0])
            if not same_site(answer.url, url) and not self._rules_of(answer.url).allows(answer.url):
                raise PageRefused("robots")
            return self._answer(answer.url, decode(body, kind))

    def _send(self, url: str, form: list, headers: dict):
        options = {"headers": headers, "timeout": (10, 30), "stream": True}
        return self._session.post(url, data=form, **options) if form else self._session.get(url, **options)

    def _answer(self, url: str, text: str) -> _Answer:
        """
        What a site sent, as a page

        Scripts often ask for a piece of page, or for data. It is put back in a page like
        the one that asked for it, then read in the same way.
        """
        written, data = re.sub(r"^\s*\)\]\}',?", "", text).strip(), None  # some write these signs before their data
        if written[:1] in ("[", "{"):
            try:
                data = json.loads(written, strict=False)
            except (ValueError, RecursionError):
                pass
        if data is not None:
            held = written.replace("</", "<\\/")
            root = parse_html(f'{self._frame}{html_in([data])}<script type="application/json">{held}</script>')
            return _Answer(url, root, text, data, True)
        is_piece = bool(self._frame) and not _WHOLE.search(text[:20_000])
        return _Answer(url, parse_html(self._frame + text if is_piece else text), text, None, is_piece)


_WHOLE = re.compile(r"<(?:html|body|head|!doctype|\?xml)\b|<\?xml", re.I)


def _is_piece(root) -> bool:
    """True for what was put back in a page: see _answer"""
    return root is not None and root.get("data-piece") is not None


def _refuse_walls(answer: _Answer, shown: Shown) -> None:
    """Says that a site checks its visitors, or that it asks them to sign in, rather than read what it shows instead"""
    if shown.listing.quality < POOR or _is_short(shown.listing.items):
        if is_check(answer.root, answer.html, url=answer.url):
            raise PageRefused("check")
        if asks_to_sign_in(answer.root, answer.url):
            raise PageRefused("account")


def _refuse_others(answer: _Answer, shown: Shown) -> None:
    """The same for a page that has no list, when its sentences say why: see kinds.py"""
    if shown.listing.quality < POOR and answer.data is None and not answer.is_piece:
        kind = kind_of(answer.root)
        if kind != "other":
            raise PageRefused(kind)


def _sizes(lists: list) -> list:
    """The lists of a page, as (number of items, first item)"""
    return [(len(set(map(identity, one.items))), one.items[0]["title"]) for one in lists if one.items]


def _is_short(items: list) -> bool:
    """True for a few lines without any price or rating: the parts of a site, a banner about cookies..."""
    return len(items) <= 12 and all(item[name] == "N/A" for item in items for name in ("price", "rating"))


def _is_incomplete(shown: Shown) -> bool:
    """True if the list seems to be missing: it is probably built by the scripts of the page"""
    if shown.root is None or shown.root.find(".//script") is None:
        return False
    items = shown.listing.items
    if shown.listing.quality >= POOR:
        # A few links to the parts of the site, and grey boxes where the products will be
        return _is_short(items) and waits(shown.root)
    only_links = all(item[name] == "N/A" for item in items for name in ("price", "rating", "image", "details"))
    return not items or only_links and len(items[0]) <= len(FIELDS) or len(words_of(shown.root)) < 1200


def scrape_all(urls: list, options: dict = None, report=None, reader=ListScraper, **reading) -> list:
    """
    Reads several addresses, the different sites at the same time

    Never two requests at once to one site: its addresses are read one after
    the other.

    Args:
        urls: Addresses of the lists
        options: Arguments for the reader
        report: Optional function called with (site, what happens, details as a dict)
        reader: ListScraper, or Agent to look elsewhere when a site gives nothing
        reading: Arguments for its method scrape, the same for each address

    Returns:
        List of items in the order of the addresses, with the site of each one
    """
    sites, scrapers = {}, []
    for number, url in enumerate(urls):
        sites.setdefault(site_of(full_address(url)), []).append((number, url))

    def read(site: str) -> list:
        def tell(what, details):
            if report:
                report(site, what, details)

        scraper = reader(report=tell, **(options or {}))
        scrapers.append(scraper)
        return [(number, [{"site": scraper.elsewhere or site, **item} for item in scraper.scrape(url, **reading)])
                for number, url in sites[site]]

    pool = ThreadPoolExecutor(min(len(sites), SITES_AT_ONCE) or 1)
    try:
        results = sorted((part for parts in pool.map(read, sites) for part in parts), key=lambda part: part[0])
    except BaseException:  # Ctrl+C: nothing goes on in the background
        for scraper in scrapers:
            scraper.stop()
        raise
    finally:
        pool.shutdown()
    return [item for _, items in results for item in items]
