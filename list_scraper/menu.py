"""
Menus in the terminal: choose a source, filter, display and save
"""

import logging

from .files import save_csv
from .filters import apply_filters
from .scraper import ListScraper

# ANSI color codes
class Colors:
    CYAN = '\033[96m'
    YELLOW = '\033[93m'
    GREEN = '\033[92m'
    RED = '\033[91m'
    BLUE = '\033[94m'
    MAGENTA = '\033[95m'
    WHITE = '\033[97m'
    RESET = '\033[0m'
    BOLD = '\033[1m'

# Pixel characters
PIXEL_FULL = '█'
PIXEL_LIGHT = '░'


def print_logo():
    """Print ASCII art logo"""
    logo = f"""
{Colors.CYAN}{Colors.BOLD}
    ███████╗ ██████╗██████╗  █████╗ ██████╗ ███████╗██████╗
    ██╔════╝██╔════╝██╔══██╗██╔══██╗██╔══██╗██╔════╝██╔══██╗
    ███████╗██║     ██████╔╝███████║██████╔╝█████╗  ██████╔╝
    ╚════██║██║     ██╔══██╗██╔══██║██╔═══╝ ██╔══╝  ██╔══██╗
    ███████║╚██████╗██║  ██║██║  ██║██║     ███████╗██║  ██║
    ╚══════╝ ╚═════╝╚═╝  ╚═╝╚═╝  ╚═╝╚═╝     ╚══════╝╚═╝  ╚═╝
{Colors.RESET}
    {Colors.YELLOW}list-scraper: the list of any page, on any site{Colors.RESET}
"""
    print(logo)


def print_header(title):
    """Print formatted header with pixel border"""
    width = 70
    border = PIXEL_LIGHT * width
    print(f"\n{Colors.CYAN}{border}{Colors.RESET}")
    print(f"{Colors.CYAN}{Colors.BOLD}  {title}{Colors.RESET}")
    print(f"{Colors.CYAN}{border}{Colors.RESET}\n")


def print_section(title):
    """Print formatted section with visual indicator"""
    print(f"\n{Colors.YELLOW}▼ {title}{Colors.RESET}")
    print(f"{Colors.YELLOW}{'-' * 60}{Colors.RESET}")


def display_sites_menu(AMAZON_SITES):
    """Display available Amazon sites and return user choice"""
    sites_list = list(AMAZON_SITES.items())
    print(f"{Colors.BOLD}Available Amazon sites:{Colors.RESET}")
    print(f"{Colors.CYAN}{'-' * 50}{Colors.RESET}")
    for i, (code, info) in enumerate(sites_list, 1):
        icon = f"{Colors.GREEN}●{Colors.RESET}" if i % 2 == 1 else f"{Colors.YELLOW}●{Colors.RESET}"
        print(f"  {icon} {i:2d}. [{Colors.BOLD}{code}{Colors.RESET}] {info['domain']:<20} ({Colors.CYAN}{info['locale']}{Colors.RESET})")
    
    print(f"{Colors.CYAN}{'-' * 50}{Colors.RESET}")
    print(f"  {Colors.GREEN}●{Colors.RESET} 0. {Colors.YELLOW}Automatic detection by IP (recommended){Colors.RESET}\n")
    
    # Get user choice
    choice = input(f"{Colors.MAGENTA}➤{Colors.RESET} Choose a site (number, code, or 0): ").strip().upper()
    
    amazon_site = None
    
    # Check if it's a number
    if choice.isdigit():
        choice_num = int(choice)
        if 1 <= choice_num <= len(sites_list):
            amazon_site = sites_list[choice_num - 1][0]
            print(f"{Colors.GREEN}✓ Site selected:{Colors.RESET} {Colors.BOLD}{AMAZON_SITES[amazon_site]['domain']}{Colors.RESET}\n")
        elif choice_num == 0:
            print(f"{Colors.YELLOW}⟳ Auto-detecting country by IP...{Colors.RESET}\n")
        else:
            print(f"{Colors.YELLOW}⚠ Invalid number (1-{len(sites_list)}), using automatic detection{Colors.RESET}\n")
    # Check if it's a country code
    elif choice in AMAZON_SITES:
        amazon_site = choice
        print(f"{Colors.GREEN}✓ Site selected:{Colors.RESET} {Colors.BOLD}{AMAZON_SITES[choice]['domain']}{Colors.RESET}\n")
    elif choice == "":
        print(f"{Colors.YELLOW}⟳ Auto-detecting country by IP...{Colors.RESET}\n")
    else:
        print(f"{Colors.YELLOW}⚠ Invalid code, using automatic detection{Colors.RESET}\n")
    
    return amazon_site


def get_source():
    """Ask what to scrape. Returns an address, or None for the Amazon search"""
    print_logo()
    print(f"{Colors.BOLD}What do you want to scrape?{Colors.RESET}")
    print(f"  {Colors.CYAN}1.{Colors.RESET} Any site       {Colors.YELLOW}(paste the address of a page that shows a list){Colors.RESET}")
    print(f"  {Colors.CYAN}2.{Colors.RESET} Amazon search  {Colors.YELLOW}(15 countries){Colors.RESET}\n")
    answer = input(f"{Colors.MAGENTA}➤{Colors.RESET} Paste an address, or choose 1 or 2: ").strip()
    if answer == '2':
        return None
    while '.' not in answer:
        answer = input(f"{Colors.MAGENTA}➤{Colors.RESET} Address of the page: ").strip()
    return answer


def get_page_count():
    """Ask how many pages to read"""
    answer = input(f"{Colors.MAGENTA}➤{Colors.RESET} How many pages? {Colors.CYAN}(default: 1){Colors.RESET}: ").strip()
    return max(1, int(answer)) if answer.isdigit() else 1


def get_search_term():
    """Get search term from user"""
    search_term = input(f"{Colors.MAGENTA}➤{Colors.RESET} Enter search term {Colors.CYAN}(default: 'bicycle'){Colors.RESET}: ").strip()
    if not search_term:
        search_term = "bicycle"
    print(f"{Colors.GREEN}✓ Search term:{Colors.RESET} {Colors.BOLD}{search_term}{Colors.RESET}\n")
    return search_term


def get_collection_mode():
    """Display collection options and return parameters"""
    print_section("How do you want to collect data?")
    print(f"{Colors.BOLD}OPTIONS:{Colors.RESET}")
    print(f"  {Colors.CYAN}1.{Colors.RESET} Number of items      {Colors.YELLOW}(e.g., collect 50 items){Colors.RESET}")
    print(f"  {Colors.CYAN}2.{Colors.RESET} Specific page        {Colors.YELLOW}(e.g., collect from page 1){Colors.RESET}")
    print(f"  {Colors.CYAN}3.{Colors.RESET} Page range           {Colors.YELLOW}(e.g., collect pages 1 to 3){Colors.RESET}")
    print(f"  {Colors.CYAN}4.{Colors.RESET} All pages            {Colors.YELLOW}(collect all, max 7 pages){Colors.RESET}")
    print(f"  {Colors.CYAN}5.{Colors.RESET} Default              {Colors.GREEN}(20 items from page 1){Colors.RESET}")
    print(f"{Colors.CYAN}{'-' * 60}{Colors.RESET}")
    
    choice = input(f"\n{Colors.MAGENTA}➤{Colors.RESET} Select option (1-5): ").strip()
    
    max_results = 20
    collect_all_pages = False
    target_page = None
    start_page = 1
    
    if choice == '1':
        # Option 1: Number of items
        num_items = input(f"{Colors.MAGENTA}➤{Colors.RESET} Enter number of items: ").strip()
        if num_items.isdigit():
            max_results = int(num_items)
            if max_results > 20:
                collect_all_pages = True
            print(f"{Colors.GREEN}✓{Colors.RESET} Will collect {Colors.BOLD}{max_results}{Colors.RESET} items across pages")
        else:
            print(f"{Colors.YELLOW}⚠ Invalid input, using default (20 items){Colors.RESET}")
    
    elif choice == '2':
        # Option 2: Specific page
        page_num = input(f"{Colors.MAGENTA}➤{Colors.RESET} Enter page number (1-7): ").strip()
        if page_num.isdigit():
            page = int(page_num)
            if 1 <= page <= 7:
                max_results = 10000
                collect_all_pages = True
                target_page = page
                print(f"{Colors.GREEN}✓{Colors.RESET} Will collect all items from page 1 to page {Colors.BOLD}{page}{Colors.RESET}")
            else:
                print(f"{Colors.YELLOW}⚠ Invalid page number (1-7), using default (page 1){Colors.RESET}")
        else:
            print(f"{Colors.YELLOW}⚠ Invalid input, using default (page 1){Colors.RESET}")
    
    elif choice == '3':
        # Option 3: Page range
        page_range = input(f"{Colors.MAGENTA}➤{Colors.RESET} Enter page range (e.g., 1-3): ").strip()
        if '-' in page_range:
            try:
                parts = page_range.split('-')
                start = int(parts[0].strip())
                end = int(parts[1].strip())
                
                if 1 <= start <= 7 and 1 <= end <= 7 and start <= end:
                    max_results = 10000
                    collect_all_pages = True
                    start_page = start
                    target_page = end
                    print(f"{Colors.GREEN}✓{Colors.RESET} Will collect all items from page {start} to page {Colors.BOLD}{end}{Colors.RESET}")
                else:
                    print(f"{Colors.YELLOW}⚠ Invalid range (1-7), using default (page 1){Colors.RESET}")
            except:
                print(f"{Colors.YELLOW}⚠ Invalid format, using default (page 1){Colors.RESET}")
        else:
            print(f"{Colors.YELLOW}⚠ Invalid format, use 'start-end' (e.g., 1-3){Colors.RESET}")
    
    elif choice == '4':
        # Option 4: All pages
        max_results = 10000
        collect_all_pages = True
        target_page = 7
        print(f"{Colors.GREEN}✓{Colors.RESET} Will collect from {Colors.BOLD}ALL PAGES{Colors.RESET} (max 7 pages)")
    
    elif choice == '5' or choice == '':
        # Option 5: Default
        print(f"{Colors.GREEN}✓{Colors.RESET} Using default: {Colors.BOLD}20 items{Colors.RESET} from page 1")
    
    else:
        print(f"{Colors.YELLOW}⚠ Invalid option '{choice}', using default (20 items){Colors.RESET}")
    
    return max_results, collect_all_pages, target_page, start_page, choice


def get_filtering_options(search_term):
    """Get filtering options from user"""
    print_section("DATA CLEANING OPTIONS")
    print(f"  {Colors.CYAN}1.{Colors.RESET} Remove duplicates (same product)")
    print(f"  {Colors.CYAN}2.{Colors.RESET} Remove similar products (similar titles)")
    print(f"  {Colors.CYAN}3.{Colors.RESET} Filter by search term\n")
    
    filter_term = input(f"{Colors.MAGENTA}➤{Colors.RESET} Filter term {Colors.CYAN}(default: {search_term or 'none'}){Colors.RESET}: ").strip()
    if not filter_term:
        filter_term = search_term
    print()
    
    # Get cleaning preferences
    clean_duplicates = input(f"{Colors.MAGENTA}➤{Colors.RESET} Remove exact duplicates? {Colors.CYAN}(y/n, default: y){Colors.RESET}: ").strip().lower() != 'n'
    clean_similar = input(f"{Colors.MAGENTA}➤{Colors.RESET} Remove similar products? {Colors.CYAN}(y/n, default: n){Colors.RESET}: ").strip().lower() == 'y'
    filter_by_term = bool(filter_term) and input(f"{Colors.MAGENTA}➤{Colors.RESET} Filter by '{filter_term}'? {Colors.CYAN}(y/n, default: y){Colors.RESET}: ").strip().lower() != 'n'
    
    # Price filter
    filter_price = input(f"{Colors.MAGENTA}➤{Colors.RESET} Filter by price? {Colors.CYAN}(y/n, default: n){Colors.RESET}: ").strip().lower() == 'y'
    min_price = None
    max_price = None
    if filter_price:
        try:
            min_input = input(f"{Colors.MAGENTA}  ➤{Colors.RESET} Min price (leave empty for no minimum): ").strip()
            if min_input:
                min_price = float(min_input)
            max_input = input(f"{Colors.MAGENTA}  ➤{Colors.RESET} Max price (leave empty for no maximum): ").strip()
            if max_input:
                max_price = float(max_input)
        except ValueError:
            print(f"{Colors.YELLOW}⚠ Invalid price input, skipping price filter{Colors.RESET}")
    
    # Rating filter
    filter_rating = input(f"{Colors.MAGENTA}➤{Colors.RESET} Filter by rating? {Colors.CYAN}(y/n, default: n){Colors.RESET}: ").strip().lower() == 'y'
    min_rating = None
    if filter_rating:
        try:
            rating_input = input(f"{Colors.MAGENTA}  ➤{Colors.RESET} Minimum rating (e.g., 3.5): ").strip()
            if rating_input:
                min_rating = float(rating_input)
        except ValueError:
            print(f"{Colors.YELLOW}⚠ Invalid rating input, skipping rating filter{Colors.RESET}")
    
    return {
        'clean_duplicates': clean_duplicates,
        'clean_similar': clean_similar,
        'filter_term': filter_term if filter_by_term else None,
        'min_price': min_price,
        'max_price': max_price,
        'min_rating': min_rating
    }


def print_removed(count, reason):
    """Say what a filter has left out"""
    print(f"{Colors.YELLOW}⚙{Colors.RESET} Removed {Colors.BOLD}{count}{Colors.RESET}: {reason}")


def display_results(products):
    """Display final results with pixel formatting"""
    print_header(f"Final Results {Colors.GREEN}✓{Colors.RESET} {Colors.BOLD}{len(products)} Products{Colors.RESET}")
    
    for i, p in enumerate(products, 1):
        # Alternate colors for each product
        color = Colors.CYAN if i % 2 == 1 else Colors.MAGENTA
        
        print(f"{color}{PIXEL_FULL * 3}{Colors.RESET} [{Colors.BOLD}{i:03d}{Colors.RESET}] {Colors.BOLD}{p['title'][:55]}{Colors.RESET}")
        for name, text in (
            ('price', f"{Colors.GREEN}💰 Price:{Colors.RESET}"),
            ('rating', f"{Colors.YELLOW}⭐ Rating:{Colors.RESET}"),
            ('asin', f"{Colors.BLUE}📦 ASIN:{Colors.RESET}") if 'asin' in p else ('url', f"{Colors.BLUE}🔗 Link:{Colors.RESET}"),
        ):
            if p[name] != 'N/A':
                print(f"     {text} {Colors.BOLD}{p[name]}{Colors.RESET}")
        print()


def scrape_amazon_interactive(amazon):
    """Amazon search, driven by the menus. Returns the products and the search term"""
    amazon_site = display_sites_menu(amazon.AMAZON_SITES)
    search_term = get_search_term()
    max_results, collect_all_pages, target_page, start_page, choice = get_collection_mode()
    
    print(f"\n{Colors.BLUE}🚀 Starting scrape...{Colors.RESET}\n")
    scraper = amazon.AmazonScraperSelenium(amazon_site=amazon_site)
    try:
        products = scraper.scrape_amazon(
            search_query=search_term,
            max_results=max_results,
            collect_all_pages=collect_all_pages,
            target_page=target_page if choice in ['2', '3', '4'] else None,
            start_page=start_page
        )
    finally:
        scraper.close()
    return products, search_term


def run_menus() -> int:
    """All the menus, one after the other. Returns the exit code of the command"""
    logging.getLogger(__package__).setLevel(logging.INFO)  # says what happens, page by page
    url = get_source()
    if url:
        pages = get_page_count()
        print(f"\n{Colors.BLUE}🚀 Starting scrape...{Colors.RESET}\n")
        scraper = ListScraper()
        products, search_term, output = scraper.scrape(url, max_pages=pages), "", "results.csv"
        if not products:
            print(f"{Colors.RED}✗ {scraper.ending}{Colors.RESET}")
            return 1
    else:
        try:
            from . import amazon  # needs Selenium, which the other sites do without
        except ImportError:
            print(f"{Colors.RED}✗ The Amazon search needs three more packages:{Colors.RESET} "
                  "python -m pip install selenium webdriver-manager parsel")
            return 1
        (products, search_term), output = scrape_amazon_interactive(amazon), "amazon_results.csv"
        if not products:
            print(f"{Colors.RED}✗ No products found{Colors.RESET}")
            return 1
    print(f"\n{Colors.GREEN}✓ Collected {Colors.BOLD}{len(products)}{Colors.RESET}{Colors.GREEN} items{Colors.RESET}\n")
    
    products = apply_filters(products, get_filtering_options(search_term), print_removed)
    if not products:
        print(f"{Colors.YELLOW}⚠ No products remaining after filtering{Colors.RESET}")
        return 1
    display_results(products)
    if not save_csv(products, output):
        return 1
    print(f"{Colors.GREEN}✓ {len(products)} items saved to:{Colors.RESET} {Colors.BOLD}{output}{Colors.RESET}\n")
    return 0
