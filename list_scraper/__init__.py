"""
list-scraper: reads the list shown by a web page, whatever the site

    from list_scraper import ListScraper, save_csv

    items = ListScraper().scrape("https://books.toscrape.com/", max_results=60)
    save_csv(items, "books.csv")
"""

from .agent import Agent
from .extract import extract_items
from .files import save_csv, save_json, save_xlsx
from .filters import (
    apply_filters,
    filter_by_price_range,
    filter_by_rating,
    filter_by_search_term,
    remove_duplicates,
    remove_similar_duplicates,
    sort_items,
)
from .scraper import VERSION as __version__, ListScraper, scrape_all
from .values import extract_price_value

__author__ = "Amen Allah Hadded"
__license__ = "MIT"

__all__ = [
    "ListScraper",
    "Agent",
    "scrape_all",
    "extract_items",
    "apply_filters",
    "remove_duplicates",
    "remove_similar_duplicates",
    "filter_by_search_term",
    "filter_by_price_range",
    "filter_by_rating",
    "sort_items",
    "extract_price_value",
    "save_csv",
    "save_json",
    "save_xlsx",
    "AmazonScraperSelenium",
]


def __getattr__(name):
    """The Amazon search needs Selenium, which is slow to load: only when it is asked for"""
    if name in ("AmazonScraperSelenium", "AMAZON_SITES"):
        from . import amazon
        return getattr(amazon, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
