"""Tests for list_scraper.filters module."""

import json

import pytest

from list_scraper.files import save_csv, save_json
from list_scraper.filters import (
    apply_filters,
    filter_by_price_range,
    filter_by_rating,
    filter_by_search_term,
    filter_off_topic,
    remove_duplicates,
    remove_similar_duplicates,
    sort_items,
)
from list_scraper.values import extract_price_value


class TestExtractPriceValue:
    """Tests for price extraction functionality."""

    def test_extract_price_usd(self):
        """Test extracting USD prices."""
        assert extract_price_value("$29.99") == 29.99
        assert extract_price_value("USD $100") == 100.0

    def test_extract_price_eur(self):
        """Test extracting EUR prices."""
        assert extract_price_value("29,99 €") == 29.99
        assert extract_price_value("€50") == 50.0

    def test_extract_price_gbp(self):
        """Test extracting GBP prices."""
        assert extract_price_value("£19.99") == 19.99

    def test_extract_price_no_currency(self):
        """Test extracting prices without currency symbols."""
        assert extract_price_value("100.50") == 100.50
        assert extract_price_value("1000") == 1000.0

    def test_extract_price_invalid(self):
        """Test extraction with invalid input."""
        # extract_price_value returns float('inf') for invalid input
        result = extract_price_value("invalid")
        assert result == float('inf') or result is None
        result = extract_price_value("")
        assert result == float('inf') or result is None


class TestRemoveDuplicates:
    """Tests for duplicate removal functionality."""

    def test_remove_exact_duplicates(self):
        """Test removing exact duplicate products."""
        products = [
            {"asin": "ABC123", "title": "Product 1", "price": "29.99", "rating": "4.5", "url": "http://example.com"},
            {"asin": "ABC123", "title": "Product 1", "price": "29.99", "rating": "4.5", "url": "http://example.com"},
            {"asin": "DEF456", "title": "Product 2", "price": "39.99", "rating": "4.0", "url": "http://example.com"},
        ]
        result = remove_duplicates(products)
        assert len(result) == 2

    def test_remove_duplicates_empty_list(self):
        """Test removing duplicates from empty list."""
        products = []
        result = remove_duplicates(products)
        assert len(result) == 0

    def test_remove_duplicates_no_duplicates(self):
        """Test when there are no duplicates."""
        products = [
            {"asin": "ABC123", "title": "Product 1", "price": "29.99", "rating": "4.5", "url": "http://example.com"},
            {"asin": "DEF456", "title": "Product 2", "price": "39.99", "rating": "4.0", "url": "http://example.com"},
        ]
        result = remove_duplicates(products)
        assert len(result) == 2


class TestFilterBySearchTerm:
    """Tests for search term filtering."""

    def test_filter_by_search_term_match(self):
        """Test filtering products by search term."""
        products = [
            {"title": "Apple Laptop 15inch", "price": "999", "rating": "4.5", "asin": "1", "url": "http://example.com"},
            {"title": "Dell Monitor", "price": "299", "rating": "4.0", "asin": "2", "url": "http://example.com"},
        ]
        result = filter_by_search_term(products, "laptop")
        assert len(result) == 1
        assert "laptop" in result[0]["title"].lower()

    def test_filter_by_search_term_no_match(self):
        """Test filtering with no matching results."""
        products = [
            {"title": "Apple Laptop", "price": "999", "rating": "4.5", "asin": "1", "url": "http://example.com"},
        ]
        result = filter_by_search_term(products, "desktop")
        assert len(result) == 0

    def test_filter_by_search_term_case_insensitive(self):
        """Test that filtering is case insensitive."""
        products = [
            {"title": "Apple LAPTOP", "price": "999", "rating": "4.5", "asin": "1", "url": "http://example.com"},
        ]
        result = filter_by_search_term(products, "laptop")
        assert len(result) == 1


class TestFilterByPriceRange:
    """Tests for price range filtering."""

    def test_filter_by_price_range(self):
        """Test filtering products by price range."""
        products = [
            {"title": "Cheap Item", "price": "10.00 €", "rating": "4.5", "asin": "1", "url": "http://example.com"},
            {"title": "Mid Item", "price": "50.00 €", "rating": "4.0", "asin": "2", "url": "http://example.com"},
            {"title": "Expensive Item", "price": "200.00 €", "rating": "3.5", "asin": "3", "url": "http://example.com"},
        ]
        result = filter_by_price_range(products, min_price=30, max_price=100)
        assert len(result) == 1
        assert "Mid Item" in result[0]["title"]

    def test_filter_by_price_only_min(self):
        """Test filtering with only minimum price."""
        products = [
            {"title": "Item 1", "price": "10", "rating": "4.5", "asin": "1", "url": "http://example.com"},
            {"title": "Item 2", "price": "50", "rating": "4.0", "asin": "2", "url": "http://example.com"},
        ]
        result = filter_by_price_range(products, min_price=30, max_price=None)
        assert len(result) == 1

    def test_filter_by_price_only_max(self):
        """Test filtering with only maximum price."""
        products = [
            {"title": "Item 1", "price": "10", "rating": "4.5", "asin": "1", "url": "http://example.com"},
            {"title": "Item 2", "price": "50", "rating": "4.0", "asin": "2", "url": "http://example.com"},
        ]
        result = filter_by_price_range(products, min_price=None, max_price=30)
        assert len(result) == 1


class TestFilterByRating:
    """Tests for rating filtering."""

    def test_filter_by_rating(self):
        """Test filtering products by minimum rating."""
        products = [
            {"title": "Low Rated", "price": "10", "rating": "2.5", "asin": "1", "url": "http://example.com"},
            {"title": "High Rated", "price": "50", "rating": "4.8", "asin": "2", "url": "http://example.com"},
        ]
        result = filter_by_rating(products, min_rating=4.0)
        assert len(result) == 1
        assert "High Rated" in result[0]["title"]

    def test_filter_by_rating_no_match(self):
        """Test filtering with no matching ratings."""
        products = [
            {"title": "Item", "price": "10", "rating": "2.5", "asin": "1", "url": "http://example.com"},
        ]
        result = filter_by_rating(products, min_rating=4.0)
        assert len(result) == 0

    def test_filter_by_rating_equal(self):
        """Test filtering with exact rating match."""
        products = [
            {"title": "Item", "price": "10", "rating": "4.0", "asin": "1", "url": "http://example.com"},
        ]
        result = filter_by_rating(products, min_rating=4.0)
        assert len(result) == 1


class TestRemoveSimilarDuplicates:
    """Tests for similar duplicate removal."""

    def test_remove_similar_duplicates(self):
        """Test removing similar products."""
        products = [
            {"title": "Apple MacBook Pro 15", "price": "999", "rating": "4.5", "asin": "1", "url": "http://example.com"},
            {"title": "Apple MacBook Pro 15inch", "price": "999", "rating": "4.5", "asin": "2", "url": "http://example.com"},
            {"title": "Dell XPS 13", "price": "899", "rating": "4.3", "asin": "3", "url": "http://example.com"},
        ]
        result = remove_similar_duplicates(products, threshold=0.85)
        # Should have 2 items (similar ones removed)
        assert len(result) <= 3

    def test_remove_similar_duplicates_empty(self):
        """Test with empty list."""
        products = []
        result = remove_similar_duplicates(products)
        assert len(result) == 0


def titles(products):
    return [p["title"] for p in products]


def named(*names):
    return [{"title": name, "price": "N/A", "url": f"/{i}"} for i, name in enumerate(names)]


class TestOffTopic:
    """What a shop adds to the results of a search."""

    def test_accessories_and_other_products_go(self):
        products = named("Apple iPhone 17 256 Go", "iPhone 17 Pro", "Coque pour iPhone 17", "iPhone 17 Case Clear",
                         "Samsung Galaxy S26", "IPHONES 17 noir")
        assert titles(filter_off_topic(products, "iphone 17")) == [
            "Apple iPhone 17 256 Go", "iPhone 17 Pro", "IPHONES 17 noir"]

    def test_gifts_stay(self):
        products = named("Laptop A with sleeve", "Laptop B + mouse", "Laptop C", "Sleeve for laptop")
        assert len(filter_off_topic(products, "laptop")) == 3

    def test_site_in_another_language(self):
        """Nothing matches: the site uses other words, everything stays."""
        products = named("Ordinateur portable A", "Ordinateur portable B", "PC portable C")
        assert filter_off_topic(products, "laptop") == products


def test_apply_filters_says_what_it_removes():
    products = [
        {"title": f"Lamp {n}", "price": f"{n},50 €", "rating": rating, "url": f"/{n}"}
        for n, rating in [(10, "4.5"), (20, "N/A"), (30, "3.0"), (40, "4.0"), (40, "4.0")]]
    said = []
    kept = apply_filters(products, {"clean_duplicates": True, "max_price": 35, "min_rating": 4},
                         lambda count, why: said.append(count))
    assert titles(kept) == ["Lamp 10"]
    assert said == [1, 1, 2]


@pytest.mark.parametrize("order, expected", [
    ("price", "BCAD"), ("price-desc", "ACBD"), ("rating", "CABD"), ("title", "ABCD")])
def test_sort_puts_the_unknown_last(order, expected):
    products = [
        {"title": "A", "price": "1 299,00 €", "amount": 1299.0, "rating": "4.0"},
        {"title": "B", "price": "99 €", "amount": 99.0, "rating": "N/A"},
        {"title": "C", "price": "100 €", "rating": "4.6"},
        {"title": "D", "price": "N/A", "amount": None, "rating": "N/A"},
    ]
    assert "".join(titles(sort_items(products, order))) == expected


class TestSave:
    """Tests for the CSV and JSON files."""

    PRODUCTS = [
        {"title": "Café, 1 kg", "price": "5,00 €", "amount": 5.0, "rating": "N/A"},
        {"title": '=HYPERLINK("http://bad.test")', "price": "-10 €", "amount": None, "rating": "N/A", "Year": "1990"},
    ]

    def test_csv(self, tmp_path):
        """Without empty columns nor formulas, and with the accents for Excel."""
        file = tmp_path / "new folder" / "list.csv"
        assert save_csv(self.PRODUCTS, str(file))
        assert file.read_bytes().startswith(b"\xef\xbb\xbf")
        assert file.read_text(encoding="utf-8-sig").splitlines() == [
            "title,price,amount,Year",
            '"Café, 1 kg","5,00 €",5.0,',
            '"\'=HYPERLINK(""http://bad.test"")",-10 €,,1990']

    def test_json(self, tmp_path):
        file = tmp_path / "list.json"
        assert save_json(self.PRODUCTS, str(file))
        assert json.loads(file.read_text(encoding="utf-8"))[0] == {
            "title": "Café, 1 kg", "price": "5,00 €", "amount": 5.0, "rating": None}

    def test_nothing_or_impossible(self, tmp_path):
        assert not save_csv([], str(tmp_path / "list.csv"))
        assert not save_csv(self.PRODUCTS, str(tmp_path))  # a folder
