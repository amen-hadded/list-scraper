"""
Amazon search in 15 countries, driven with Selenium
"""

import time
import random
import logging
import re
import requests
from urllib.parse import quote_plus

# Imports Selenium
from selenium import webdriver
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager
from parsel import Selector

from .files import save_csv
from .values import parse_rating

logger = logging.getLogger(__name__)

# Pause between two pages, in seconds. This is the only deliberate delay:
# it keeps the request rate reasonable for the site.
PAGE_DELAY = (2, 5)

# How long to wait for the results to appear, in seconds
RESULTS_TIMEOUT = 15

RESULT_CARD = '[data-component-type="s-search-result"]'
CAPTCHA_FORM = 'form[action*="validateCaptcha"]'

# Country-to-domain mapping for Amazon
AMAZON_SITES = {
    'FR': {'domain': 'amazon.fr', 'locale': 'fr_FR', 'currency': '€'},
    'DE': {'domain': 'amazon.de', 'locale': 'de_DE', 'currency': '€'},
    'IT': {'domain': 'amazon.it', 'locale': 'it_IT', 'currency': '€'},
    'ES': {'domain': 'amazon.es', 'locale': 'es_ES', 'currency': '€'},
    'GB': {'domain': 'amazon.co.uk', 'locale': 'en_GB', 'currency': '£'},
    'US': {'domain': 'amazon.com', 'locale': 'en_US', 'currency': '$'},
    'CA': {'domain': 'amazon.ca', 'locale': 'en_CA', 'currency': '$'},
    'BR': {'domain': 'amazon.com.br', 'locale': 'pt_BR', 'currency': 'R$'},
    'JP': {'domain': 'amazon.co.jp', 'locale': 'ja_JP', 'currency': '¥'},
    'IN': {'domain': 'amazon.in', 'locale': 'en_IN', 'currency': '₹'},
    'AU': {'domain': 'amazon.com.au', 'locale': 'en_AU', 'currency': '$'},
    'SE': {'domain': 'amazon.se', 'locale': 'sv_SE', 'currency': 'kr'},
    'NL': {'domain': 'amazon.nl', 'locale': 'nl_NL', 'currency': '€'},
    'BE': {'domain': 'amazon.be', 'locale': 'fr_BE', 'currency': '€'},
    'PL': {'domain': 'amazon.pl', 'locale': 'pl_PL', 'currency': 'zł'},
}


def detect_country_from_ip():
    """Detects country based on user's public IP"""
    try:
        # Use IP geolocation service
        response = requests.get('https://ipapi.co/json/', timeout=5)
        if response.status_code == 200:
            data = response.json()
            country_code = data.get('country_code', 'FR').upper()
            country_name = data.get('country_name', 'France')
            ip = data.get('ip', 'N/A')
            logger.info(f"IP detection: {ip} ({country_name})")
            return country_code
    except Exception as e:
        logger.warning(f"Unable to detect IP: {e}")
    return 'FR'  # Default: France


def get_amazon_domain(country_code=None):
    """Returns Amazon domain for a country"""
    if country_code is None:
        country_code = detect_country_from_ip()
    
    country_code = country_code.upper()
    
    if country_code in AMAZON_SITES:
        site_info = AMAZON_SITES[country_code]
        logger.info(f"Amazon site selected: {site_info['domain']}")
        return country_code, site_info
    else:
        logger.warning(f"Country '{country_code}' not supported, using FR as default")
        return 'FR', AMAZON_SITES['FR']


class AmazonScraperSelenium:
    """Amazon Scraper with Selenium (anti-detection) - Multi-site"""
    
    def __init__(self, amazon_site=None):
        """
        Initializes the scraper
        
        Args:
            amazon_site: Optional country code (ex: 'FR', 'US', 'DE')
                        If None, automatic detection by IP
        """
        self.driver = None
        
        # Determine which Amazon site to use
        if amazon_site is None:
            self.country_code, self.site_info = get_amazon_domain()
        else:
            self.country_code, self.site_info = get_amazon_domain(amazon_site)
        
        logger.info(f"Scraper configured for: {self.site_info['domain']}")
        self.setup_driver()
    
    def setup_driver(self):
        """Configure Chrome driver to avoid detection"""
        
        logger.info("Configuring Selenium with anti-detection")
        
        options = Options()
        
        # Headless mode - hide browser window
        options.add_argument("--headless=new")
        
        # Anti-detection options
        options.add_argument("--disable-blink-features=AutomationControlled")
        options.add_experimental_option("excludeSwitches", ["enable-automation"])
        options.add_experimental_option('useAutomationExtension', False)
        
        # Realistic User-Agent
        user_agent = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        )
        options.add_argument(f"user-agent={user_agent}")
        
        # Disable images for faster loading
        options.add_argument("--blink-settings=imagesEnabled=false")
        
        # Do not wait for the images, ads and trackers of the page
        options.page_load_strategy = "eager"
        
        # Window size (human-like)
        options.add_argument("--window-size=1920,1080")
        
        # Use webdriver-manager to manage ChromeDriver automatically
        service = Service(ChromeDriverManager().install())
        self.driver = webdriver.Chrome(service=service, options=options)
        
        # Inject JavaScript to hide bot markers
        self.driver.execute_script("""
            // Hide navigator.webdriver
            Object.defineProperty(navigator, 'webdriver', {
                get: () => undefined
            });
            
            // Hide chrome
            Object.defineProperty(navigator, 'chrome', {
                get: () => undefined
            });
        """)
        
        logger.info("Chrome driver configured (anti-detection)")
    
    def scrape_amazon(self, search_query: str, max_results: int = 10, collect_all_pages: bool = False, target_page: int = None, start_page: int = 1):
        """
        Scrape Amazon for a given search with pagination support
        
        Args:
            search_query: Search term (ex: "lenovo legion")
            max_results: Number of products to extract (ignored if target_page is set)
            collect_all_pages: If True, collect from all pages up to max_results
            target_page: If set, collect all items up to this page (1-7)
            start_page: First page to load (default: 1)
            
        Returns:
            List of products
        """
        
        all_products = []
        current_page_url = None
        page_number = start_page
        
        try:
            # 1. Build URL with appropriate Amazon domain
            search_query_encoded = quote_plus(search_query)
            domain = self.site_info['domain']
            current_page_url = f"https://www.{domain}/s?k={search_query_encoded}"
            if start_page > 1:
                current_page_url += f"&page={start_page}"
            
            logger.info(f"Accessing: {current_page_url}")
            
            # Determine collection mode
            use_page_limit = target_page is not None
            
            # Loop through pages
            while current_page_url and (page_number <= target_page if use_page_limit else len(all_products) < max_results):
                # 2. Load the page
                self.driver.get(current_page_url)
                
                # 3. Wait for results to load
                try:
                    WebDriverWait(self.driver, RESULTS_TIMEOUT).until(
                        EC.presence_of_element_located(
                            (By.CSS_SELECTOR, f"{RESULT_CARD}, {CAPTCHA_FORM}")
                        )
                    )
                except TimeoutException:
                    logger.warning("No results appeared before the timeout")
                
                # 4. Get the HTML and parse it once
                selector = Selector(text=self.driver.page_source)
                
                if selector.css(CAPTCHA_FORM):
                    logger.warning("Amazon is asking for a CAPTCHA, stopping here. Try again later.")
                    break
                
                logger.info(f"Page {page_number} loaded, extracting products...")
                
                # 5. Extract the products (no limit when collecting whole pages)
                remaining = None if use_page_limit else max_results - len(all_products)
                page_products = self._extract_products(selector, remaining)
                all_products.extend(page_products)
                
                logger.info(f"Collected {len(all_products)} products so far")
                
                # Check if we need to continue to next page
                should_continue = False
                
                if use_page_limit:
                    # Continue if we haven't reached target page
                    should_continue = page_number < target_page
                else:
                    # Continue if we need more items
                    should_continue = collect_all_pages and len(all_products) < max_results
                
                if should_continue:
                    next_page_url = self._get_next_page_url(selector)
                    if next_page_url:
                        current_page_url = next_page_url
                        page_number += 1
                        logger.info(f"Moving to page {page_number}...")
                        time.sleep(random.uniform(*PAGE_DELAY))
                    else:
                        logger.info("No next page available")
                        break
                else:
                    break
            
            return all_products
            
        except Exception as e:
            logger.error(f"Error: {e}")
            return all_products
    
    def _get_next_page_url(self, selector: Selector) -> str:
        """
        Extracts the URL of the next page from pagination
        
        Args:
            selector: Parsed HTML of the current page
            
        Returns:
            URL of next page or None if not available
        """
        try:
            # Look for next page link in pagination
            # Pattern: a tag with s-pagination-next class
            next_links = selector.css('a.s-pagination-next::attr(href)').getall()
            
            if next_links:
                next_url = next_links[0]
                # Ensure it's a full URL
                domain = self.site_info['domain']
                if not next_url.startswith('http'):
                    next_url = f"https://www.{domain}{next_url}"
                logger.info(f"Found next page: {next_url}")
                return next_url
            
            logger.info("No next page found")
            return None
            
        except Exception as e:
            logger.error(f"Error extracting next page URL: {e}")
            return None
    
    def _extract_products(self, selector: Selector, max_results: int = None) -> list:
        """Extracts products from a parsed page (all of them if max_results is None)"""
        
        products = []
        
        # Find product cards
        cards = selector.css(RESULT_CARD)
        logger.info(f"{len(cards)} products found on this page")
        
        for idx, card in enumerate(cards[:max_results], 1):
            try:
                # Title
                title_spans = card.css("h2 span::text").getall()
                title = " ".join(title_spans).strip() if title_spans else "N/A"
                
                # Price - Use intelligent logic
                price = self._extract_price_intelligent(card)
                
                # Rating
                rating_text = card.css(".a-icon-alt::text").get()
                rating = parse_rating(rating_text)
                
                # ASIN
                asin = card.attrib.get("data-asin", "N/A")
                
                # URL - Short canonical link, built from the ASIN when there is one
                domain = self.site_info['domain']
                if asin and asin != "N/A":
                    url = f"https://www.{domain}/dp/{asin}"
                else:
                    href = card.css("a.a-link-normal.s-no-outline::attr(href)").get()
                    url = href if href and href.startswith("http") else f"https://www.{domain}{href}" if href else "N/A"
                
                product = {
                    "asin": asin,
                    "title": title,
                    "price": price,
                    "rating": rating,
                    "url": url
                }
                
                products.append(product)
                logger.info(f"[{idx}] {title[:60]}... | {price}")
                
            except Exception as e:
                logger.error(f"  Extraction error [{idx}]: {e}")
                continue
        
        return products
    
    def _extract_price_intelligent(self, card) -> str:
        """
        Intelligent and dynamic price extraction with multiple strategies
        Adapts to all price formats and currencies (€, $, £, ¥, etc.)
        """
        try:
            currency = self.site_info['currency']  # Get currency from site
            
            # Strategy 1: Classic method (whole + fraction)
            price_whole = card.css(".a-price-whole::text").get()
            price_frac = card.css(".a-price-fraction::text").get()
            
            if price_whole and price_frac:
                # Format with fraction (ex: "123,45" or "123.45")
                return f"{price_whole.strip()}.{price_frac.strip()} {currency}"
            elif price_whole:
                return f"{price_whole.strip()} {currency}"
            
            # Strategy 2: Look in price spans
            price_spans = card.css("span.a-price::text").getall()
            if price_spans:
                for span in price_spans:
                    span_clean = span.strip()
                    if currency in span_clean or re.match(r"[\d,.\s]+", span_clean):
                        return span_clean
            
            # Strategy 3: Patterns for different currencies
            all_text = " ".join(card.css("::text").getall())
            
            # Pattern for currency before number (ex: "£123" or "$456")
            if currency in ["$", "£", "€", "¥"]:
                escaped_currency = re.escape(currency)
                price_pattern = re.search(
                    rf"{escaped_currency}\s*([\d]+[\s,.\d]*)",
                    all_text
                )
                if price_pattern:
                    return f"{currency}{price_pattern.group(1).strip()}"
            
            # Strategy 4: Pattern for currency after number (ex: "123€" or "456£")
            if currency in ["€", "£", "¥", "₹", "kr", "zł", "R$"]:
                escaped_currency = re.escape(currency)
                price_pattern = re.search(
                    rf"([\d]+[\s,.\d]*)\s*{escaped_currency}",
                    all_text
                )
                if price_pattern:
                    return f"{price_pattern.group(1).strip()} {currency}"
            
            # Strategy 5: Look in data-attributes
            price_attr = card.attrib.get("data-price", None)
            if price_attr:
                return f"{price_attr} {currency}"
            
            # Strategy 6: Look in div.a-price-range
            range_price = card.css(".a-price-range::text").get()
            if range_price:
                return range_price.strip()
            
            # Fallback
            return "N/A"
            
        except Exception as e:
            logger.debug(f"Price extraction error: {e}")
            return "N/A"
    
    def save_csv(self, products: list, filename: str = "amazon_results.csv"):
        """Saves results to CSV"""
        save_csv(products, filename)
    
    def close(self):
        """Closes the browser"""
        if self.driver:
            self.driver.quit()
