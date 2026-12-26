"""Tests for pages that a person saved, or copied from the browser: no site is asked for anything."""

import pytest

from list_scraper import ListScraper
from list_scraper.cli import main
from list_scraper.saved import unpack

from .conftest import SHOP, shop_page

PAGE = shop_page(range(1, 6))
WITH_ADDRESS = PAGE.replace("<html>", '<html><head><link rel="canonical" href="https://shop.test/list"></head>')
SINGLE_FILE = f"""From: <Saved by Blink>
Snapshot-Content-Location: https://shop.test/list
Subject: Laptops
MIME-Version: 1.0
Content-Type: multipart/related; type="text/html"; boundary="----Page"

------Page
Content-Type: text/html; charset="utf-8"
Content-Transfer-Encoding: 8bit
Content-Location: https://shop.test/list

{PAGE}

------Page
Content-Type: image/png

xxxx
------Page--
"""


@pytest.mark.parametrize("text", [WITH_ADDRESS, SINGLE_FILE, "<!-- saved from url=(0022)https://shop.test/list -->\n" + PAGE])
def test_saved_page_knows_its_address(web, text):
    page = next(ListScraper().given(text))
    assert page.url == SHOP and page.items[0]["url"] == "https://shop.test/p/1"
    assert len(page.items) == 5 and web.asked == []


def test_page_copied_from_the_browser(web):
    """What is copied is not a whole page: only what is seen, with whole addresses."""
    page = next(ListScraper().given(PAGE.replace('href="/', 'href="https://shop.test/').replace("<html><body>", ""), ""))
    assert len(page.items) == 5 and page.url.startswith("https://shop.test")


def test_says_when_there_is_no_list(web):
    scraper = ListScraper()
    assert not [item for page in scraper.given("<p>Hello</p>") for item in page.items]
    assert scraper.ended in ("no list", "nothing")


def test_text_that_only_looks_like_a_message():
    text = "<html>MIME-Version: 1.0</html>"
    assert unpack(text) == (text, "")


def test_command_reads_saved_pages(web, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    for n, text in enumerate((WITH_ADDRESS, shop_page(range(6, 9)))):
        (tmp_path / f"page{n}.html").write_text(text, encoding="utf-8")
    assert main(["page0.html", "page1.html", "--min-price", "1003"]) == 0
    lines = (tmp_path / "results.csv").read_text(encoding="utf-8-sig").splitlines()
    assert lines[0].startswith("site,title") and len(lines) == 7
    assert lines[1].startswith("shop.test,") and web.asked == []


def test_command_says_that_the_site_can_be_opened(web, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    web[SHOP] = 403
    assert main([SHOP]) == 1
    assert "--open" in capsys.readouterr().err
