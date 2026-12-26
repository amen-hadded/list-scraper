"""
Example 3: Follow the pages one by one, and stop when you want
"""

from list_scraper import ListScraper, save_csv

scraper = ListScraper()
books = []

for page in scraper.pages("https://books.toscrape.com/"):
    books += page.items  # only the new ones
    print(f"Page {page.number}: {len(page.items)} books in {page.seconds:.1f} s")
    if page.number == 5 or any(book["amount"] < 11 for book in page.items):
        break  # nothing was read in advance

# "amount" is the price as a number, or None
prices = [book["amount"] for book in books if book["amount"] is not None]
print(f"{len(prices)} prices, from {min(prices)} to {max(prices)}")

for name, low, high in (("cheap", 0, 20), ("middle", 20, 40), ("expensive", 40, float("inf"))):
    part = [book for book in books if book["amount"] is not None and low <= book["amount"] < high]
    print(f"  {name}: {len(part)}")
    save_csv(part, f"books_{name}.csv")
