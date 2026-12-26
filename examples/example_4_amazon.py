"""
Example 4: Search Amazon in one of 15 countries

This part drives Chrome with Selenium: python -m pip install ".[amazon]"
Check the conditions of use of Amazon first.
"""

from list_scraper import (
    AmazonScraperSelenium,
    filter_by_price_range,
    remove_duplicates,
    remove_similar_duplicates,
    save_csv,
)

scraper = AmazonScraperSelenium(amazon_site="FR")
try:
    products = scraper.scrape_amazon(
        search_query="laptop",
        max_results=50,
        collect_all_pages=True,  # as many pages as needed
    )
finally:
    scraper.close()  # closes the browser, whatever happened

products = remove_similar_duplicates(remove_duplicates(products))
products = filter_by_price_range(products, min_price=300, max_price=1500)

for product in products:
    print(f"{product['price']:>12}  {product['title'][:70]}")

save_csv(products, "laptops.csv")
