"""
The window of list-scraper: a page served by this computer, to this computer only.

Nothing but the standard library, and nothing loaded from the internet. The
results are sent to the page as they are read, one JSON object per line.
"""

import json
import logging
import secrets
import select
import socket
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .agent import Agent
from .features import add_features
from .files import WRITERS
from .filters import filter_off_topic
from .history import compare
from .navigate import domain_of
from .rates import exchange_rates
from .scraper import MAX_PAGES, ListScraper, full_address, site_of

logger = logging.getLogger(__name__)

PORT = 8421
FOLDER = Path(__file__).parent / "page"
KINDS = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".json": "application/json",
         ".svg": "image/svg+xml"}
MOST_RESULTS = 5000
MOST_PLACES = 500    # lists that can be gone on with
MOST_ROUNDS = 50     # searches whose sites are remembered
MOST_BYTES = 40_000_000  # of an order: it may hold a whole page
PIECE = 65_536       # bytes read at a time from an order that is refused

# The page runs only its own scripts, whatever the texts of the sites contain
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' http: https: data:; "
          "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def _number(value, default: int, most: int) -> int:
    try:
        return max(1, min(int(value), most))
    except (TypeError, ValueError):
        return default


def read_list(scraper: ListScraper, order: dict, rests: dict, send) -> None:
    """Reads a list and sends each page as soon as it is read (rests: address -> what is needed to go on from there)"""
    url, given = str(order.get("url") or ""), order.get("page")
    count = _number(order.get("count"), 50, MOST_RESULTS)
    search = str(order.get("search") or "").strip()[:200]
    # The next page of a list, or another list of the same page: they are already about the search
    is_next, is_here = bool(order.get("following")), bool(order.get("here"))
    known = rests.get(url) if is_next or is_here else None
    typed = None if is_next or is_here else search or None
    rest = known if is_next and order.get("answer") != "open" else None
    items, ended = [], None

    def keep(address: str, value) -> None:
        if address and value:
            rests[address] = value
            if len(rests) > MOST_PLACES:
                del rests[next(iter(rests))]

    try:
        for page in scraper.given(str(given), url) if given else scraper.pages(url, typed, rest):
            items += page.items
            keep(page.following, page.rest)
            keep(page.url, page.rest)
            words = known and known.words or scraper.words or search
            is_searched = bool(given) or (known.searched if known else scraper.searched)
            kept = filter_off_topic(items, words, is_searched) if words else items
            useful = set(map(id, kept))
            add_features(page.items)
            compare(page.items, site_of(page.url))
            send("page", number=page.number, url=page.url, seconds=round(page.seconds, 1), following=page.following,
                 sure=page.is_sure, others=page.others, items=page.items, elsewhere=scraper.elsewhere,
                 words=words if words != search else None,
                 aside=[n for n, item in enumerate(items) if id(item) not in useful])
            if not given:
                ended = "enough" if len(kept) >= count else "pages" if page.number >= MAX_PAGES else None
            if ended:
                break
        # The person may then open the site, and answer it
        confirm = {"confirm": True} if not ended and getattr(scraper, "is_for_people", False) else {}
        send("end", why=ended or scraper.ended or "stopped", detail=scraper.detail, **confirm)
    except ValueError:
        send("end", why="not an address", detail=url)


class PageGone(Exception):
    """Nobody reads the answer any more"""


class Window(BaseHTTPRequestHandler):
    """Answers to the page"""

    server_version = "list-scraper"
    sys_version = ""

    def log_message(self, *_):
        pass

    def _is_ours(self) -> bool:
        """Refuses the requests made through another name, or by another site open in the browser"""
        port = self.server.server_address[1]
        ours = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in ours and (origin is None or urlsplit(origin).netloc in ours)

    def _start(self, status: int, kind: str, length: int = None):
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Security-Policy", POLICY)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        if length is not None:
            self.send_header("Content-Length", str(length))
        self.end_headers()

    def _refuse(self, status: int, text: str):
        body = text.encode()
        self._start(status, "text/plain", len(body))
        self.wfile.write(body)

    def do_GET(self):
        name = urlsplit(self.path).path.lstrip("/") or "index.html"
        path = FOLDER / name
        if not self._is_ours() or path.parent != FOLDER or path.suffix not in KINDS or not path.is_file():
            return self._refuse(404, "Not found")
        body = path.read_bytes().replace(b"{{token}}", self.server.token.encode())
        self._start(200, KINDS[path.suffix], len(body))
        self.wfile.write(body)

    def do_POST(self):
        token = self.headers.get("X-Token", "").encode()
        answer = {"/read": self._read, "/save": self._save, "/rates": self._rates}.get(self.path)
        try:
            size = min(int(self.headers.get("Content-Length", 0)), MOST_BYTES)
        except ValueError:
            size = 0
        if not answer or not self._is_ours() or not secrets.compare_digest(token, self.server.token.encode()):
            # Read to the end, and not kept: Windows may cut the connection otherwise, and lose the answer
            for done in range(0, size, PIECE):
                self.rfile.read(min(size - done, PIECE))
            return self._refuse(403, "Forbidden")
        try:
            order = json.loads(self.rfile.read(size))
        except ValueError:
            order = None
        if not isinstance(order, dict):
            return self._refuse(400, "Bad request")
        answer(order)

    def _send(self, kind: str, body: bytes):
        self._start(200, kind, len(body))
        self.wfile.write(body)

    def _rates(self, _):
        rates = exchange_rates()
        if not rates:
            return self._refuse(503, "Unknown")
        self._send("application/json", json.dumps(rates).encode())

    def _save(self, order: dict):
        """Makes the file of a table: {kind, columns: [[name, title]], rows: [[value]], french}"""
        try:
            kind, rows = order["kind"], [list(row) for row in order["rows"]]
            names, titles = zip(*order["columns"])
            options = {"csv": {"french": bool(order.get("french"))}, "xlsx": {"names": list(names)}}.get(kind, {})
            body = WRITERS[kind](list(names if kind == "json" else titles), rows, **options)
        except (KeyError, TypeError, ValueError, IndexError):
            return self._refuse(400, "Bad request")
        self._send("application/octet-stream", body)

    def _read(self, order: dict):
        try:
            options = {
                "card": str(order.get("card") or "").strip() or None,
                "rank": _number(order.get("list"), 1, 9) - 1,
                "languages": self.headers.get("Accept-Language"),
            }
        except (ValueError, TypeError):
            return self._refuse(400, "Bad request")

        def send(what, **details):
            try:
                self.wfile.write(json.dumps({"what": what, **details}, ensure_ascii=False).encode() + b"\n")
                self.wfile.flush()
            except OSError:
                raise PageGone from None

        def report(what, details):
            if what in SAID:
                send(what, **details)

        if order.get("here"):
            scraper = ListScraper(report=report, **options)
        else:
            answer = order.get("answer")
            scraper = Agent(stays=bool(order.get("following")), asks=True, taken=self._taken(order), report=report,
                            answer=answer if answer in ("open", "elsewhere") else None, **options)
        done = threading.Event()
        threading.Thread(target=self._watch, args=(scraper, done), daemon=True).start()
        try:
            self._start(200, "application/x-ndjson")
            try:
                read_list(scraper, order, self.server.rests, send)
            except PageGone:
                raise
            except Exception:  # said on the page, and explained in the terminal
                logger.exception(f"Reading {order.get('url')}")
                send("end", why="broken", detail="")
        except (PageGone, OSError):
            pass
        finally:
            done.set()

    def _taken(self, order: dict) -> dict:
        """The sites of a search: two of its rows never read the same one"""
        rounds, beside = self.server.rounds, order.get("beside")
        taken = rounds.setdefault(str(order.get("round"))[:40], {})
        if len(rounds) > MOST_ROUNDS:
            del rounds[next(iter(rounds))]
        for typed in beside if isinstance(beside, list) else ():
            try:
                address = full_address(str(typed))
                taken.setdefault(domain_of(address), address)
            except ValueError:  # said by its own row
                pass
        return taken

    def _watch(self, scraper: ListScraper, done: threading.Event):
        """Stops the reading once the page was closed, or its reader asked to stop"""
        while not done.wait(0.5):
            if self._is_gone():
                return scraper.stop()

    def _is_gone(self) -> bool:
        try:
            ready, _, _ = select.select([self.connection], [], [], 0)
            return bool(ready) and not self.connection.recv(1, socket.MSG_PEEK)
        except (OSError, ValueError):
            return True


# What the scraper reports and the page repeats to its reader
SAID = ("wait", "search", "open", "leave")


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # on Windows, it would share the port of another program


def open_window(port: int = PORT, show: bool = True) -> int:
    """Shows the interface, and serves it until Ctrl+C. Returns 0, as a command does."""
    server = None
    for candidate in (*range(port, port + 10), 0):
        try:
            server = _Server(("127.0.0.1", candidate), Window)
            break
        except OSError:
            continue
    server.token = secrets.token_urlsafe(24)
    server.rests, server.rounds = {}, {}
    address = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"list-scraper is open at {address}\nKeep this terminal open, and press Ctrl+C to stop.", flush=True)
    if show:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
