"""
Reads prices, currencies and ratings, whatever the way a country writes them.
"""

import re
from collections import Counter
from urllib.parse import urlsplit

_LETTER = r"[^\W\d_]"

# Signs of the currencies, which may touch anything
_SIGNS = {
    "€": "EUR", "£": "GBP", "¥": "JPY", "￥": "JPY", "円": "JPY", "元": "CNY", "₩": "KRW", "원": "KRW", "₹": "INR", "₺": "TRY",
    "₽": "RUB", "₴": "UAH", "₪": "ILS", "₫": "VND", "฿": "THB", "₦": "NGN", "₱": "PHP", "₸": "KZT", "₾": "GEL", "₼": "AZN",
    "֏": "AMD", "₡": "CRC", "₵": "GHS", "৳": "BDT", "₲": "PYG", "₮": "MNT", "៛": "KHR", "₭": "LAK", "﷼": "IRR", "₨": "INR",
    "$": "USD",
}
# Their names, which only count when they stand alone: "16 Go DDR5" and "144 Hz"
# are not prices
_NAMES = {
    "US$": "USD", "CA$": "CAD", "C$": "CAD", "CDN$": "CAD", "A$": "AUD", "AU$": "AUD", "NZ$": "NZD", "HK$": "HKD", "S$": "SGD",
    "NT$": "TWD", "R$": "BRL", "MX$": "MXN", "AR$": "ARS", "$U": "UYU", "S/": "PEN", "Bs": "BOB", "Gs": "PYG", "GH₵": "GHS",
    "euro": "EUR", "euros": "EUR", "Euro": "EUR", "Euros": "EUR", "EURO": "EUR", "ευρώ": "EUR", "RMB": "CNY", "NTD": "TWD",
    "Rs": "INR", "RS": "INR", "Tk": "BDT", "Rp": "IDR", "RM": "MYR", "đ": "VND", "VNĐ": "VND", "บาท": "THB",
    "DT": "TND", "Dt": "TND", "dt": "TND", "dinar": "TND", "dinars": "TND", "Dinars": "TND", "Dinar": "TND", "DA": "DZD",
    "DH": "MAD", "DHS": "MAD", "Dh": "MAD", "Dhs": "MAD", "dh": "MAD", "dhs": "MAD", "LE": "EGP", "TL": "TRY", "ש\"ח": "ILS",
    "جنيه": "EGP", "ريال": "SAR", "درهم": "MAD", "دينار": "TND", "تومان": "IRT", "ریال": "IRR",
    "руб": "RUB", "Руб": "RUB", "р.": "RUB", "грн": "UAH", "тг": "KZT", "тенге": "KZT", "сум": "UZS", "so'm": "UZS",
    "лв": "BGN", "ден": "MKD", "дин": "RSD", "din": "RSD", "lei": "RON", "Lei": "RON", "LEI": "RON", "zł": "PLN", "zl": "PLN",
    "Kč": "CZK", "kr": "SEK", "Kr": "SEK", "KR": "SEK", "SFr": "CHF", "CFA": "XOF", "FCFA": "XOF", "KSh": "KES", "Ksh": "KES",
    "TSh": "TZS", "USh": "UGX", "Br": "BYN",
}
_NAMES.update((code, code) for code in (
    "EUR USD GBP JPY CNY KRW INR TND DZD MAD EGP SAR AED QAR KWD OMR BHD JOD IQD LYD LBP IRR ILS TRY RUB UAH BYN KZT UZS GEL AZN "
    "AMD BGN MKD RSD BAM RON PLN CZK HUF SEK NOK DKK ISK CHF CAD AUD NZD HKD SGD TWD BRL MXN ARS CLP COP PEN UYU PYG BOB CRC DOP GTQ "
    "NGN GHS KES TZS UGX XOF XAF ETB ZAR MUR PKR LKR NPR BDT VND THB IDR MYR PHP MNT KHR LAK").split())
# In Arabic: the first letter of the name and that of the country, "د.ت"
_ARABIC = {"دت": "TND", "دج": "DZD", "دم": "MAD", "دإ": "AED", "دا": "JOD", "دأ": "JOD", "دك": "KWD", "دب": "BHD", "دع": "IQD",
           "دل": "LYD", "رس": "SAR", "رق": "QAR", "رع": "OMR", "جم": "EGP", "لل": "LBP", "لس": "SYP"}


def _any_of(words) -> str:
    return "|".join(re.escape(word) for word in sorted(words, key=len, reverse=True))


# These are also ordinary words: "15 AMD Ryzen 7", "3 PEN SET", "LE 12 JUIN". They only count at the end of a phrase.
_WORDS_TOO = frozenset("AMD GEL PEN BAM COP TRY LE din Br Bs S/".split())
_ENDS = rf"(?!\s*(?!(?:TTC|HT|TVAC|ttc|incl|per|par|al|le|la)\b){_LETTER}{{2}})"

CURRENCY = (
    rf"(?:(?<!{_LETTER})(?:{_any_of(set(_NAMES) - _WORDS_TOO)}|{'|'.join(rf'{one}[.]?[ ]?{two}' for one, two in _ARABIC)}"
    rf"|(?:(?<=\d)|(?<=\d\s))(?:{_any_of(_WORDS_TOO)})(?!{_LETTER}){_ENDS}"
    rf"|(?:{_any_of(_WORDS_TOO)})(?=\s?\d[\d\s.,']*(?![\d\s.,']){_ENDS}))(?!{_LETTER})[.]?"
    rf"|[{''.join(_SIGNS)}]"
    # Only with thousands or cents: "Ryzen R5 5600" and "HDMI 6 Ft" are not prices
    rf"|(?<!{_LETTER})R(?=\s?\d{{1,3}}(?:[ ,\u00a0]\d{{3}})+(?:[.,]\d\d)?(?!\w)|\s?\d+[.,]\d\d(?!\w))"
    rf"|(?<=\d[ .\u00a0\u202f]\d\d\d\s)Ft(?!{_LETTER})|(?<=\d[ .\u00a0\u202f]\d\d\d)Ft(?!{_LETTER}))"
)
# 1 299,99 / 1,299.99 / 1.299,99 / 1'299 / 1,23,456 / 1299.99 / 29,9
_SPACE = r"[ \u00a0\u2009\u202f.,'’٬，]"
NUMBER = (
    rf"(?<!\d)(?!0\d)(?:\d{{1,3}}(?:{_SPACE}\d{{3}})+(?:[.,٫]\d{{1,3}})?"
    r"|\d{1,2}(?:,\d{2})+,\d{3}(?:\.\d{1,2})?"
    r"|\d+(?:[.,٫]\d{1,3})?)(?!\d)"
)
# Words that multiply: 3,480万円 is 34 800 000 yens, ₹45 Lac is 4 500 000 rupees
_TIMES = {"万": 1e4, "만": 1e4, "億": 1e8, "亿": 1e8, "억": 1e8, "lac": 1e5, "lakh": 1e5, "cr": 1e7, "crore": 1e7}
_MANY = r"(?:\s?(?:[万만億亿억]|(?:[Ll]a(?:c|kh)|[Cc]r(?:ore)?)s?(?![^\W\d_])))"
_MILLIONS = r"(?![KMBkm]\b|\s?(?:%|bn\b|million|milliard|billion|trillion))"  # "$80M" is not a price tag
# 699,- and 1.990.- say that there are no cents. A mere "1.-" numbers a paragraph.
_NO_CENTS = rf"(?:(?<!\d)\d{{1,3}}(?:{_SPACE}\d{{3}})+[.,]|(?<!\d)\d+,|(?<!\d)\d{{3,}}\.)\s?(?:--|[-–—])(?![\w-])"
_WORDS = re.compile(r"[^\W\d_]+")
_CURRENCY_WORDS = frozenset(word for name in (*_NAMES, *_ARABIC, *(name[0] for name in _ARABIC), "R", "Ft")
                            if not set(name) & set(_SIGNS) for word in _WORDS.findall(name)[:1])


class _Price:
    """
    The pattern of a price, only tried on the texts that have a number and the
    name of a currency: a page has thousands of them
    """

    _pattern = re.compile(
        rf"{CURRENCY}\s*{NUMBER}{_MANY}?{_MILLIONS}|{NUMBER}\s*[€$£]\s?\d\d(?![\d.,])|{NUMBER}{_MANY}?\s*{CURRENCY}|{_NO_CENTS}")
    _signs = re.compile(rf"[{''.join(_SIGNS)}]|\d[.,]\s?[-–—]")

    def _may_be_in(self, text: str) -> bool:
        return bool(self._signs.search(text)) or not _CURRENCY_WORDS.isdisjoint(_WORDS.findall(text))

    def search(self, text: str):
        return self._pattern.search(text) if self._may_be_in(text) else None

    def fullmatch(self, text: str):
        return self._pattern.fullmatch(text) if self._may_be_in(text) else None

    def finditer(self, text: str):
        return self._pattern.finditer(text) if self._may_be_in(text) else iter(())


PRICE = _Price()
FREE = re.compile(  # what is written instead of a price
    r"\W*(?:free(?: to play)?|gratuit|gratis|kostenlos|umsonst|grátis|gratuito|gratuita|zdarma|darmowe|za darmo|ingyenes|δωρεάν|ücretsiz|"
    r"бесплатно|безкоштовно|مجاني|مجانا|رایگان|חינם|無料|免费|免費|무료|ฟรี|miễn phí)\W*", re.I)
_CENTS_LAST = re.compile(r"(\d)\s*[€$£]\s?(\d\d)$")  # 399€95

# "4.3 out of 5", and "8.6/10", which needs its decimals: "5/10" is more often a date or a page
_OUT_OF = r"\s*(?:/|sur|hors de|out of|of|von|su|de|di|van(?: de)?|av|af|z|ze|din|из|з|από|στα|trên|من(?: أصل)?)\s*"
RATING = re.compile(
    rf"(?<![\d.,/])(?:([0-5](?:[.,]\d+)?){_OUT_OF}5(?:[.,]0)?|(\d[.,]\d+|10[.,]0){_OUT_OF}10(?:[.,]0)?)(?![.,/]?\d)", re.I)

_NUMBER = re.compile(NUMBER)
_CURRENCY = re.compile(CURRENCY)
_MULTIPLIED = re.compile(rf"{NUMBER}({_MANY})")
# Only their decimals can be three: "1 299,000 DT" is 1299, not 1299000
_THREE_DECIMALS = frozenset("TND KWD BHD OMR JOD LYD IQD".split())
# As ordinary figures and signs: those of Arabic, Persian, Hindi, Bengali, Thai, and the wide ones of Asia
_PLAIN = {ord(first) + i: str(i) for first in "٠۰०০๐０" for i in range(10)}
_PLAIN.update({ord("٬"): ",", ord("，"): ",", ord("٫"): ".", ord("．"): ".", ord("\u2009"): " ", ord("\u200f"): None, ord("\u200e"): None})


def plain_figures(text: str) -> str:
    return text if text.isascii() else text.translate(_PLAIN)


def _read_number(text: str) -> tuple:
    """
    Reads the number of a price

    Returns its value, whether it was written with decimals (None when nobody
    can tell), and in that last case the value it has without decimals:
    "1,800 DT" is 1.8 dinars in some shops, and 1800 on other sites.
    """
    text = plain_figures(text)
    price = PRICE.search(text)
    match = _NUMBER.search(_CENTS_LAST.sub(r"\1.\2", price.group()) if price else text)
    if not match:
        return None, None, None

    times = _MULTIPLIED.search(price.group()) if price else None
    if times:
        word = times.group(1).strip().lower()
        times = _TIMES.get(word) or _TIMES[word.rstrip("s")]
        value, decimals, _ = _read_number(match.group())
        return round(value * times, 2), decimals, None

    number = match.group()
    digits = re.sub(r"\D", "", number)
    separators = re.findall(r"\D", number)
    if not separators:
        return float(digits), False, None

    last = separators[-1]
    tail = len(number) - number.rfind(last) - 1
    whole, decimal = float(digits), float(f"{digits[:-tail]}.{digits[-tail:]}")
    if tail != 3:
        return decimal, True, None
    if last not in ".," or separators.count(last) > 1:
        return whole, False, None  # 1 299 or 1,250,000
    if len(separators) > 1 or number.startswith("0"):
        return decimal, True, None  # 1 299,000: two kinds of separators, the last is the decimal one
    sign = _CURRENCY.search(text)
    if sign and _code(sign.group()) in _THREE_DECIMALS:
        return decimal, None, whole
    return whole, False, None


def extract_price_value(price_str: str) -> float:
    """Extract numeric price from price string"""
    if FREE.fullmatch(price_str or ""):
        return 0.0
    value = _read_number(price_str or "")[0]
    return float("inf") if value is None else value  # infinity if can't parse


def price_values(texts: list, hints: list) -> list:
    """
    Values of the prices of one list, read together

    A price that nobody could read alone is settled by the value written for
    machines next to it (the hint), or else by the other prices of the list: a
    site always writes them the same way.
    """
    readings = [_read_number(text or "") for text in texts]
    styles = {decimals for _, decimals, _ in readings}
    no_decimals = False in styles and True not in styles
    values = []
    for text, (value, _, other), hint in zip(texts, readings, hints):
        if other is not None and (hint == other or (no_decimals and hint != value)):
            value = other
        values.append(0.0 if FREE.fullmatch(text or "") else value)
    return values


# ----------------------------------------------------------------- currencies

# What each country pays with, and so what the signs shared by several of them mean there
_COUNTRIES = {country: code for code, countries in {
    "EUR": "fr de es it pt nl be at ie fi gr lu ee lv lt sk si mt cy hr mc eu", "GBP": "uk gb", "USD": "us ec sv pa", "CHF": "ch li",
    "SEK": "se", "NOK": "no", "DKK": "dk", "ISK": "is", "PLN": "pl", "CZK": "cz", "HUF": "hu", "RON": "ro", "BGN": "bg", "RSD": "rs",
    "BAM": "ba", "MKD": "mk", "UAH": "ua", "BYN": "by", "RUB": "ru", "KZT": "kz", "UZS": "uz", "GEL": "ge",
    "AZN": "az", "AMD": "am", "TRY": "tr", "ILS": "il", "TND": "tn", "DZD": "dz", "MAD": "ma", "EGP": "eg", "LYD": "ly", "SAR": "sa",
    "AED": "ae", "QAR": "qa", "KWD": "kw", "OMR": "om", "BHD": "bh", "JOD": "jo", "IQD": "iq", "LBP": "lb", "IRT": "ir", "INR": "in",
    "PKR": "pk", "BDT": "bd", "LKR": "lk", "NPR": "np", "CNY": "cn", "TWD": "tw", "HKD": "hk", "JPY": "jp", "KRW": "kr", "SGD": "sg",
    "MYR": "my", "IDR": "id", "THB": "th", "VND": "vn", "PHP": "ph", "KHR": "kh", "LAK": "la", "MNT": "mn", "AUD": "au", "NZD": "nz",
    "CAD": "ca", "MXN": "mx", "BRL": "br", "ARS": "ar", "CLP": "cl", "COP": "co", "PEN": "pe", "UYU": "uy", "PYG": "py", "BOB": "bo",
    "CRC": "cr", "GTQ": "gt", "DOP": "do", "NGN": "ng", "GHS": "gh", "KES": "ke", "TZS": "tz", "UGX": "ug", "ZAR": "za", "ETB": "et",
    "MUR": "mu", "XOF": "sn ci ml bf bj tg ne", "XAF": "cm ga cg td cf gq",
}.items() for country in countries.split()}
_FAMILIES = [frozenset(codes.split()) for codes in (
    "USD CAD AUD NZD MXN ARS CLP COP UYU HKD SGD TWD", "SEK NOK DKK ISK", "JPY CNY TWD HKD", "GBP EGP LBP", "INR PKR LKR NPR MUR",
    "MAD AED", "TND DZD KWD BHD JOD IQD LYD", "SAR QAR OMR", "XOF XAF", "BYN ETB", "RUB BYN")]
_CLEAR = frozenset(_NAMES) - frozenset(
    "kr Kr KR Rs RS DH DHS Dh Dhs dh dhs dinar dinars Dinar Dinars CFA FCFA Br руб Руб р. درهم دينار ريال".split())
# Endings that say nothing of a country, though they are those of one
_WORLDWIDE = frozenset("co ai tv me gg fm to cc ws sh so la vc ly ag am st gl im".split())
_LANGUAGES = {"sv": "se", "nb": "no", "nn": "no", "no": "no", "da": "dk", "is": "is", "ja": "jp", "zh": "cn", "ko": "kr", "hu": "hu",
              "cs": "cz", "pl": "pl", "th": "th", "vi": "vn", "uk": "ua", "he": "il", "tr": "tr"}


def _code(sign: str) -> str:
    """The three letters of a currency, from the way it is written"""
    sign = sign.strip()
    bare = re.sub(r"[.\s]", "", sign)
    return (_SIGNS.get(sign) or _NAMES.get(sign) or _NAMES.get(sign.rstrip(".")) or _ARABIC.get(bare)
            or {"R": "ZAR", "Ft": "HUF"}.get(bare))


def country_of(url: str, language: str = "") -> str:
    """The country of a site, in two letters, from the end of its name or from the language of its page ("sv-SE")"""
    ending = (urlsplit(url).hostname or "").rpartition(".")[2]
    if ending in _COUNTRIES and ending not in _WORLDWIDE:
        return ending
    language, _, region = (language or "").lower().replace("_", "-").partition("-")
    region = region.rpartition("-")[2]
    return region if region in _COUNTRIES else _LANGUAGES.get(language)


def currency_of(price: str, country: str = None, usual: str = None) -> str:
    """
    The currency of a price, in three letters, or None

    Args:
        price: As it is written
        country: Where the site is, in two letters: "$" is not the same everywhere
        usual: The currency that the page announces to machines
    """
    local = _COUNTRIES.get(country)
    match = _CURRENCY.search(price or "")
    if not match:
        return usual or local
    code = _code(match.group())
    if match.group().strip().rstrip(".") in _CLEAR or usual == code:
        return code
    family = next((family for family in _FAMILIES if code in family and (usual in family or local in family)), ())
    return next((one for one in (usual, local) if one in family), code)


def announced_currency(root) -> str:
    """The currency that a page announces to machines, or None"""
    found = Counter(root.xpath("//*[@itemprop='priceCurrency']/@content | //meta[contains(@property, 'price:currency')]/@content"))
    for script in root.iter("script"):
        if script.text and "urrency" in script.text:
            found.update(re.findall(
                r"(?:priceCurrency|currency(?:Code|_code|Iso)?)[\\\"']{1,4}\s*:\s*[\\\"']{1,4}([A-Z]{3})\b", script.text))
    return next((code for code, _ in found.most_common() if _NAMES.get(code) == code), None)


# -------------------------------------------------------------------- ratings

def rating_in(match) -> str:
    """What a match of RATING says, always out of 5: "8.6/10" gives "4.3" """
    if match.group(1):
        return match.group(1).replace(",", ".")
    return halved(match.group(2))


def halved(rating: str) -> str:
    """A rating out of 10, out of 5"""
    return f"{float(rating.replace(',', '.')) / 2:.2f}".rstrip("0").rstrip(".")


def parse_rating(rating_text: str) -> str:
    """Extract the rating from a text, always with a decimal point

    Ex: "4.3 out of 5 stars", "4,3 sur 5 étoiles", "5つ星のうち4.3" -> "4.3"
    """
    numbers = re.findall(r"\d+(?:[.,]\d+)?", rating_text or "")
    if not numbers:
        return "N/A"
    # Japanese puts the maximum first
    value = numbers[-1] if "つ星のうち" in rating_text else numbers[0]
    return value.replace(",", ".")
