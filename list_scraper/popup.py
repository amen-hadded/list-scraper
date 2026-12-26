"""
Shows a site in a real window, to the person who uses the program, and looks at it.

Many sites want to be sure that a person is there before they show their lists. In
this window, this person answers them: the program never does it in their place, and
hides nothing from the site. It only opens the page that was asked for, and reads what
is on the screen.

The window is the Chrome or the Edge of this computer, with a profile of its own that
is kept in the folder of the program: see files.own_folder.
"""

import json
import logging
import os
import shutil
import subprocess
import threading
import time
import urllib.request

import websocket

from .files import own_folder

logger = logging.getLogger(__name__)

STARTING = 25  # longest time for the browser to show its window, in seconds
# Not to download, for a window that is open for a minute, what a browser keeps for its whole life
_LIGHT = ("--no-first-run", "--no-default-browser-check", "--disable-sync", "--disable-component-update",
          "--disable-background-networking",
          # The last one: a page behind another window goes on loading
          "--disable-features=OptimizationHints,OptimizationGuideModelDownloading,CalculateNativeWinOcclusion")

_one = threading.Lock()  # a browser takes a lot of memory: never two of these windows at the same time
_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # to this computer: never through a proxy


class Closed(Exception):
    """The window was closed, or it could not be opened"""


def find_browser() -> str:
    """Path of the Chrome, Chromium or Edge of this computer, or None"""
    for name in ("google-chrome", "chrome", "chromium", "chromium-browser", "microsoft-edge", "msedge"):
        if shutil.which(name):
            return shutil.which(name)
    places = [os.path.join(os.environ.get(root, ""), *tail)
              for tail in (("Google", "Chrome", "Application", "chrome.exe"), ("Microsoft", "Edge", "Application", "msedge.exe"))
              for root in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    places += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
               "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
    return next((place for place in places if os.path.isfile(place)), None)


class Popup:
    """A window on a site. To be used with "with", so that it is always closed at the end."""

    arguments = ("--window-size=1100,800",)  # added to the command of the browser

    def __init__(self, url: str, stop: threading.Event = None):
        """stop: set by another thread when nobody wants this window any more"""
        self._url, self._stop = url, stop or threading.Event()
        self._folder = own_folder() / "browser"
        self._process = self._port = None

    def __enter__(self):
        while not _one.acquire(timeout=0.3):
            if self._stop.is_set():
                raise Closed("Stopped.")
        try:
            self._open()
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        try:
            self._close()
        finally:
            _one.release()

    def _open(self):
        path = find_browser()
        if not path:
            raise Closed("Neither Chrome nor Edge was found.")
        self._folder.mkdir(parents=True, exist_ok=True)
        noted = self._folder / "DevToolsActivePort"  # the browser writes there where to talk to it
        if self._is_there(noted) and self._ask(f"/json/new?{self._url}", "PUT"):
            return  # a window of an earlier time, that nobody closed
        try:
            noted.unlink()
        except OSError:
            pass
        self._process = subprocess.Popen(
            [path, f"--user-data-dir={self._folder}", "--remote-debugging-port=0", *_LIGHT, *self.arguments, self._url],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        limit = time.monotonic() + STARTING
        while not (self._is_there(noted) and self._pages()):
            if time.monotonic() > limit or self._stop.wait(0.1):
                raise Closed("The browser did not start.")

    def _is_there(self, noted) -> bool:
        try:
            self._port = int(noted.read_text().split()[0])
        except (OSError, ValueError, IndexError):
            self._port = None
        return self._ask("/json/version") is not None

    def _ask(self, path: str, method: str = "GET"):
        """Asks something to the browser itself. None if it is closed."""
        if self._port:
            try:
                request = urllib.request.Request(f"http://127.0.0.1:{self._port}{path}", method=method)
                with _direct.open(request, timeout=5) as answer:
                    return json.load(answer)
            except (OSError, ValueError):
                pass
        return None

    def _pages(self) -> list:
        """The pages of the window, the one in front first"""
        return [page for page in self._ask("/json/list") or () if page.get("type") == "page"]

    @staticmethod
    def _tell(address: str, *orders) -> list:
        """Sends orders to a page, or to the browser, and returns their answers"""
        answers = []
        try:
            line = websocket.create_connection(address, timeout=10, suppress_origin=True)
            try:
                for number, (method, details) in enumerate(orders, 1):
                    details = details(answers) if callable(details) else details
                    line.send(json.dumps({"id": number, "method": method, "params": details}))
                    message = {}
                    while message.get("id") != number:
                        message = json.loads(line.recv())
                    answers.append(message.get("result", {}))
            finally:
                line.close()
        except (OSError, ValueError, KeyError, websocket.WebSocketException) as e:
            logger.debug(f"{type(e).__name__}: {e}")  # it was closed, or another page has replaced it
        return answers

    # ------------------------------------------------------------ public part

    def look(self) -> tuple:
        """The (address, HTML) of the page in front, or None if it cannot be seen for now. Raises Closed after the window is closed."""
        pages = self._pages()
        if not pages:
            raise Closed("The window was closed.")
        answers = self._tell(pages[0]["webSocketDebuggerUrl"], ("DOM.getDocument", {"depth": 0}),
                             ("DOM.getOuterHTML", lambda said: {"nodeId": said[0]["root"]["nodeId"]}))
        if len(answers) < 2 or "outerHTML" not in answers[1]:
            return None
        return answers[0]["root"].get("documentURL", ""), answers[1]["outerHTML"]

    def go(self, url: str) -> None:
        """Shows another page in this window"""
        pages = self._pages()
        if pages:
            self._tell(pages[0]["webSocketDebuggerUrl"], ("Page.navigate", {"url": url}))

    def _close(self) -> None:
        browser = self._ask("/json/version")
        if browser:
            self._tell(browser["webSocketDebuggerUrl"], ("Browser.close", {}))
        if self._process:
            try:
                self._process.wait(8)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait(5)
        self._process = self._port = None
