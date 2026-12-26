"""
Finds its way in a site: the next page of a list, the search box, the links that lead
to a list, and the addresses where the scripts of a page get what they show.
"""

import html
import json
import re
from collections import Counter, defaultdict
from urllib.parse import parse_qsl, quote_plus, urldefrag, urlencode, urljoin, urlsplit, urlunsplit

from lxml import etree

from .filters import plain_words
from .items import words_in

NEXT_TEXT = re.compile(
    r"^\W*(?:(?:go to )?(?:the )?next(?: page)?|(?:aller à la )?page suivante|suivante?s?|siguiente(?: página)?|"
    r"(?:zur )?nächste(?: seite)?|weiter|(?:pagina )?successiv[ao]|avanti|próxim[ao](?: página)?|volgende(?: pagina)?|"
    r"następna(?: strona)?|nästa|older(?: posts| entries| articles)?|articles plus anciens|entradas antiguas|"
    r"الصفحة التالية|التالي)\W*$", re.I)
_ARROW = re.compile(r"^\s*(?:›|→|❯|>|»|chevron_right|navigate_next|keyboard_arrow_right)\s*$")
MORE_TEXT = re.compile(
    r"^\W*(?:(?:load|show|see|view|display) (?:\w+ ){0,2}more(?: \w+){0,3}|more(?: results| items| products)?|"
    r"(?:voir|afficher|charger|montrer) (?:\w+ ){0,2}(?:plus|suite|suivants?)(?: d\W?e?s? ?\w+){0,3}|plus de \w+|"
    r"(?:ver|mostrar|cargar) más(?: \w+){0,2}|mehr (?:anzeigen|laden)|(?:mostra|carica) altr[io](?: \w+)?|"
    r"(?:ver|carregar|mostrar) mais(?: \w+)?|(?:عرض|تحميل) المزيد|المزيد)\W*(?:\(\d+\))?\W*$", re.I)

_PAGE_WORDS = frozenset("pagination pager paginator paging paginate pages page".split())
_PAGER_WORDS = _PAGE_WORDS - {"page"}
_MENU_WORDS = frozenset("nav navbar navigation menu megamenu header footer sidebar".split())
_CURRENT_WORDS = frozenset("active current selected".split())
_SLIDING_WORDS = frozenset("carousel slider swiper slick slide splide gallery".split())
_SEARCH_NAMES = frozenset(
    "q s query search keyword keywords k term terms text w recherche rechercher mot motcle search_query searchterm "
    "search_term searchtext busca buscar suche suchbegriff cerca".split())
_SEARCH_IN_SCRIPT = re.compile(
    r"""["'`]((?:https?:)?\\?/[^"'`\s<>{}$]*[?&](?:q|s|k|query|search|keywords?|term|text|search_query)=)["'`$]""")
_SEARCH_PAGE = re.compile(r"""["']?[sS]earch_?(?:[uU]rl|[pP]ath|[pP]age|[aA]ction)["']?\s*[:=]\s*["'](/[\w\\/.-]+)["']""")
_SEARCH_LABEL = re.compile(r"search|recherch|cherch|busca|busque|such|cerca|procur|zoek|szukaj|ابحث|بحث", re.I)


def base_of(root, url: str) -> str:
    """The address that the relative links of a page start from"""
    node = None if root is None else root.find(".//base[@href]")
    return url if node is None else urljoin(url, node.get("href").strip())


def _words(node) -> set:
    return set(re.findall(r"[a-z]+", (node.get("class") or "").lower()))


def _host(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def same_site(one: str, other: str) -> bool:
    one, other = _host(one), _host(other)
    return bool(one) and (one == other or one.endswith("." + other) or other.endswith("." + one))


def domain_of(url: str) -> str:
    """https://shop.example.co.uk/a -> example.co.uk"""
    parts = _host(url).split(".")
    is_shared = len(parts) > 2 and parts[-2] in ("co", "com", "org", "net", "gov", "gob", "gouv", "edu", "ac", "or", "ne")
    return ".".join(parts[-3 if is_shared else -2:])


def _label(node) -> str:
    return " ".join("".join(node.itertext()).split())


def _is_disabled(node) -> bool:
    parent = node.getparent()
    return any(n is not None and (n.get("aria-disabled") == "true" or n.get("disabled") is not None
                                  or "disabled" in _words(n)) for n in (node, parent))


def _next_number(root, url: str) -> list:
    """The links to the page number that follows the current one"""
    numbered = defaultdict(dict)  # block that holds the page numbers -> {number: link}
    for a in root.iter("a"):
        text = _label(a)
        if a.get("href") and text.isdigit() and len(text) < 5:
            block = a.getparent()
            while block is not None and block.tag in ("li", "span", "b", "strong", "p", "td"):
                block = block.getparent()
            if block is not None:
                numbered[block].setdefault(int(text), a)

    found = []
    for block, links in numbered.items():
        current = None
        for node in block.iter("*"):
            text = _label(node) if len(node) < 3 else ""
            marked = node.get("aria-current") in ("page", "true") or _words(node) & _CURRENT_WORDS
            alone = not len(node) and node.tag != "a" and not any(True for _ in node.iterancestors("a"))
            if text.isdigit() and len(text) < 5 and (marked or alone and current is None):
                current = int(text)
                if marked:
                    break
        if current is None:
            # Not said on the page: maybe in the address, else this is the first one
            pages = [v for k, v in parse_qsl(urlsplit(url).query) if k.lower() in ("page", "p", "pg", "paged")]
            pages += re.findall(r"/page[/-]?(\d+)", urlsplit(url).path)
            current = int(pages[0]) if pages and pages[0].isdigit() else 1
        link = links.get(current + 1)
        around = [block, *list(block.iterancestors())[:2]]
        if link is not None and (str(current + 1) in link.get("href") or any(_words(n) & _PAGE_WORDS for n in around)):
            found.append(link)
    return found


_TOTAL = re.compile(r"(?:\b(?:of|sur|de|von|di|van|/)\s*)(\d{1,3}(?:[.,\s]\d{3})+|\d+)\s*(?:results?|résultats?|products?|produits?|"
                    r"articles?|items?|annonces?|ads|resultados?|productos?|produtos?|ergebnisse\w*|artikel\w*|risultati|prodotti)\b", re.I)


def _visible_text(root) -> str:
    return " ".join(" ".join(root.xpath("//body//text()[not(parent::script or parent::style)]")).split())


def says_complete(root, count: int) -> bool:
    """True if the page says that it shows everything: "18 products", "1-18 of 18" """
    text = _visible_text(root)
    total = re.search(
        r"(?:\b\d+\s*[-–—]\s*)?\b(\d+)\s*(?:sur|of|de|von|di|van|/)\s*(\d+)\b(?!\s*(?:stars|étoiles|5))"
        r"\s*(?:results?|résultats?|products?|produits?|articles?|items?|annonces?|ads|resultados?|productos?)", text, re.I)
    if total:
        return total.group(1) == total.group(2) == str(count)
    return bool(re.search(
        rf"(?<![\d.,])\b{count}\s+(?:results?|résultats?|products?|produits?|annonces?|items|resultados|productos)\b"
        rf"|\b(?:all|les) {count} (?:results|résultats)", text, re.I))


def find_next_page(root, url: str, visited=()) -> str:
    """
    Returns the address of the next page of the list, or None

    Args:
        root: Page, from parse_html
        url: Address of the page
        visited: Addresses already read, never returned again
    """
    if root is None:
        return None
    said, shown, arrows, more = [], [], [], []
    for node in root.iter("link", "a"):
        if not node.get("href"):
            continue
        if "next" in (node.get("rel") or "").lower().split():
            said.append(node)
        elif node.tag == "a" and not _is_disabled(node):
            text = _label(node)
            labels = [text, node.get("aria-label") or "", node.get("title") or ""]
            if any(NEXT_TEXT.match(label) for label in labels if len(label) < 40):
                shown.append(node)
            elif "next" in _words(node) | _words(node.getparent()):
                if not any(_words(n) & _SLIDING_WORDS for n in (node, *list(node.iterancestors())[:4])):
                    shown.append(node)
            elif _ARROW.match(text):
                arrows.append(node)
            elif len(text) < 40 and MORE_TEXT.match(text):
                more.append(node)

    base = base_of(root, url)
    here = {urldefrag(address)[0] for address in (url, *visited)}
    page = urlsplit(url).path.rstrip("/")
    for form in root.iter("form"):  # a button that sends the number of the next page
        if (form.get("method") or "get").lower() == "get" and any(
                NEXT_TEXT.match(_label(node)[:60]) or MORE_TEXT.match(_label(node)[:60]) for node in form.iter("button")):
            values = [(node.get("name"), node.get("value") or "") for node in form.iter("input") if node.get("name")]
            target = f"{urljoin(base, form.get('action') or url).split('?')[0]}?{urlencode(values)}"
            if values and all((node.get("type") or "").lower() == "hidden" for node in form.iter("input") if node.get("name")):
                if target not in here and same_site(target, url):
                    return target
    for node in (*said, *shown, *_next_number(root, url), *arrows, *more):
        href = node.get("href").strip()
        if href.startswith("#") or href.lower().startswith(("javascript:", "mailto:", "tel:")):
            continue
        target = urldefrag(urljoin(base, href))[0]
        if node in more and not urlsplit(target).path.startswith(page):
            continue  # "see more" often leads somewhere else
        if target not in here and same_site(target, url):
            return target
    return None


# ---------------------------------------------------------- without any link to it

_PAGE_NAMES = frozenset("page p pg paged pagina seite sida pagenumber page_number pagenum pageno page_no currentpage page_id pageindex pn".split())
_START_NAMES = frozenset("offset start skip from first begin startindex start_index".split())
_PAGE_IN_SOURCE = re.compile(r"[?&;](page|p|pg|paged|pagina|seite|page_?n(?:o|um|umber)|current_?page)=\d", re.I)
_IN_PATH = re.compile(r"(?<=/)(page|pagina|seite|p)([/-]?)(\d+)(?=/|$|\.)", re.I)


def next_number(url: str, count: int, page: int = None) -> str:
    """
    The address that follows ?page=2, /page/2/ or ?offset=24, or None

    Args:
        url: Address of a page
        count: How many entries this page has
        page: Its number, if it is said somewhere: "/news/2" is then the second page
    """
    parts = urlsplit(url)
    query = parse_qsl(parts.query, keep_blank_values=True)
    for names, step in ((_PAGE_NAMES, 1), (_START_NAMES, count)):
        for i, (name, value) in enumerate(query):
            if name.lower() in names and value.isdigit() and step:
                query[i] = name, str(int(value) + step)
                return urlunsplit(parts._replace(query=urlencode(query)))
    found = _IN_PATH.search(parts.path) or page is not None and re.search(rf"(?<=/){page}(?=/?$)", parts.path)
    if found:
        number = re.search(r"\d+$", found.group())
        path = f"{parts.path[:found.start() + number.start()]}{int(number.group()) + 1}{parts.path[found.end():]}"
        return urlunsplit(parts._replace(path=path))
    return None


def usual_second_pages(root, url: str) -> list:
    """Where the second page of most sites is, when this one does not say it: the most likely addresses first"""
    parts, found = urlsplit(url), []
    source = "" if root is None else etree.tostring(root, encoding="unicode")
    if "/wp-content/" in source and not parts.query:
        found.append(urlunsplit(parts._replace(path=parts.path.rstrip("/") + "/page/2/")))
    names = [name for name, _ in Counter(_PAGE_IN_SOURCE.findall(source)).most_common(1)]
    names += ["p"] if re.search(r"Magento_|/static/version\d", source) else []
    return found + [urlunsplit(parts._replace(query="&".join(filter(None, (parts.query, f"{name}=2")))))
                    for name in dict.fromkeys((*names, "page", "p", "pg"))]


def says_more(root, count: int) -> bool:
    """True if a page says that its list goes on: "24 of 300 products", a button that shows more, the numbers of the pages"""
    if root is None:
        return False
    if any(int(re.sub(r"\D", "", total)) > count for total in _TOTAL.findall(_visible_text(root))):
        return True
    for node in root.iter("button", "a", "div", "span", "ul", "ol"):
        words = _words(node)
        if words & _PAGER_WORDS and re.match(r"\D{0,20}1\s+2\b", _label(node)[:200]) or {"infinite", "scroll"} <= words:
            return True
        if ((node.tag in ("button", "a") or node.get("role") == "button" or {"load", "more"} <= words)
                and MORE_TEXT.match(_label(node)[:60]) and node.get("aria-expanded") is None and node.get("aria-haspopup") is None
                and not any(a.tag in ("nav", "header", "footer") or _words(a) & _MENU_WORDS for a in (node, *node.iterancestors()))):
            return True
    return False


def find_refresh(root, url: str) -> str:
    """The address that a page sends to by itself, almost at once, or None"""
    if root is None:
        return None
    for node in root.iter("meta"):
        if (node.get("http-equiv") or "").lower() == "refresh":
            found = re.match(r"\s*(\d+)\s*[;,]\s*url\s*=\s*['\"]?([^'\"]+)", node.get("content") or "", re.I)
            if found and int(found.group(1)) <= 5:
                target = urldefrag(urljoin(base_of(root, url), found.group(2).strip()))[0]
                return target if target.startswith("http") and target != url else None
    return None


# ----------------------------------------------------------------- search box

def _announced_search(root) -> str:
    """Address of the search page as the site publishes it, with {...} for the words"""
    found = []

    def visit(data):
        if isinstance(data, list):
            for entry in data:
                visit(entry)
        elif isinstance(data, dict):
            if data.get("@type") == "SearchAction":
                target = data.get("target")
                target = target[0] if isinstance(target, list) and target else target
                target = target.get("urlTemplate") if isinstance(target, dict) else target
                if isinstance(target, str) and "{" in target:
                    found.append(target)
            for value in data.values():
                visit(value)

    for script in root.iter("script"):
        if script.get("type") == "application/ld+json" and script.text and "SearchAction" in script.text:
            try:
                visit(json.loads(script.text, strict=False))
            except ValueError:
                pass
    return found[0] if found else None


def _best_search_form(root, method: str = "get") -> tuple:
    """The search form of the page and the field for the words, or None"""
    best, best_points = None, 0
    for form in root.iter("form"):
        if (form.get("method") or "get").lower() != method:
            continue
        fields = [f for f in form.iter("input") if f.get("name")
                  and (f.get("type") or "text").lower() in ("text", "search")]
        if len(fields) != 1 or any((f.get("type") or "").lower() == "password" for f in form.iter("input")):
            continue  # an advanced form, or a login
        field = fields[0]
        hints = " ".join(node.get(name) or "" for node in (form, field)
                         for name in ("role", "class", "id", "action", "placeholder", "aria-label"))
        points = (3 * (field.get("type") == "search") + 3 * (field.get("name").lower() in _SEARCH_NAMES)
                  + 2 * bool(_SEARCH_LABEL.search(hints)))
        if points > best_points:
            best, best_points = (form, field), points
    return best if best_points >= 2 else None


def find_search_page(root, url: str, words: str) -> str:
    """Returns the address of the search results of the site for these words, or None"""
    if root is None:
        return None
    target = _announced_search(root)
    if target:
        target = urljoin(url, re.sub(r"\{[^}]*\}", quote_plus(words), html.unescape(target)))
        return target if same_site(target, url) else None
    found = _filled_form(root, url, words)
    if found:
        return f"{found[0]}?{urlencode(found[1])}"
    return _linked_search(root, url, words)


def find_search_form(root, url: str, words: str) -> tuple:
    """The same for the sites that wait for the words in the body of the request: (address, values), or None"""
    return None if root is None else _filled_form(root, url, words, "post")


def _filled_form(root, url: str, words: str, method: str = "get") -> tuple:
    found = _best_search_form(root, method)
    if not found:
        return None
    form, field = found
    values = []
    for node in form.iter("input", "select"):
        name, kind = node.get("name"), (node.get("type") or "").lower()
        if node is field:
            values.append((name, words))
        elif name and node.tag == "select":
            chosen = node.find(".//option[@selected]")
            chosen = node.find(".//option") if chosen is None else chosen
            values.append((name, "" if chosen is None else chosen.get("value") or ""))
        elif name and (kind == "hidden" or kind in ("radio", "checkbox") and node.get("checked") is not None):
            values.append((name, node.get("value") or ""))
    base = base_of(root, url) if form.get("action") else url
    target = urldefrag(urljoin(base, form.get("action") or ""))[0].split("?")[0]
    return (target, values) if same_site(target, url) else None


def _linked_search(root, url: str, words: str) -> str:
    """The results for other words, to which a page has links ("popular searches"), or that its scripts write"""
    base, found = base_of(root, url), Counter()
    for href in root.xpath("//a/@href"):
        if "?" in href and same_site(urljoin(base, href), url):
            parts = urlsplit(urljoin(base, href))
            name = next((name for name, value in parse_qsl(parts.query) if re.search(r"[^\W\d_]", value) and name.lower() in _SEARCH_NAMES
                         and (len(name) > 1 and name != "text" or name == "q" or _SEARCH_LABEL.search(parts.path))), None)
            if name:
                found[urlunsplit(parts._replace(query=f"{name}=", fragment=""))] += 1
    for text in root.xpath("//script[not(@src)]/text()"):
        for address in _SEARCH_IN_SCRIPT.findall(text) if len(text) < 200_000 else ():
            found[urljoin(url, address.replace("\\/", "/"))] += 1
    address = next((address for address, _ in found.most_common() if same_site(address, url)), None)
    return address and address + quote_plus(words)


def usual_searches(root, url: str, words: str) -> list:
    """Where the search may be when nothing says it: the software of a site often tells"""
    if root is None:
        return []
    source, home = etree.tostring(root, encoding="unicode")[:300_000], urljoin(url, "/")
    path = urlsplit(url).path
    language = re.match(r"/[a-z]{2}(?:[-_][A-Za-z]{2})?/", path)  # each language of a site often has its own search
    home = urljoin(home, language.group()) if language else home
    said = [urljoin(url, address.replace("\\/", "/")) + "?q=" for address in _SEARCH_PAGE.findall(source)]
    usual = [address for sign, address in (
        ("cdn.shopify.com", "search?type=product&q="), ("woocommerce", "?post_type=product&s="), ("/wp-content/", "?s="),
        ("Magento_", "catalogsearch/result/?q="), ("catalogsearch", "catalogsearch/result/?q="),
        ("prestashop", "index.php?controller=search&s="), ("catalog/view/", "index.php?route=product/search&search="))
        if sign in source]
    boxes = [node.get("name") for node in root.iter("input") if (node.get("type") or "").lower() == "search"
             or _SEARCH_LABEL.search(" ".join(node.get(name) or "" for name in ("placeholder", "aria-label", "id", "class")))]
    name = next((name for name in boxes if name and name.lower() in _SEARCH_NAMES), "q")
    if _SEARCH_LABEL.search(path):  # already in the search of the site
        usual.append(f"{path}?{name}=")
    if boxes or said or usual:
        usual.append(f"search?{name}=")
    addresses = dict.fromkeys(said + [urljoin(home, address) for address in usual])
    return [address + quote_plus(words) for address in addresses if same_site(address, url)]


def find_search_description(root, url: str) -> str:
    """The address of the file by which a site describes its search to browsers, or None"""
    for link in () if root is None else root.iter("link"):
        if "opensearchdescription" in (link.get("type") or "").lower() and link.get("href"):
            return urljoin(base_of(root, url), link.get("href").strip())
    return None


def read_search_description(body: bytes, url: str, words: str) -> str:
    """The address of the results for these words, from the content of this file"""
    try:
        root = etree.fromstring(body, etree.XMLParser(resolve_entities=False, no_network=True, recover=True))
    except etree.XMLSyntaxError:
        return None
    for node in () if root is None else root.iter("{*}Url"):
        template = node.get("template") or ""
        if "html" in (node.get("type") or "") and "{searchTerms}" in template and (node.get("method") or "get").lower() == "get":
            target = re.sub(r"\{[^}]*\}", "", template.replace("{searchTerms}", quote_plus(words)))
            target = urljoin(url, target)
            return target if same_site(target, url) else None
    return None


def words_asked(url: str) -> str:
    """What the address of a page searches for: "laptop" for /s?k=laptop&page=2, or an empty text"""
    names = _SEARCH_NAMES | {"_nkw", "kw", "st", "ntt", "keywordsearch", "field-keywords", "searchphrase", "querytext"}
    return next((" ".join(value.split()) for name, value in parse_qsl(urlsplit(url).query)
                 if name.lower() in names and re.search(r"[^\W\d_]{2}", value)), "")


# --------------------------------------------------------- the links to a list

# What sites call the page that shows all that they have
_ALL = frozenset(plain_words(
    "all products product shop store catalog catalogue browse listings listing ads classifieds offers deals sale jobs vacancies articles news blog "
    "collections categories produits boutique magasin annonces offres emplois promotions tout productos tienda anuncios ofertas empleos "
    "produkte shop angebote anzeigen sortiment stellen prodotti negozio annunci offerte produtos loja anuncios producten winkel aanbod "
    "advertenties produkter butik annoncer tuotteet kauppa ilmoitukset produkty sklep ogloszenia oferty produse magazin anunturi termekek "
    "hirdetesek urunler ilanlar товары каталог объявления товари оголошення منتجات المتجر اعلانات عروض 商品 製品 상품 สินค้า"))
_LANGUAGES = {"english": "en", "français": "fr", "francais": "fr", "deutsch": "de", "español": "es", "italiano": "it", "português": "pt",
              "nederlands": "nl", "العربية": "ar", "dansk": "da", "norsk": "no", "svenska": "sv", "suomi": "fi"}


def _links(root, url: str, visited=()):
    """The links to the other pages of a site, as (node, address)"""
    base, here = base_of(root, url), {urldefrag(address)[0].rstrip("/") for address in (url, *visited)}
    for node in root.iter("a"):
        try:
            target = urldefrag(urljoin(base, (node.get("href") or "").strip()))[0]
            if target.startswith("http") and target.rstrip("/") not in here and same_site(target, url):
                yield node, target
        except ValueError:  # an impossible address
            continue


def find_links(root, url: str, wanted=(), visited=()) -> list:
    """
    The links that most likely lead to a list, the best ones first

    Args:
        root: Page, from parse_html
        url: Address of the page
        wanted: What this list should be about, said in several ways: ("laptop", "pc portable").
                With nothing, any list of the site is right.
        visited: Addresses already read, never returned again
    """
    if root is None:
        return []
    found, wanted = {}, [set(plain_words(words)) for words in wanted]
    for node, target in _links(root, url, visited):
        path = urlsplit(target).path
        if words_in(path) & _NOT_LIST_WORDS - {"store", "stores"}:
            continue
        label = _label(node) or node.get("title") or node.get("aria-label") or " ".join(node.xpath(".//img/@alt"))
        texts = [set(plain_words(text[:200])) for text in (label, *path.split("/"))]
        # A longer text is rather the name of a product than that of a category
        texts = [text for text in texts if 0 < len(text) <= (max(map(len, wanted)) if wanted else 1) + 2]
        points = max((len(words) / len(text) for words in wanted for text in texts if words <= text), default=0) if wanted else max(
            (1 / len(text) for text in texts if text & _ALL), default=0)
        if points > found.get(target, 0):
            found[target] = points
    return sorted(found, key=lambda target: -found[target])


def find_language(root, url: str, languages: list) -> str:
    """The link of a page that leads to the same site in one of these languages, the first ones being the best, or None"""
    found = {}
    for node, target in _links(root, url) if root is not None else ():
        said = re.match(r"/([a-z]{2})(?:[-_][a-z]{2})?(?:/|$)", urlsplit(target).path, re.I)
        language = (node.get("hreflang") or node.get("lang") or said and said.group(1) or _LANGUAGES.get(_label(node).lower(), ""))[:2].lower()
        found.setdefault(language, target)
    return next((found[language] for language in languages if language in found), None)


# ------------------------------------------------ what the scripts of a page ask for

_CALL = re.compile(r"\bfetch\s*\(|\$\.(?:get|getJSON|ajax)\b|\bjQuery\.(?:get|ajax)|\baxios\b|XMLHttpRequest|\$http\b|\.load\s*\(")
_ASKED = re.compile(r"""(["'`])((?:https?:)?\\?/(?:(?!\1)[^\s<>\\]|\\/)+)\1(?:\s*\+\s*([\w.$]+))?(?:\s*,\s*(?:\{\s*params:\s*)?\{([^{}]{1,200})\})?""")
_PAIR = re.compile(r"""["']?([\w-]+)["']?\s*(?::\s*([^,]+))?(?:,|$)""")
_LIST_WORDS = frozenset(
    "api ajax json rest product products item items search list lists listing listings catalog catalogue category feed load more results "
    "page pages post posts article articles offer offers ads quotes jobs annonces produits recherche scroll infinite news events".split())
_NOT_LIST_WORDS = frozenset(
    "js css png jpg jpeg svg gif webp woff ico mp analytics analytic track tracking tracker log logs pixel metric metrics stats beacon collect "
    "login logout signin signup sign auth oauth account user users session cart basket panier checkout order wishlist wish favorite favorites "
    "favourites compare newsletter subscribe push cookie cookies consent captcha recaptcha notification notifications vote like comment "
    "comments review reviews recommendation recommendations recommended related suggest suggestions autocomplete banner banners menu store "
    "stores currency locale translations upload uploads admin delete remove add update click config settings help contact".split())
_MOST_WANTED = frozenset("products items listings search results articles posts quotes offers ads jobs annonces produits listing".split())
_MORE_WORDS = frozenset("more next load infinite scroll pagination sentinel".split())
_ASKS = re.compile(r"^(?:data-|hx-|up-|:)?[\w-]*(?:url|href|src|get|endpoint|source|remote|ajax|api|next|more|load)[\w-]*$")


def find_sources(root, url: str, count: int = 0) -> list:
    """
    The addresses that a page asks for by itself, to show its list or the rest of it

    Args:
        root: Page, from parse_html
        url: Address of the page
        count: How many entries it shows already: with some, only what comes after them is returned

    Returns:
        Addresses of the same site, the most likely ones first
    """
    if root is None:
        return []
    found = {}
    here = set(re.findall(r"[a-z]{4,}", urlsplit(url).path.lower()))

    def propose(address, points, numbered):
        address = urldefrag(urljoin(url, address))[0]
        words = words_in(re.sub(r"^https?://[^/]*", "", address))
        if (address == urldefrag(url)[0] or not same_site(address, url) or words & _NOT_LIST_WORDS or count and not numbered
                or not words & _LIST_WORDS and points < 5):
            return
        points += 2 * bool(words & _MOST_WANTED) + bool(words & {"api", "ajax", "json"}) + 2 * bool(words & here) + 2 * numbered
        found[address] = max(points, found.get(address, 0))

    for node in root.iter("*"):
        if node.tag == "script":
            text = node.text or ""
            if len(text) < 200_000 and _CALL.search(text):
                for _, address, added, pairs in _ASKED.findall(text):
                    filled = _fill(root, url, address.replace("\\/", "/"), added, pairs, count)
                    if filled:
                        propose(filled[0], 3, filled[1])
            continue
        for name, value in node.attrib.items():
            if (name not in ("href", "src", "action") and len(value) < 500 and re.match(r"(?:https?:)?//?[\w?]", value) and _ASKS.match(name)):
                is_more = _words(node) & _MORE_WORDS or MORE_TEXT.match(_label(node)[:60]) or "next" in name or "more" in name
                propose(value, 5 if is_more else 1, bool(is_more) or next_number(urljoin(url, value), 1) is not None)
    return sorted(found, key=lambda address: -found[address])


def _fill(root, url: str, address: str, added: str, pairs: str, count: int) -> tuple:
    """
    An address as a script completes it: `/products?page=${page}`, "/products?page=" + page, "/products", {page: page}

    Returns:
        (address, whether it has the number of a page or of an entry), or None when a part of it is not known
    """
    numbered = False

    def value_of(name, said=""):
        nonlocal numbered
        said = said.strip().strip("\"'`")
        words = words_in(name) | (words_in(said) if not said.isdigit() else set())
        if words & {"page", "paged", "pagina", "seite", "pg"}:
            numbered = True
            return "2" if count else "1"
        if words & {"offset", "start", "skip", "from", "begin"}:
            numbered = True
            known = root.xpath("//@data-offset | //@data-start | //@data-skip")
            return known[0] if count and known and known[0].isdigit() else str(count)
        if words & {"limit", "size", "per", "take", "rows", "length", "max"}:
            return said if said.isdigit() else "24"
        if words & {"q", "query", "search", "keyword", "keywords", "term"}:
            return next((value for key, value in parse_qsl(urlsplit(url).query) if key.lower() in _SEARCH_NAMES), None)
        if said and re.fullmatch(r"[\w-]+", said) and (said.isdigit() or said != name):
            return said
        known = set(root.xpath("//@*[name() = $name]", name="data-" + re.sub(r"(?<=[a-z])(?=[A-Z])", "-", name).lower()))
        return known.pop() if len(known) == 1 else None

    holes = {hole: value_of(hole) for hole in re.findall(r"\$\{([^{}]*)\}", address)}
    if None in holes.values():
        return None
    address = re.sub(r"\$\{([^{}]*)\}", lambda hole: quote_plus(holes[hole.group(1)]), address)
    if added:
        name = re.search(r"[?&]([\w-]+)=$", address)
        value = value_of(name.group(1) if name else added, added)
        if value is None:
            return None
        address += quote_plus(value)
    values = [(name, value_of(name, said)) for name, said in _PAIR.findall(pairs.strip())] if "?" not in address else []
    values = [(name, value) for name, value in values if value is not None]
    return address + (f"?{urlencode(values)}" if values else ""), numbered
