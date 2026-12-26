"""
The agent: decides alone what to do when a site gives nothing, until it has a list.

It looks at how each reading ends, and chooses what comes next: the words in the
language of the site, fewer words, a link that leads to what is looked for, the home
page... When nothing works there, it looks for the same thing on other sites.

A site that checks its visitors, or that refuses programs, is never forced: the person
who uses the program may open it in a window, and answer it (see popup.py). Otherwise,
the agent looks elsewhere.

knowledge.txt says what the agent starts with. What it learns is kept in agent.json, in
the folder of the program: see files.own_folder.
"""

import json
import logging
import re
import time
import unicodedata
from collections import namedtuple
from functools import lru_cache
from pathlib import Path
from threading import Lock
from urllib.parse import quote, quote_plus, unquote, urljoin, urlsplit

from .files import own_folder
from .filters import has_words, plain_words, useful_words
from .items import POOR, quality
from .kinds import says_nothing_found
from .navigate import domain_of, find_language, find_links, find_search_page, words_asked
from .popup import Closed, Popup, find_browser
from .scraper import ListScraper, full_address, site_of

logger = logging.getLogger(__name__)

FILE = Path(__file__).with_name("knowledge.txt")
LANGUAGES = "en fr de es it pt nl da no sv fi ar".split()  # those of the names of [words], in this file

READINGS = 5         # of the site that is asked for, at most
OTHERS = 3           # other sites, one after the other...
OTHER_READINGS = 3   # ... and readings of each one
LONGEST = 60         # nothing new is tried after this time, in seconds
PATIENCE = 900       # how long the window of a site waits for the person, in seconds
LOOK_EVERY = 0.8     # and how often the program looks at it
CLOSED_FOR = 7 * 24 * 3600  # a site that has refused programs is not proposed again before, in seconds
MOST_SITES = 200     # remembered

# What a page is worth: RIGHT is what is looked for, ENOUGH is no reason to leave this site,
# and what is below LEAST is not shown for another site than the one that is asked for
RIGHT, ENOUGH, LEAST = 1, 0.5, 0.2

# After these endings, nothing else is tried on the same site...
_WALLS = frozenset(("check", "refused", "account", "robots", "robots later", "too slow", "slow down", "trouble", "silent", "heavy"))
# ... and after these, a person may still get what a program does not
OPENED = frozenset(("check", "refused", "account", "choice", "robots", "too slow", "drawn", "partial"))
# These come from the person: a mistake, or the button that stops
_STOPS = frozenset(("stopped", "card", "not a page"))

# What the sites that sell everything do not have
_NOT_SOLD = frozenset(("jobs", "homes", "food", "films"))
# Where the thing comes last: "laptop bag", when it is first in "sac pour ordinateur"
_THING_LAST = frozenset(("en", "de", "nl", "da", "no", "sv", "fi"))
_LINKS = re.compile(r"\s(?:with|without|for|avec|sans|pour|mit|ohne|für|con|sin|senza|para|per|com|sem|met|zonder|voor|med|uden|uten|utan|til|till|för|مع|ل)\s", re.I)

# way: "ask" uses the search of the site for these words, "read" reads a page that is
# already about them, "sift" keeps only what has these words in a page about more than that
Step = namedtuple("Step", "way url words")
Found = namedtuple("Found", "worth page")
Site = namedtuple("Site", "country language url topics search")
Place = namedtuple("Place", "country languages")
# names: {language: [what this thing is called]}; language: the one of the name that was met
Thing = namedtuple("Thing", "topic names language")
Met = namedtuple("Met", "thing start end")


# ------------------------------------------------------------------ what it knows

@lru_cache(maxsize=1)
def _knowledge() -> dict:
    """The parts of knowledge.txt: {"sites": [["gb", "en", "https://..."], ...], ...}"""
    parts, part = {}, None
    for line in FILE.read_text(encoding="utf-8").splitlines():
        if line.startswith("["):
            part = parts.setdefault(line.strip("[] "), [])
        elif line and not line.startswith("#"):
            part.append([cell.strip() for cell in line.split("|")])
    return parts


@lru_cache(maxsize=1)
def _names() -> dict:
    """What each name stands for: {"pc portable": [Thing("computers", {"en": ["laptop", ...], ...}, "fr")], ...}"""
    found = {}
    for topic, *cells in _knowledge()["words"]:
        names = {language: [name.strip() for name in cell.split(";")] for language, cell in zip(LANGUAGES, cells)}
        for language in names:
            for name in names[language]:
                found.setdefault(" ".join(plain_words(name)), []).append(Thing(topic, names, language))
    for topic, all_names in _knowledge()["names"]:
        for name in all_names.split():
            found.setdefault(" ".join(plain_words(name)), []).append(Thing(topic, {}, ""))
    return found


@lru_cache(maxsize=1)
def _spoken() -> dict:
    """The languages of each country: {"tn": ["fr", "ar"], ...}"""
    spoken = {}
    for language, countries in _knowledge()["languages"]:
        for country in countries.split():
            spoken.setdefault(country, []).append(language)
    return spoken


_lock = Lock()


def _memory() -> dict:
    """
    What the agent has learnt from the sites it has read

    "searches": {site: address of its results}, "closed": {site: when it refused programs},
    "good": {site: [country, language, address, what is found there]}
    """
    parts = {"searches": {}, "good": {}, "closed": {}}
    try:
        kept = json.loads((own_folder() / "agent.json").read_text(encoding="utf-8"))
        return {part: dict(kept.get(part) or {}) for part in parts}
    except (OSError, ValueError, TypeError, AttributeError):
        return parts


def _remember(part: str, site: str, value) -> None:
    with _lock:
        known = _memory()
        if known[part].pop(site, None) == value:
            return
        known[part][site] = value  # the last one of the file: the oldest ones are forgotten first
        known[part] = dict(list(known[part].items())[-MOST_SITES:])
        try:
            file = own_folder() / "agent.json"
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(json.dumps(known, indent=1, ensure_ascii=False), encoding="utf-8")
        except OSError as e:
            logger.debug(e)


# --------------------------------------------------------------- words and places

def _thing_in(words: str, languages=()) -> Met:
    """What some words name, and where they do, or None. The names in these languages come first."""
    text = "".join(unicodedata.normalize("NFKD", sign)[0] for sign in words)  # without accents, and as long as before
    places = [found.span() for found in re.finditer(r"[^\W\d_]+|\d+", text)]
    met = []
    for size in (3, 2, 1):
        for i in range(len(places) - size + 1):
            start, end = places[i][0], places[i + size - 1][1]
            for thing in _names().get(" ".join(plain_words(text[start:end])), ()):
                # "four" is an oven in French: not in "four seasons tent" on a British site
                if thing.language in languages or end - start > 4 or not thing.names or not plain_words(text[:start] + text[end:]):
                    met.append(Met(thing, start, end))
    link = _LINKS.search(text)  # what comes after it goes with the thing
    main = [one for one in met if one.end <= link.start()] if link else []

    def rank(one):
        is_last = one.thing.language in _THING_LAST
        return (one.thing.language in languages, bool(one.thing.names), one.end if is_last else -one.start, one.end - one.start)

    return max(main or met, key=rank, default=None)


def _besides(words: str, met: Met) -> str:
    """The words without the name of the thing: "lenovo" for "lenovo laptop" """
    return " ".join(f"{words[:met.start]} {words[met.end:]}".split())


def _say_in(words: str, languages: list) -> str:
    """The same words with the name that this thing has in the first of these languages, or None if there is nothing to change"""
    met = _thing_in(words, languages)
    if not met or met.thing.language in languages:
        return None
    name = next((met.thing.names[language][0] for language in languages if met.thing.names.get(language)), None)
    return name and " ".join(f"{words[:met.start]}{name}{words[met.end:]}".split())


def _is_told(words: str) -> bool:
    """True if some words are only brands and numbers, that are the same in every language"""
    return all(word.isdigit() or any(not thing.names for thing in _names().get(word, ())) for word in useful_words(words))


def _fewer(words: str, languages: list) -> list:
    """Shorter searches: "lenovo legion 5 pro 16 GB laptop" gives "lenovo legion 5 pro", then "laptop" """
    met, link = _thing_in(words, languages), _LINKS.search(words)
    all_words = words[:link.start()].split() if link else words.split()
    shorter = [" ".join(all_words)] if link else [" ".join(all_words[:(len(all_words) + 1) // 2])] if len(all_words) > 2 else []
    shorter.append(words[met.start:met.end] if met else all_words[0])
    return [one for one in dict.fromkeys(shorter) if one != words]


def _share(items: list, words: str) -> float:
    """The part of some items that are about what is looked for, whatever their language"""
    wanted, met = useful_words(words), _thing_in(words)
    is_general = bool(met) and not useful_words(_besides(words, met))  # "laptop" and not "lenovo laptop"

    def is_about(title: str) -> bool:
        said, title = plain_words(title), title.lower()
        # Some writings put no space between their words
        if 2 * sum(1 for word in wanted if word in said or not word.isascii() and word in title) >= len(wanted):
            return True
        return is_general and any(thing.topic == met.thing.topic for size in (1, 2, 3) for i in range(len(said) - size + 1)
                                  for thing in _names().get(" ".join(said[i:i + size]), ()))

    return sum(is_about(item["title"]) for item in items) / len(items) if items else 0


def _words_in(url: str) -> str:
    """What the address of a page is about: "gaming laptops" for /c/gaming-laptops/1234, or an empty text"""
    asked = words_asked(url)
    if asked:
        return asked
    for part in reversed(unquote(urlsplit(url).path).split("/")):
        words = " ".join(re.sub(r"\.\w{2,5}$|[-_+]", " ", part).split())
        if _thing_in(words):
            return words[:80]
    return ""


def _known_as(url: str) -> tuple:
    """(country, what is found there) for a well-known site, or (None, [])"""
    name = domain_of(url).split(".")[0]
    for country, topics, names in _knowledge()["known"]:
        if name in names.split():
            return None if country == "--" else country, topics.split()
    return None, []


def _place_of(url: str, root=None) -> Place:
    """Where a site is and what is spoken there, from its address and from what its page says"""
    spoken, languages = _spoken(), {language for language, _ in _knowledge()["languages"]}
    parts = site_of(url).split(".")
    end = {"uk": "gb"}.get(parts[-1], parts[-1])
    country = end if end in spoken and (end != "co" or len(parts) > 2 and parts[-2] == "com") else None
    said = re.match(r"([a-z]{2})(?:[-_]([a-z]{2}))?(?![a-z])", (root.get("lang") or "").lower()) if root is not None else None
    language, region = said.groups() if said else (None, None)
    for part in urlsplit(url.lower()).path.split("/")[1:3]:  # /fr/, /en-gb/, /gb/en/
        for code in re.split("[-_]", part):
            if code == "uk":
                region = region or "gb"
            elif not language and code in languages:
                language = code
            elif code in spoken:
                region = region or code
    country = country or (region if region in spoken else None) or _known_as(url)[0]
    return Place(country, [language] if language in languages else spoken.get(country, []))


# --------------------------------------------------------------------- the sites

def _filled(address: str, words: str) -> str:
    """Puts the words in an address of knowledge.txt or of agent.json"""
    for sign, written in (("{+}", quote_plus(words)), ("{-}", "-".join(map(quote, words.split()))),
                          ("{_}", "_".join(map(quote, words.split())))):
        address = address.replace(sign, written)
    return address


def search_address(url: str, words: str) -> str:
    """Where a person finds the results of a site for some words, or None if it is not known"""
    name = domain_of(url)
    known = _memory()["searches"].get(name) or next(
        (address for one, address in _knowledge()["searches"] if one == name.split(".")[0]), None)
    return urljoin(url, _filled(known, words)) if isinstance(known, str) else None


def _open_sites() -> list:
    """The sites that let programs read them: first those that were read well for this person"""
    known, found = _memory(), {}
    learnt = [Site(*cells[:3], cells[3].split(), known["searches"].get(name, "")) for name, cells in known["good"].items()
              if isinstance(cells, list) and len(cells) == 4 and all(isinstance(cell, str) for cell in cells)]
    given = [Site(country, language, url, topics.split(), "".join(search))
             for country, language, url, topics, *search in _knowledge()["sites"]]
    for site in (*learnt, *given):
        closed = known["closed"].get(domain_of(site.url), 0)
        if not isinstance(closed, (int, float)) or time.time() - closed > CLOSED_FOR:
            found.setdefault((domain_of(site.url), site.country), site)
    return list(found.values())


def other_sites(url: str, words: str = None, root=None) -> list:
    """
    Where to look for the same thing, the most useful sites first, as (Site, the words to use there)

    Args:
        url: The site that was asked for
        words: What is looked for there, if it is known
        root: One of its pages, if there is one
    """
    (country, languages), sold = _place_of(url, root), _known_as(url)[1]
    met = _thing_in(words, languages) if words else None
    topics = {met.thing.topic} if met else set() if words else set(sold)
    if not words and not topics:
        return []  # nobody knows what this site has
    # The languages where these words are understood. The name of a brand is the same in all of them.
    named = _names().get(" ".join(plain_words(words[met.start:met.end])), ()) if met else ()
    understood = {thing.language for thing in named} if met else set(languages or ["en"])
    can_say = met and _is_told(_besides(words, met))
    languages = languages or [language for language in LANGUAGES if language in understood][:1] or ["en"]

    found = []
    for site in _open_sites():
        is_near, is_same, knows = site.country == country, site.language in languages, bool(topics.intersection(site.topics))
        said = (words if not words or "" in understood or site.language in understood
                else _say_in(words, [site.language]) if can_say or is_near or is_same else None)
        has_it = (knows or "everything" in site.topics and not topics & _NOT_SOLD
                  or "everything" in topics and is_near and not _NOT_SOLD.issuperset(site.topics))
        if domain_of(site.url) != domain_of(url) and has_it and (said or not words):
            found.append((4 * is_near + 2 * is_same + 2 * knows + bool(site.search), site, said))
    return [(site, said) for _, site, said in sorted(found, key=lambda one: -one[0])]


# --------------------------------------------------------------------- the agent

class Agent(ListScraper):
    """A ListScraper that decides alone what to do next when a site gives nothing"""

    def __init__(self, stays: bool = False, asks: bool = False, answer: str = None, taken: dict = None, **options):
        """
        Args:
            stays: True to never look on another site
            asks: True to stop at a site that a person may open: .is_for_people then says so
            answer: What this person has said: "open" to see the site in a window, "elsewhere" to look on other ones
            taken: {other site: the one it replaces}, shared by the agents that must not all read the same one
            options: Those of ListScraper
        """
        super().__init__(**options)
        if answer == "elsewhere":  # these were for the site that is left
            self.card, self.rank = None, 0
        self.is_for_people = False
        self._stays, self._asks, self._choice = stays, asks, answer
        self._taken = {} if taken is None else taken
        self._why, self._has_nothing = None, False
        self._until = 0

    def pages(self, url: str, search: str = None, rest=None):
        """Reads a list page by page, as ListScraper does, wherever it is. .elsewhere is the other site, if it is on another one."""
        self.elsewhere, self.is_for_people = None, False
        if (rest or self.card or self.rank) and self._choice != "open":  # the person knows which list they want
            yield from super().pages(url, search, rest)
            self.is_for_people = self._may_be_opened(self.ended)
            return
        full_address(url)  # refuses what is not an address
        start = time.monotonic()
        self._until, self._why, self._has_nothing = start + LONGEST, None, False
        page = self._choose(url, search)
        if not page:
            return
        if self.elsewhere:
            self.report("elsewhere", {"site": self.elsewhere})
        yield page._replace(seconds=time.monotonic() - start)
        if page.rest:
            for number, later in enumerate(super().pages(page.following or page.url, None, page.rest), 2):
                yield later._replace(number=number)
            self.is_for_people = self._may_be_opened(self.ended)
        else:  # it was shown to a person, who opens the next one
            self._end("shown" if page.following else "all")

    # ------------------------------------------------------------ the decisions

    def _may_be_opened(self, why: str) -> bool:
        """True if a person could get further than the program, and has not been asked yet"""
        return self._choice is None and why in OPENED and find_browser() is not None

    def _choose(self, url: str, words: str):
        """The first page of the best list, or None: .ended then says how the site has answered"""
        found, asked = Found(0, None), full_address(url)
        if self._choice == "open":
            page = self._with_person(asked, words)
            if page or self.ended == "stopped":
                return page
        elif self._choice != "elsewhere":
            found = self._explore([Step("ask" if words else "read", url, words)], READINGS, is_asked=True)
        if self.ended in _STOPS or found.worth >= ENOUGH:
            return found.page
        why = self._why or ("no list", "")
        if self._has_nothing and not found.page:  # an answer, and not a problem
            self._end("empty")
            return None
        self.is_for_people = self._may_be_opened(why[0])
        if self.is_for_people and self._asks:
            self._end(*why)
            return None
        if not self._stays:
            found = self._elsewhere(asked, words, found)
        if not found.page and self._choice == "elsewhere":  # the site itself may have a little
            found = self._explore([Step("ask" if words else "read", url, words)], READINGS, is_asked=True)
        if not found.page and self.ended != "stopped":
            self._end(*why)
        return found.page

    def _elsewhere(self, asked: str, words: str, found: Found) -> Found:
        """The best page of the other sites, if it is better than what is already found"""
        seen = self.first.root if self.first and self._why is None else None
        tried = 0
        self.report("leave", {})
        for site, said in other_sites(asked, words or _words_in(asked) or None, seen):
            name = domain_of(site.url)
            if tried == OTHERS or time.monotonic() > self._until or self.ended == "stopped":
                break
            if self._taken.setdefault(name, asked) != asked:
                continue
            tried += 1
            other = self._explore([Step("ask", site.search or site.url, said) if said else Step("read", site.url, None)], OTHER_READINGS)
            if other.worth >= LEAST and other.worth > found.worth:
                if self.elsewhere:
                    self._taken.pop(domain_of(self.elsewhere), None)
                found, self.elsewhere = other, site_of(other.page.url)
                if found.worth >= RIGHT:
                    break
            else:
                self._taken.pop(name, None)
        return found

    def _explore(self, steps: list, most: int, is_asked: bool = False) -> Found:
        """The best page of a site after a few readings, each one telling what to try next"""
        best, done = Found(0, None), set()
        while steps and len(done) < most and time.monotonic() < self._until:
            step = steps.pop(0)
            if step in done:
                continue
            done.add(step)
            page = self._look(step)
            worth = self._worth(page, is_asked)
            logger.info(f"{step.way} {step.url} {step.words or ''}: {f'worth {worth:.2f}' if page else self.ended}")
            if worth > best.worth:
                best = Found(worth, page)
            if is_asked:
                self._note(page)
            if worth >= RIGHT:
                self._learn(is_asked)
            if self.ended in ("check", "refused", "account", "robots", "too slow"):
                _remember("closed", domain_of(full_address(step.url)), int(time.time()))
            if worth >= RIGHT or self.ended in _STOPS:
                break
            steps = self._next_steps(step, page) + steps
        return best

    def _look(self, step: Step):
        """The first page of a list, or None: .ended then says why"""
        address = _filled(step.url, step.words) if step.words else step.url
        is_known = address != step.url  # the address of a search, already
        reading = super().pages(address, step.words if step.way == "ask" and not is_known else None)
        page = next(reading, None)
        if page and not page.items:
            page = next(reading, None)  # the scraper now says what is wrong
        if page and (is_known or step.way != "ask") and step.words:
            self.words, self.searched = step.words, step.way != "sift"
            page = page._replace(rest=page.rest._replace(words=self.words, searched=self.searched))
        return page

    def _worth(self, page, is_asked: bool) -> float:
        """How well a page answers what is looked for, from 0 to 1"""
        if not page:
            if self.ended == "empty" or self.ended == "nothing" and says_nothing_found(self.last.root):
                self._has_nothing |= is_asked
            return 0
        is_partial = page.rest.ending == "partial"
        if not self.words:
            return LEAST if is_partial else RIGHT
        if not self.searched:  # the page itself: only what has all the words will be kept
            has_some = any(has_words(item["title"], self.words) for item in page.items)
            if is_partial or not has_some:
                return 0.6 if is_asked and page.following and not is_partial else 0.05
            return 0.6 if is_asked else 0.4
        share = _share(page.items, self.words)
        if share >= LEAST:
            return 0.3 if is_partial else RIGHT
        if is_asked and says_nothing_found(self.last.root):
            self._has_nothing = True
            return 0
        # Its own results, in words that are not known here
        return 0.6 if is_asked and not is_partial else 0.1

    def _note(self, page) -> None:
        """Keeps the reason why the site that is asked for cannot be read: first those that a person can do something about"""
        is_forbidden = bool(self.search_page) and not self.searched
        why = ("partial" if page.rest.ending == "partial" else "robots" if is_forbidden else None) if page else self.ended
        if why and (not self._why or why in OPENED and self._why[0] not in OPENED):
            self._why = why, "" if page else self.detail

    def _next_steps(self, step: Step, page) -> list:
        """What to try next on the same site, the most promising first"""
        why = None if page else self.ended
        if why in _STOPS or why in _WALLS and why != "robots":
            return []
        seen, words = self.first or self.last, step.words
        url, root = (seen.url, seen.root) if seen else (full_address(step.url), None)
        home = urljoin(url, "/")
        if why in ("robots", "missing", "error"):  # another way in, that is open to programs
            words = words or _words_in(full_address(step.url)) or None
            return [Step("ask" if words else "read", home, words)] if url.rstrip("/") != home.rstrip("/") else []
        if why == "choice":
            wanted = re.findall(r"\b[a-z]{2}\b(?!-)", (self._session.headers.get("Accept-Language") or "").lower())
            link = find_language(self.last.root, self.last.url, [*wanted, "en"])  # a language, and never an age
            return [step._replace(url=link)] if link else []
        if not words:
            return [Step("read", link, None) for link in find_links(root, url)[:2]]

        languages = _place_of(url, root).languages
        other, met = _say_in(words, languages), _thing_in(words, languages)
        links = [Step("read", link, words) for link in find_links(root, url, [words] + ([other] if other else []))[:2]]
        if met:
            left = _besides(words, met)
            names = [name for language in languages for name in met.thing.names.get(language, ())]
            links += [Step("sift", link, left) if useful_words(left) else Step("read", link, words)
                      for link in find_links(root, url, names)[:2]]
        if step.way != "ask":
            return links
        asked = [step._replace(words=one) for one in ([other] if other else []) + _fewer(words, languages)]
        has_searched = not page or self.searched
        return ([asked.pop(0)] if other and has_searched else []) + links + (asked if has_searched else [])

    def _learn(self, is_asked: bool) -> None:
        """Remembers where the search of a site is, and what is found there"""
        words, url = self.words, self.last.url
        if not is_asked or not self.search_page or not self.searched:
            return
        name, written, met = domain_of(url), quote_plus(words), _thing_in(words)
        place = _place_of(url, self.first and self.first.root)
        if self.search_page.count(written) == 1 and met and place.languages:
            _remember("searches", name, self.search_page.replace(written, "{+}"))
            topics = set((_memory()["good"].get(name) or [""])[-1].split()) | {met.thing.topic}
            _remember("good", name, [place.country or "--", place.languages[0], urljoin(url, "/"), " ".join(sorted(topics))])

    # --------------------------------------------------------- with the person

    def _with_person(self, url: str, words: str):
        """
        Shows the site to the person, and reads the list that they have on the screen

        They answer what the site asks: the program only opens the address, and the
        results of the site for the words. None once they have closed the window.
        """
        known = search_address(url, words) if words else None
        goes = 2 if words else 0  # how many times these results may still be opened, when another page is shown
        seen = page = before = None
        times, limit = 0, time.monotonic() + PATIENCE
        self.report("open", {})
        try:
            with Popup(known or url, self._stop) as window:
                while time.monotonic() < limit and not self._stop.wait(LOOK_EVERY):
                    last, seen = seen, window.look()
                    if not seen:
                        continue
                    if seen != last:
                        page = self._on_screen(seen, words)
                    if not page and self.ended != "no list":
                        before = None  # the site still asks something
                        continue
                    is_right = bool(page) and (_share(page.items, words) >= LEAST if words else quality(page.items) >= POOR)
                    results = find_search_page(self.last.root, seen[0], words) if goes and not is_right else None
                    if results and seen[0] not in (results, known):
                        goes -= 1
                        window.go(known or results)
                        continue
                    now = page and (page.url, len(page.items))
                    times, before = times + 1 if now and now == before else 0, now
                    # The list has stopped growing. In words that are not known here, its address tells what it is about
                    if times >= 1 and is_right or times >= 5 and words and words_asked(seen[0]).lower() == words.lower():
                        self._learn_from_screen()
                        return page
        except Closed as e:
            logger.debug(e)
        self._end("stopped" if self._stop.is_set() else "refused")
        return None

    def _on_screen(self, seen: tuple, words: str):
        """The list of a page as it is shown, or None: .ended then says what is there instead"""
        address, html = seen
        page = next(self.given(html, address, is_shown=True), None)
        self.words, self.searched = words, bool(words)
        return page

    def _learn_from_screen(self) -> None:
        """Remembers where the search of this site is, to open its window there"""
        sign = "listscraperwords"
        found = find_search_page(self.last.root, self.last.url, sign)
        if found and found.startswith("http") and found.count(sign) == 1:
            _remember("searches", domain_of(self.last.url), found.replace(sign, "{+}"))
