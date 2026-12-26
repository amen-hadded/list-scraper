"""
Example 2: Keep, sort and compare
"""

from list_scraper import (
    ListScraper,
    filter_by_price_range,
    filter_by_rating,
    filter_by_search_term,
    save_csv,
    sort_items,
)

books = ListScraper().scrape("https://books.toscrape.com/", max_pages=3)
print(f"Three pages: {len(books)} books")

cheap = filter_by_price_range(books, max_price=30)
print(f"Up to 30 pounds: {len(cheap)}")

good = filter_by_rating(cheap, min_rating=4)
print(f"and rated 4 or 5: {len(good)}")

print(f"with 'the' in the title: {len(filter_by_search_term(good, 'the'))}")

for book in sort_items(good, "price"):
    print(f"  {book['price']:>8}  {book['title']}")

save_csv(sort_items(good, "price"), "good_books.csv")

# The same filters can be given to the scraper. It then reads as many pages as
# needed to find ten books that match.
scraper = ListScraper()
ten = scraper.scrape("https://books.toscrape.com/", max_results=10, filters={"max_price": 30, "min_rating": 4})
print(f"Ten good and cheap books: {len(ten)} found. {scraper.ending}")
