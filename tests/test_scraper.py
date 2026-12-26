"""Tests for list_scraper.scraper module, on a web made of prepared pages."""

import json

import pytest
import requests

from list_scraper.scraper import ListScraper, full_address, scrape_all

from .conftest import MENU, SHOP, shop_page, shop_data

NEXT = '<a rel="next" href="?page=2">Next</a>'
EMPTY_APP = f"<html><body><nav>{MENU}</nav><div id='app'></div><script src='/app.js'></script></body></html>"


def numbers(items):
    return [int(item["url"].rsplit("/", 1)[1]) for item in items]


class TestPages:
    """From one page to the next."""

    def test_follows_pages_without_repeats(self, web):
        web[SHOP] = shop_page(range(1, 11), NEXT)
        web[SHOP + "?page=2"] = shop_page(range(10, 15), '<a rel="next" href="/list">Next</a>')
        scraper = ListScraper()
        assert numbers(scraper.scrape(SHOP, max_pages=9)) == list(range(1, 15))
        assert scraper.ended == "all"
        assert len(scraper.scrape(SHOP)) == 10
        assert scraper.ended == "pages"
        assert len(scraper.scrape(SHOP, max_results=12)) == 12
        assert scraper.ended == "enough"

    def test_asks_only_for_the_pages_it_needs(self, web):
        web[SHOP] = shop_page(range(1, 11), NEXT)
        ListScraper().scrape(SHOP, max_results=10)
        assert web.asked == ["https://shop.test/robots.txt", SHOP]

    def test_stops_when_the_pages_repeat_themselves(self, web):
        for page in range(1, 9):
            web[f"{SHOP}?page={page}"] = shop_page(range(1, 6), f'<a rel="next" href="?page={page + 1}">Next</a>')
        scraper = ListScraper()
        assert len(scraper.scrape(SHOP + "?page=1", max_pages=8)) == 5
        assert scraper.ended == "same"
        assert len(web.asked) == 4  # robots.txt, the page, and two more to be sure

    def test_goes_on_from_a_page_read_before(self, web):
        web[SHOP] = shop_page(range(1, 11), NEXT)
        web[SHOP + "?page=2"] = shop_page([11])
        page = next(ListScraper().pages(SHOP))
        assert page.following == SHOP + "?page=2"
        assert numbers(next(ListScraper().pages(page.following, rest=page.rest)).items) == [11]

    def test_filters_count_before_the_number_of_results(self, web):
        web[SHOP] = shop_page(range(1, 11), NEXT)
        web[SHOP + "?page=2"] = shop_page(range(11, 21))
        items = ListScraper().scrape(SHOP, max_results=3, filters={"min_price": 1009})
        assert numbers(items) == [9, 10, 11]


class TestManners:
    """What a site asks for is respected."""

    def test_follows_robots_txt(self, web):
        web["https://shop.test/robots.txt"] = "User-agent: *\nDisallow: /list"
        web[SHOP] = shop_page(range(5))
        scraper = ListScraper()
        assert scraper.scrape(SHOP) == []
        assert scraper.ended == "robots"
        assert web.asked == ["https://shop.test/robots.txt"]

    def test_waits_as_long_as_asked(self, web):
        web["https://shop.test/robots.txt"] = "User-agent: *\nCrawl-delay: 7"
        web[SHOP] = shop_page(range(1, 11), NEXT)
        web[SHOP + "?page=2"] = shop_page(range(11, 15))
        ListScraper().scrape(SHOP, max_pages=2)
        assert len(web.waits) == 1 and 6 < web.waits[0] <= 7

    def test_does_not_wait_forever(self, web):
        web["https://shop.test/robots.txt"] = "User-agent: *\nCrawl-delay: 3600"
        scraper = ListScraper()
        assert scraper.scrape(SHOP) == [] and scraper.ended == "too slow"

    def test_two_readings_of_a_site_share_its_pace(self, web):
        web[SHOP] = web["https://shop.test/other"] = shop_page(range(1, 6))
        ListScraper(delay=1).scrape(SHOP)
        ListScraper(delay=1).scrape("https://shop.test/other")
        assert web.asked.count("https://shop.test/robots.txt") == 1
        assert len(web.waits) == 1 and 0.5 < web.waits[0] <= 1.2

    @pytest.mark.parametrize("status, ended", [
        (403, "refused"), (401, "refused"), (404, "missing"), (429, "slow down"), (503, "trouble")])
    def test_a_refusal_is_not_worked_around(self, web, status, ended):
        web[SHOP] = status
        scraper = ListScraper()
        assert scraper.scrape(SHOP) == []
        assert scraper.ended == ended
        assert scraper.ending

    def test_tries_again_after_a_short_problem(self, web):
        web[SHOP] = [503, shop_page(range(1, 6))]
        assert len(ListScraper().scrape(SHOP)) == 5


class TestAnswers:
    """All that a site may answer."""

    @pytest.mark.parametrize("answer, ended", [
        ((SHOP, "application/pdf", b"%PDF"), "not a page"),
        ((SHOP, "text/html", b"x" * 20_000_001), "heavy"),
        (requests.ConnectionError(), "silent"),
        ("<p>Hello</p>", "no list"),
    ])
    def test_says_why_nothing_was_read(self, web, answer, ended):
        web[SHOP] = answer
        scraper = ListScraper()
        assert scraper.scrape(SHOP) == []
        assert scraper.ended == ended

    @pytest.mark.parametrize("kind, encoding", [
        ("text/html; charset=windows-1252", "cp1252"), ("text/html", "utf-8"), ("text/html", "cp1252")])
    def test_encodings(self, web, kind, encoding):
        page = shop_page(range(1, 6)).replace("Laptop", "Théière")
        web[SHOP] = (SHOP, kind, page.encode(encoding))
        assert ListScraper().scrape(SHOP)[0]["title"].startswith("Théière")

    def test_address_without_its_beginning(self, web):
        """https first, then http for the old sites, as browsers do."""
        web["https://shop.test/list"] = web["https://shop.test/robots.txt"] = requests.ConnectionError()
        web["http://shop.test/list"] = shop_page(range(1, 6))
        assert len(ListScraper().scrape("shop.test/list")) == 5
        assert ListScraper().scrape("https://shop.test/list") == []  # asked for in full: never changed

    @pytest.mark.parametrize("address", ["ftp://shop.test/", "file:///C:/secret.txt", "javascript:alert(1)", "iphone 17", " "])
    def test_not_an_address(self, address):
        with pytest.raises(ValueError):
            full_address(address)

    def test_address_that_needs_www(self, web):
        for address in ("https://shop.test", "http://shop.test"):
            web[address + "/robots.txt"] = web[address + "/list"] = requests.ConnectionError()
        web["https://www.shop.test/list"] = shop_page(range(1, 6))
        assert len(ListScraper().scrape("shop.test/list")) == 5

    def test_wrong_selector(self, web):
        web[SHOP] = shop_page(range(5))
        scraper = ListScraper(card="div[")
        assert scraper.scrape(SHOP) == []
        assert scraper.ended == "card" and "div[" in scraper.ending


class TestScripts:
    """Lists drawn by the scripts of a page, which are never run."""

    @staticmethod
    def app(script):
        return EMPTY_APP.replace("<script ", f"<script>{script}</script><script ", 1)

    def test_list_in_the_page_itself(self, web):
        web[SHOP] = self.app(f"window.state = {json.dumps({'products': shop_data(range(1, 6))})}")
        items = ListScraper().scrape(SHOP)
        assert numbers(items) == [1, 2, 3, 4, 5]
        assert items[0]["title"] == "Laptop number 1, 144 Hz" and items[0]["amount"] == 1001.99
        assert web.asked == ["https://shop.test/robots.txt", SHOP]

    def test_list_asked_by_the_scripts(self, web):
        web[SHOP] = self.app("fetch(`/api/products?page=${page}`).then(draw)")
        for page, more in ((1, True), (2, True), (3, False)):
            first = 10 * page - 9
            web[f"https://shop.test/api/products?page={page}"] = {
                "headers": {"Content-Type": "application/json"},
                "body": json.dumps({"page": page, "has_next": more, "products": shop_data(range(first, first + 10))})}
        scraper = ListScraper()
        assert numbers(scraper.scrape(SHOP, max_pages=9)) == list(range(1, 31))
        assert scraper.ended == "all"
        assert len(web.asked) == 5  # robots.txt, the page, and its three answers: nothing else is tried
        assert web.sent["Accept"].startswith("application/json")

    def test_pieces_of_page_have_the_links_and_the_currency_of_their_page(self, web):
        def piece(numbers):
            return "".join(f'<div class="item"><h2><a href="p/{n}">Laptop number {n}</a></h2><b>$1{n:03d}.00</b></div>' for n in numbers)

        web[SHOP] = (f'<html lang="en-AU"><base href="/au/"><body>{piece(range(1, 11))}<button data-url="/more?offset=10" class="load-more">'
                     'Load more</button><script>$.get("/x")</script></body></html>')
        web["https://shop.test/more?offset=10"] = piece(range(11, 21))
        web["https://shop.test/more?offset=20"] = json.dumps({"html": piece(range(21, 24)), "more": 0})
        scraper = ListScraper()
        items = scraper.scrape(SHOP, max_pages=9)
        assert numbers(items) == list(range(1, 24)) and scraper.ended == "all"
        assert {item["url"].rsplit("/", 1)[0] for item in items} == {"https://shop.test/au/p"}
        assert {item["currency"] for item in items} == {"AUD"}

    def test_robots_txt_is_followed_there_too(self, web):
        web["https://shop.test/robots.txt"] = "User-agent: *\nDisallow: /api/"
        web[SHOP] = self.app('fetch("/api/products")')
        web["https://shop.test/api/products"] = json.dumps(shop_data(range(1, 6)))
        scraper = ListScraper()
        assert scraper.scrape(SHOP) == [] and scraper.ended == "drawn"
        assert web.asked == ["https://shop.test/robots.txt", SHOP]

    def test_what_is_not_the_list_is_not_kept(self, web):
        web[SHOP] = self.app('fetch("/api/products"); fetch("/api/items"); fetch("/api/list")')
        web["https://shop.test/api/products"] = 500
        web["https://shop.test/api/items"] = json.dumps({"error": "sign in"})
        web["https://shop.test/api/list"] = json.dumps(shop_data(range(1, 6)))
        assert len(ListScraper().scrape(SHOP)) == 5

    def test_address_that_gives_data(self, web):
        web[SHOP] = {"headers": {"Content-Type": "application/json"}, "body": json.dumps({"items": shop_data(range(1, 6))})}
        assert numbers(ListScraper().scrape(SHOP)) == [1, 2, 3, 4, 5]


class TestNextPageWithoutLink:
    """Many lists go on, and no link says where."""

    def test_tries_the_usual_address_and_checks_what_it_gives(self, web):
        web[SHOP] = shop_page(range(1, 11), "<p>10 of 24 products</p>")
        web[SHOP + "?page=2"] = shop_page(range(1, 11), "<p>10 of 24 products</p>")  # does not know this word
        web[SHOP + "?p=2"] = shop_page(range(11, 21), "<p>20 of 24 products</p>")
        web[SHOP + "?p=3"] = shop_page(range(21, 25), "<p>24 of 24 products</p>")
        scraper = ListScraper()
        assert numbers(scraper.scrape(SHOP, max_pages=9)) == list(range(1, 25))
        assert scraper.ended == "all"

    def test_says_when_the_list_goes_on_somewhere_else(self, web):
        web[SHOP] = shop_page(range(1, 11), "<p>10 of 24 products</p>")
        scraper = ListScraper()
        assert len(scraper.scrape(SHOP, max_pages=9)) == 10
        assert scraper.ended == "lost"

    def test_asks_only_once_when_nothing_says_that_there_is_more(self, web):
        web[SHOP] = web[SHOP + "?page=2"] = shop_page(range(1, 13))
        scraper = ListScraper()
        assert len(scraper.scrape(SHOP, max_pages=9)) == 12
        assert scraper.ended == "all" and web.asked[2:] == [SHOP + "?page=2"]

    @pytest.mark.parametrize("page", [shop_page(range(1, 5)), shop_page(range(1, 13), "<p>12 products</p>")])
    def test_asks_nothing_when_the_list_is_whole(self, web, page):
        web[SHOP] = page
        scraper = ListScraper()
        scraper.scrape(SHOP, max_pages=9)
        assert scraper.ended == "all" and len(web.asked) == 2

    def test_another_list_is_not_the_next_page(self, web):
        web[SHOP] = shop_page(range(1, 13))
        web[SHOP + "?page=2"] = shop_page(range(50, 62)).replace('class="list"', 'class="you-may-like"')
        assert len(ListScraper().scrape(SHOP, max_pages=2)) == 12

    def test_goes_on_later_in_the_same_way(self, web):
        web[SHOP] = web[SHOP + "?page=2"] = shop_page(range(1, 11), "<p>10 of 24 products</p>")
        web[SHOP + "?p=2"] = shop_page(range(11, 21))
        page = next(ListScraper().pages(SHOP))
        assert page.is_sure
        later = next(ListScraper().pages(page.following, rest=page.rest))
        assert numbers(later.items) == list(range(11, 21)) and later.url == SHOP + "?p=2"


class TestSearch:
    """Words to search for on the site first."""

    FORM = '<form action="/find"><input type="search" name="q"></form>'

    def test_form_that_is_posted(self, web):
        form = '<form method="post" action="/find"><input type="hidden" name="key" value="7"><input type="search" name="words"></form>'
        web[SHOP] = shop_page(range(1, 11), form)
        web["https://shop.test/find"] = shop_page([30, 31, 32])
        assert numbers(ListScraper().scrape(SHOP, search="laptop")) == [30, 31, 32]
        assert web.forms == [[("key", "7"), ("words", "laptop")]]

    def test_usual_addresses_are_tried_and_checked(self, web):
        web[SHOP] = shop_page(range(1, 11), '<input type="search"><link href="/wp-content/a.css">')
        web["https://shop.test/?s=laptop"] = shop_page(range(1, 11))   # not a search: the same page
        web["https://shop.test/search?q=laptop"] = shop_page([30, 31, 32])
        scraper = ListScraper()
        assert numbers(scraper.scrape(SHOP, search="laptop")) == [30, 31, 32]
        assert scraper.searched

    def test_without_search_only_what_matches_is_kept(self, web):
        web[SHOP] = shop_page(range(1, 11)).replace("Laptop number 4", "Red bicycle 4")
        scraper = ListScraper()
        assert numbers(scraper.scrape(SHOP, search="bicycle")) == [4]
        assert not scraper.searched
        assert web.asked.count(SHOP) == 1  # the page is not asked for twice

    def test_uses_the_search_of_the_site(self, web):
        web[SHOP] = shop_page(range(1, 11), self.FORM)
        web["https://shop.test/find?q=laptop+number+3"] = shop_page([3, 13, 30])
        # Shops add what was not asked for: only what matches is kept, unless told otherwise
        assert numbers(ListScraper().scrape(SHOP, search="laptop number 3")) == [3, 13, 30]
        assert web.asked[-1] == "https://shop.test/find?q=laptop+number+3"

    def test_forbidden_search_is_not_used(self, web):
        web["https://shop.test/robots.txt"] = "User-agent: *\nDisallow: /find"
        web[SHOP] = shop_page(range(1, 11), self.FORM)
        said = []
        items = ListScraper(report=lambda what, details: said.append((what, details))).scrape(SHOP, search="laptop")
        assert len(items) == 10
        assert ("no search", {"forbidden": True}) in said


def test_scrape_all_keeps_the_order_and_names_the_sites(web):
    other = "https://other.test/list"
    web[SHOP], web[SHOP + "?page=2"], web[other] = (shop_page(range(1, 4)), shop_page(range(4, 7)), shop_page(range(7, 10)))
    items = scrape_all([SHOP, other, SHOP + "?page=2"])
    assert numbers(items) == [1, 2, 3, 7, 8, 9, 4, 5, 6]
    assert [item["site"] for item in items] == ["shop.test"] * 3 + ["other.test"] * 3 + ["shop.test"] * 3
