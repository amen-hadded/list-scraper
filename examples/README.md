# Examples

Four short scripts, to run from any folder once the package is installed (`python -m pip install .`):

| Script | What it shows |
| --- | --- |
| [example_1_basic.py](example_1_basic.py) | Read a list and save it |
| [example_2_filtering.py](example_2_filtering.py) | Keep, sort and compare: price, rating, words of the title |
| [example_3_pagination.py](example_3_pagination.py) | Follow the pages one by one, and stop when you want |
| [example_4_amazon.py](example_4_amazon.py) | Search Amazon in one of 15 countries (needs `python -m pip install ".[amazon]"`) |

The first three use [books.toscrape.com](https://books.toscrape.com/), a shop made to practise on.

## Several sites at the same time

```python
from list_scraper import save_csv, scrape_all, sort_items

items = scrape_all([
    "https://first-shop.example/laptops",
    "https://second-shop.example/laptops",
], max_results=50)
save_csv(sort_items(items, "price"), "laptops.csv")
```

Each item has a `site`. Two sites are never kept waiting for each other, and one site never gets two requests at once.

## When the list is not the right one

```python
ListScraper(rank=1)                 # the second list of the page
ListScraper(card=".product-card")   # the CSS selector of one entry
Agent()                             # looks on other sites when this one gives nothing
```
