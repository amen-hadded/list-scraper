"""Tests for list_scraper.amazon module, without a browser."""

import pytest

pytest.importorskip("selenium")

from list_scraper.amazon import AMAZON_SITES, AmazonScraperSelenium, get_amazon_domain


class TestAmazonDomains:
    """Tests for country domain mapping."""

    def test_get_amazon_domain_us(self):
        """Test US domain."""
        result = get_amazon_domain("US")
        assert result is not None
        code, info = result
        assert code == "US"
        assert "amazon.com" in info["domain"]

    def test_get_amazon_domain_fr(self):
        """Test France domain."""
        result = get_amazon_domain("FR")
        assert result is not None
        code, info = result
        assert code == "FR"
        assert "amazon.fr" in info["domain"]

    def test_get_amazon_domain_de(self):
        """Test Germany domain."""
        result = get_amazon_domain("DE")
        assert result is not None
        code, info = result
        assert code == "DE"
        assert "amazon.de" in info["domain"]

    def test_get_amazon_domain_uk(self):
        """Test UK domain."""
        result = get_amazon_domain("GB")
        assert result is not None
        code, info = result
        assert code == "GB"
        assert "amazon.co.uk" in info["domain"]

    def test_get_amazon_domain_invalid(self):
        """Test invalid country code uses default (FR)."""
        result = get_amazon_domain("XX")
        # Invalid country codes default to FR
        assert result is not None
        code, info = result
        assert code == "FR"
        assert "amazon.fr" in info["domain"]


def card(asin, extra=""):
    return (f'<div data-component-type="s-search-result" data-asin="{asin}">'
            f'<h2><span>Console 144 Hz {asin}</span></h2>{extra}</div>')


NEXT = '<a class="s-pagination-next" href="/s?k=x&amp;page=2">Next</a>'
PREVIOUS = '<a class="s-pagination-button" href="/s?k=x&amp;page=1">1</a>'
CAPTCHA = '<form action="/errors/validateCaptcha"></form>'


class FakeDriver:
    """Serves prepared pages instead of a real browser."""

    def __init__(self, *pages):
        self.pages = list(pages)
        self.urls = []

    def get(self, url):
        self.urls.append(url)
        self.page_source = f"<html><body>{self.pages.pop(0)}</body></html>"

    def find_element(self, by, value):
        return object()


@pytest.fixture
def scraper(monkeypatch):
    monkeypatch.setattr("list_scraper.amazon.time.sleep", lambda seconds: None)
    s = AmazonScraperSelenium.__new__(AmazonScraperSelenium)
    s.country_code, s.site_info = "FR", AMAZON_SITES["FR"]
    return s


class TestScrape:
    """Tests for the scraping loop, without a browser."""

    def test_stops_on_last_page(self, scraper):
        """The last page must not send us back to page 1."""
        scraper.driver = FakeDriver(card("A") + NEXT, card("B") + PREVIOUS)
        products = scraper.scrape_amazon("x", max_results=100, collect_all_pages=True)
        assert [p["asin"] for p in products] == ["A", "B"]

    def test_target_page_ignores_max_results(self, scraper):
        """target_page collects whole pages, whatever max_results says."""
        page = "".join(card(f"P{i}") for i in range(30))
        scraper.driver = FakeDriver(page + NEXT, page)
        assert len(scraper.scrape_amazon("x", target_page=2)) == 60

    def test_start_page_and_query_encoding(self, scraper):
        scraper.driver = FakeDriver(card("A"))
        scraper.scrape_amazon("c++ & co", target_page=3, start_page=3)
        assert scraper.driver.urls == ["https://www.amazon.fr/s?k=c%2B%2B+%26+co&page=3"]

    def test_stops_on_captcha(self, scraper):
        """What was already collected is kept."""
        scraper.driver = FakeDriver(card("A") + NEXT, CAPTCHA)
        products = scraper.scrape_amazon("x", target_page=5)
        assert [p["asin"] for p in products] == ["A"]

    def test_no_price_is_not_invented(self, scraper):
        """A number in the title is not a price."""
        scraper.driver = FakeDriver(card("A"))
        product = scraper.scrape_amazon("x")[0]
        assert product["price"] == "N/A"
        assert product["url"] == "https://www.amazon.fr/dp/A"
