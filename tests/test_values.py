"""Tests for list_scraper.values module: prices and ratings of many countries."""

import pytest

from list_scraper.values import PRICE, RATING, country_of, currency_of, extract_price_value, parse_rating, price_values, rating_in


@pytest.mark.parametrize("text, expected", [
    ("1,299.99 $", 1299.99),
    ("1.299.99 €", 1299.99),      # amazon.de, as built by the scraper
    ("1.299,99 €", 1299.99),
    ("1\u202f299.99 €", 1299.99),  # amazon.fr
    ("12,800 ¥", 12800.0),
    ("1,23,456 ₹", 123456.0),
    ("10,00 € - 20,00 €", 10.0),
    ("CHF 1'299.50", 1299.5),
    ("399€95", 399.95),
    ("2 299,000 DT", 2299.0),     # three decimals in Tunisia
    ("29,900 TND", 29.9),
    ("1.250.000 €", 1250000.0),
])
def test_extract_price_thousands(text, expected):
    """Prices above 1000 keep their thousands."""
    assert extract_price_value(text) == expected


@pytest.mark.parametrize("text", ["16 Go DDR5", "144 Hz", "$80M", "Windows 11", "4.5 / 5", "2 dtex"])
def test_numbers_that_are_not_prices(text):
    assert not PRICE.search(text)


def test_doubtful_prices_follow_the_others():
    """"1,800 DT" is 1.8 dinars in some shops, and 1800 in others: the rest of the list tells."""
    assert price_values(["1,800 DT", "650 DT", "2,400 DT"], [None] * 3) == [1800, 650, 2400]
    assert price_values(["1,800 DT", "650,500 DT"], [None] * 2) == [1.8, 650.5]
    assert price_values(["1,800 DT"], [1800.0]) == [1800]  # written for machines next to it


@pytest.mark.parametrize("text, expected", [
    ("4.3 out of 5 stars", "4.3"),
    ("4,3 sur 5 étoiles", "4.3"),
    ("5つ星のうち4.3", "4.3"),
    (None, "N/A"),
])
def test_parse_rating(text, expected):
    """Ratings are read the same way on every Amazon site."""
    assert parse_rating(text) == expected


@pytest.mark.parametrize("text, amount, country, currency", [
    ("1.899,99 Lei", 1899.99, "ro", "RON"), ("1.299,-", 1299, "no", "NOK"), ("34,500৳", 34500, "bd", "BDT"), ("17,100원", 17100, "kr", "KRW"),
    ("3,480万円", 34800000, "jp", "JPY"), ("59.70元", 59.7, "cn", "CNY"), ("₹ 1.25 Cr", 12500000, "in", "INR"), ("64 999 ₴", 64999, "ua", "UAH"),
    ("24.799 TL", 24799, "tr", "TRY"), ("550 kr", 550, "se", "SEK"), ("4 800 DH", 4800, "ma", "MAD"), ("KSh 9,699", 9699, "ke", "KES"),
    ("63,000.00 جنيه", 63000, "eg", "EGP"), ("٣٬٤٩٩ ر.س", 3499, "sa", "SAR"), ("2 299,000 د.ت", 2299, "tn", "TND"),
    ("12.990.000₫", 12990000, "vn", "VND"), ("Rp 1.299.000", 1299000, "id", "IDR"), ("R$ 3.499,90", 3499.9, "br", "BRL"),
    ("299 990 Ft", 299990, "hu", "HUF"), ("23 990 Kč", 23990, "cz", "CZK"), ("3 499,00 zł", 3499, "pl", "PLN"), ("89 990 ₽", 89990, "ru", "RUB"),
    ("350 000 FCFA", 350000, "sn", "XOF"), ("฿1,990", 1990, "th", "THB"),
    # The same sign, in four countries
    ("$12,999", 12999, "mx", "MXN"), ("$1.299.990", 1299990, "cl", "CLP"), ("$12.99", 12.99, "au", "AUD"), ("$12.99", 12.99, None, "USD"),
])
def test_prices_of_the_world(text, amount, country, currency):
    assert PRICE.search(text)
    assert extract_price_value(text) == amount
    assert currency_of(text, country) == currency


@pytest.mark.parametrize("url, language, country", [
    ("https://shop.com.tn/", "", "tn"), ("https://shop.test/", "sv-SE", "se"), ("https://shop.test/", "ja", "jp"), ("https://shop.test/", "", None)])
def test_country_of_a_site(url, language, country):
    assert country_of(url, language) == country


@pytest.mark.parametrize("text, rating", [
    ("4,5 / 5", "4.5"), ("4.8 из 5", "4.8"), ("7,6 van de 10", "3.8"), ("8.6/10", "4.3"), ("5/10/2026", None), ("1 of 10", None)])
def test_ratings_out_of_five_or_ten(text, rating):
    found = RATING.search(text)
    assert (found and rating_in(found)) == rating
