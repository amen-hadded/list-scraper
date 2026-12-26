"""
Example 1: Read a list and save it
"""

from list_scraper import ListScraper, save_csv

scraper = ListScraper()

# As many pages as needed for 40 books
books = scraper.scrape("https://books.toscrape.com/", max_results=40)
print(f"{len(books)} books. {scraper.ending}")

for i, book in enumerate(books[:10], 1):
    print(f"[{i}] {book['title']}")
    print(f"    {book['price']}, rated {book['rating']} out of 5")

save_csv(books, "books.csv")
