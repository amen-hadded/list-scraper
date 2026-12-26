"""
The command: opens the window, or reads the addresses it is given
"""

import argparse
import locale
import logging
import re
import shutil
import sys
import time
from pathlib import Path

from . import __version__
from .agent import OPENED, Agent
from .files import WRITERS, save as save_file
from .filters import ORDERS, apply_filters, sort_items
from .navigate import domain_of
from .saved import is_saved_page
from .scraper import ListScraper, decode, full_address, scrape_all, site_of
from .server import PORT, open_window

logger = logging.getLogger(__name__)

SHOWN = 30  # lines printed in the terminal; the file has them all

BY_HAND = "To open this site yourself, and let its list be read there, add --open."


def _count(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def parse_arguments(argv=None):
    parser = argparse.ArgumentParser(
        prog="list-scraper",
        description="Reads the list shown by a web page (products, ads, articles, tables...) and saves it. "
                    "Without any address, shows its window: a page of this computer, that your browser opens.")
    parser.add_argument("addresses", nargs="*", metavar="address",
                        help="page that shows a list, or the file of a saved page; several sites are read at the same time")
    parser.add_argument("--version", action="version", version=f"list-scraper {__version__}")
    parser.add_argument("--menu", action="store_true", help="choose everything in the terminal, Amazon search included")
    parser.add_argument("--port", type=int, default=PORT, help="port of the window (default: %(default)s)")
    parser.add_argument("--no-open", action="store_true", help="do not open the window by itself: only say its address")
    parser.add_argument("-v", "--verbose", action="store_true", help="say all that happens")

    read = parser.add_argument_group("what to read")
    read.add_argument("-n", "--max", type=_count, metavar="N", help="number of items, over as many pages as needed")
    read.add_argument("-p", "--pages", type=_count, metavar="N", help="number of pages (default: 1, or up to 50 with -n)")
    read.add_argument("-s", "--search", metavar="WORDS", help="use the search box of the site first")
    read.add_argument("--stay", action="store_true", help="never read another site when this one gives nothing")
    read.add_argument("--open", action="store_true",
                      help="open the site in a window, where you answer what it asks: its list is then read there, one page at a time")
    read.add_argument("--list", type=_count, default=1, metavar="N",
                      help="which list of the page, if it has several (default: the main one)")
    read.add_argument("--card", metavar="CSS", help="CSS selector of one entry, if the automatic choice is wrong")
    keep = parser.add_argument_group("what to keep")
    keep.add_argument("--contains", metavar="TEXT", help="titles that contain this text")
    keep.add_argument("--min-price", type=float, metavar="N")
    keep.add_argument("--max-price", type=float, metavar="N")
    keep.add_argument("--min-rating", type=float, metavar="N")
    keep.add_argument("--keep-all", action="store_true", help="with --search, keep what does not match too")

    result = parser.add_argument_group("the result")
    result.add_argument("--sort", choices=ORDERS)
    result.add_argument("-o", "--output", default="results.csv", metavar="FILE",
                        help="a .csv, .xlsx or .json file (default: %(default)s)")
    args = parser.parse_args(argv)
    if Path(args.output).suffix.lower()[1:] not in WRITERS:
        parser.error("the name of the file must end with .csv, .xlsx or .json")
    return args


def tell(site: str, what: str, details: dict) -> None:
    """Says what happens while a site is read"""
    text = {
        "page": lambda: f"page {details['number']}, {details['new']} items",
        "wait": lambda: f"waiting {details['seconds']:.0f} s, as this site asks" if details["seconds"] > 3 else "",
        "search": lambda: "using the search of the site",
        "no search": lambda: ("it asks programs not to use its search" if details["forbidden"]
                              else "it has no search that can be used") + ": reading the page itself",
        "leave": lambda: "",
        "elsewhere": lambda: f"nothing could be read here: these results are from {details['site']}",
        "open": lambda: "answer this site in its window: its list is read as soon as it is shown",
        "removed": lambda: f"{details['count']} left out: {details['why']}",
        "ended": lambda: (f"{details['why']} {BY_HAND}" if details.get("code") in OPENED and not details["read"]
                          or details.get("code") == "partial" else details["why"]),
    }[what]()
    if text:  # in one go: several sites talk at the same time
        print(f"{site}: {text}\n", end="", file=sys.stderr, flush=True)


def show(items: list) -> None:
    """Prints the first items, one per line"""
    def known(item, name):
        return "" if item.get(name, "N/A") == "N/A" else str(item[name])

    rows = [(str(n), known(item, "title"), known(item, "price"), known(item, "rating"), item.get("site", ""))
            for n, item in enumerate(items[:SHOWN], 1)]
    sizes = [max(len(row[i]) for row in rows) for i in range(5)]
    room = shutil.get_terminal_size((100, 24)).columns - 1 - sum(size + 2 for i, size in enumerate(sizes) if i != 1 and size)
    sizes[1] = max(20, min(sizes[1], room))
    for number, title, price, rating, site in rows:
        title = title if len(title) <= sizes[1] else title[:sizes[1] - 1] + "…"
        cells = (number.rjust(sizes[0]), title.ljust(sizes[1]), price.rjust(sizes[2]), rating.rjust(sizes[3]), site)
        print("  ".join(cell for cell, size in zip(cells, sizes) if size).rstrip())
    if len(items) > SHOWN:
        print(f"... and {len(items) - SHOWN} more")


def save(items: list, name: str) -> Path:
    """Saves the items, under another name if the file is open in a spreadsheet. Returns the name, or None."""
    path = Path(name)
    other = path.with_name(f"{path.stem}-{time.strftime('%H%M%S')}{path.suffix}")
    return next((candidate for candidate in (path, other) if save_file(items, str(candidate))), None)


def languages() -> str:
    """The language of this computer, as browsers say it to the sites"""
    name = (locale.getlocale()[0] or "").lower().split("_")[0]  # "fr_FR", or "French_France" on Windows
    code = locale.locale_alias.get(name, name)[:2]
    return None if not re.fullmatch("[a-z]{2}", code) else code if code == "en" else f"{code},en;q=0.5"


def read_file(name: str, options: dict) -> list:
    """The items of a page that was saved on this computer"""
    scraper = ListScraper(**options)
    items = [{"site": site_of(page.url) or Path(name).stem, **item}
             for page in scraper.given(decode(Path(name).read_bytes())) for item in page.items]
    tell(Path(name).name, "ended", {"why": f"{len(items)} items" if items else scraper.ending})
    return items


def read_addresses(args) -> int:
    """Reads, prints and saves the lists. Returns the exit code of the command."""
    filters = {"filter_term": args.contains, "min_price": args.min_price, "max_price": args.max_price,
               "min_rating": args.min_rating}
    if args.keep_all:
        filters["search"] = None
    options = {"card": args.card, "rank": args.list - 1}
    files = [name for name in args.addresses if is_saved_page(name)]
    addresses = [name for name in args.addresses if name not in files]
    items = apply_filters([item for name in files for item in read_file(name, options)], filters)
    if addresses:
        taken = {domain_of(full_address(one)): full_address(one) for one in addresses}
        options.update(languages=languages(), stays=args.stay, answer="open" if args.open else None, taken=taken)
        items += scrape_all(addresses, options, tell, Agent, max_pages=args.pages, max_results=args.max, search=args.search,
                            filters=filters)
    if not items:
        print("Nothing to save.", file=sys.stderr)
        return 1
    asked = {site_of(full_address(one)) for one in addresses}
    if len({item["site"] for item in items}) == 1 and (not asked or items[0]["site"] in asked):
        items = [{name: value for name, value in item.items() if name != "site"} for item in items]
    if args.sort:
        items = sort_items(items, args.sort)

    show(items)
    file = save(items, args.output)
    if not file:
        return 1
    print(f"\n{len(items)} items saved in {file}")
    return 0


def main(argv=None) -> int:
    """Entry point of the command. Returns its exit code."""
    # Windows consoles and redirected output may not be in UTF-8
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    args = parse_arguments(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING, format="%(message)s")
    for noisy in ("urllib3", "selenium"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    try:
        if args.menu:
            from .menu import run_menus
            return run_menus()
        if args.addresses:
            return read_addresses(args)
        return open_window(args.port, show=not args.no_open)
    except (KeyboardInterrupt, EOFError):
        print("\nStopped.", file=sys.stderr)
        return 130
    except ValueError as e:  # an address that is not one
        logger.debug("Details", exc_info=True)
        print(e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
