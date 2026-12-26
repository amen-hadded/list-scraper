"""
What the texts of an entry say of it: its brand, its memory, its surface, its year...

The window makes a filter of each feature that enough entries have. A feature is written
in the same way whatever the site ("16 Go", "16GB" and "16 ГБ" are all "16 GB"), so that
several sites can be compared. When a text is not clear, nothing is said.
"""

import re
import time
from collections import Counter

from .items import FIELDS
from .values import plain_figures

# ---------------------------------------------------------------------- brands

# Names that mean nothing else, whatever their capital letters...
_BRANDS = """
Acer, Alcatel, Alienware, Amazfit, Anker, AOC, Apple, Asus, Belkin, BenQ, Blackview, Bmax, Bose, Casio, Casper, Chuwi, Corsair,
Cubot, Dell, DJI, Doogee, Epson, Fairphone, Fitbit, Fujifilm, Fujitsu, Garmin, Gigabyte, Google Pixel, GoPro, Haier, Hisense, HP,
HTC, Huawei, Iiyama, Infinix, Jabra, JBL, Kingston, Kodak, Kyocera, Lenovo, Lexar, LG, Logitech, Medion, Microsoft, Motorola, MSI,
Nikon, Nintendo, Nokia, OnePlus, Oppo, Oukitel, Panasonic, Philips, Razer, Realme, Ricoh, Samsung, SanDisk, Seagate, Sennheiser,
Sony, SteelSeries, TCL, Tecno, Toshiba, TP-Link, Ulefone, Umidigi, Vaio, ViewSonic, Walton, Western Digital, Wiko, Xiaomi, ZTE,
Arçelik, Ariston, Beko, Biolux, Bosch, Brandt, Braun, De'Longhi, Dyson, Electrolux, Gorenje, Indesit, Kärcher, Kenwood, KitchenAid,
Krups, Liebherr, Midea, Miele, Moulinex, Nespresso, Rowenta, Siemens, Smeg, Tefal, Telefunken, Vestel, Whirlpool, Zanussi,
Black+Decker, DeWalt, Einhell, Makita, Metabo, Ryobi, Alfa Romeo, Audi, BMW, BYD, Chery, Chevrolet, Citroën, Cupra, Dacia, Daewoo,
Fiat, Ford, Geely, Haval, Honda, Hyundai, Isuzu, Iveco, Jeep, Kia, Land Rover, Lexus, Mahindra, Mazda, Mercedes, Mitsubishi, Nissan,
Opel, Peugeot, Porsche, Renault, Škoda, SsangYong, Subaru, Suzuki, Tesla, Toyota, Volkswagen, Volvo, Ducati, Kawasaki, KTM, Kymco,
Piaggio, Vespa, Yamaha, Adidas, Asics, Calvin Klein, Decathlon, Gucci, Lacoste, Levi's, Louis Vuitton, Michael Kors, New Balance,
Nike, Prada, Quechua, Ray-Ban, Reebok, Rolex, Salomon, Seiko, Skechers, Swatch, The North Face, Timberland, Tissot, Tommy Hilfiger,
Under Armour, Zara, Avène, Bioderma, CeraVe, Chanel, Dior, Garnier, L'Oréal, La Roche-Posay, Lancôme, Maybelline, Nivea, Vichy,
Barbie, Fisher-Price, Hasbro, IKEA, Lego, Mattel, Playmobil, VTech
"""
# ... and those that are also ordinary words when they are written without
_WORDS_TOO = "Boss, Brother, Candy, Canon, Citizen, Columbia, Converse, Fossil, Guess, Honor, Hoover, Mango, Marshall, MG, Orient, Pioneer, Polar, Puma, Sharp, Singer, Stanley, Thomson, Vans"
# What is sold without the name of its maker, and names in other writings
_MADE_BY = {
    r"MacBook|iPhone|iPad|iMac|AirPods?|Mac mini|(?:[أآا])بل": "Apple", r"Galaxy(?: ?Book)?|سامسون[جغ]": "Samsung",
    r"Redmi|Mi (?=\d)|شاومي|小米": "Xiaomi", r"ThinkPad|IdeaPad|ThinkBook|ThinkCentre|IdeaCentre|لينوفو|联想": "Lenovo",
    r"EliteBook|ProBook|OmniBook|ZBook|Hewlett[ -]Packard|[إا]تش بي": "HP", r"Inspiron|Vostro|XPS|ديل": "Dell",
    r"Vivobook|Zenbook|[أا]سوس|华硕": "Asus", r"PlayStation|PS[45]": "Sony", r"Xbox|Surface (?=Laptop|Pro|Go|Book)": "Microsoft",
    r"[إا]م [إا]س [أا]ي": "MSI", r"هونر": "Honor", r"هواوي|华为": "Huawei", r"[أا]يسر": "Acer", r"توشيبا": "Toshiba", r"富士通": "Fujitsu",
    r"VW": "Volkswagen", r"Range Rover": "Land Rover", r"Skoda": "Škoda", r"Citroen": "Citroën", r"Karcher": "Kärcher",
    r"Loreal|L'Oreal": "L'Oréal", r"Arcelik": "Arçelik", r"Vivo(?= [VXYT]\d)": "Vivo", r"Itel(?= [APS]\d)": "Itel",
    r"Nothing (?=Phone|Ear)": "Nothing", r"Seat (?=Ibiza|Le[oó]n|Arona|Ateca|Toledo|Cordoba)": "Seat",
    r"Mini (?=Cooper|Countryman|Clubman)": "Mini",
}


def _names(names: str) -> dict:
    return {re.escape(name.strip()): name.strip() for name in names.split(",")}


def _any_of(patterns, flags=0):
    longest_first = sorted(patterns, key=len, reverse=True)
    return re.compile(rf"(?<![\w&'’-])(?:{'|'.join(f'({one})' for one in longest_first)})(?![\w'’])", flags), longest_first


_ALWAYS = {**_names(_BRANDS), **_MADE_BY}
_SOMETIMES = {**_names(_WORDS_TOO), **{name.upper(): title for name, title in _names(_WORDS_TOO).items()}}
_FINDERS = [(*_any_of(_ALWAYS, re.I), _ALWAYS), (*_any_of(_SOMETIMES), _SOMETIMES)]
# "Case for iPhone": what follows is not the maker
_MADE_FOR = re.compile(r"\b(?:for|pour|für|para|per|voor|til|для|compatible(?: with| avec| con)?|fits?)\W+(?:\w+\W+)?$", re.I)


def _brand(text: str) -> str:
    found = []
    for pattern, order, names in _FINDERS:
        for match in pattern.finditer(text):
            if not _MADE_FOR.search(text[max(0, match.start() - 40):match.start()]):
                found.append((match.start(), names[order[match.lastindex - 1]]))
                break
    return min(found)[1].replace("Google Pixel", "Google") if found else None


# ------------------------------------------------------------ memory, storage

_SIZE = (r"(?<!\d)(?<!\d[.,])(?P<size>\d{1,4}(?:[.,]5)?)[\s-]?(?:(?P<giga>[Gg][Bbo]|GO|[Gg]igs?|[ГгҐ][Бб]|جيجابايت|جيجا|غيغا(?:بايت)?)|"
         r"(?P<tera>[Tt][Bb]|T[oO]|to(?=\s?(?:ssd|hdd|SSD|HDD))|[Тт][Бб]|تيرابايت|تيرا))(?![a-zа-я]| ?/ ?s)")
_MEMORY = (r"(?<![A-Za-z])(?:RAM|LPDDR\w*|DDR\d\w*|SDRAM|mémoire vive|mémoire|memory|memoria|Arbeitsspeicher|werkgeheugen|bellek|"
           r"ОЗУ|оперативн\w*(?: памят\w*)?|メモリー?|内存|메모리|رام)")
_STORAGE = (r"(?<![A-Za-z])(?:SSD|HDD|eMMC|UFS|ROM|NVMe|storage|stockage|disque(?: dur)?|disco|almacenamiento|Festplatte|Speicher|opslag|"
            r"dysk|depolama|накопит\w*|накопич\w*|ПЗУ|ストレージ|硬盘|固态|تخزين)")
_VIDEO = r"(?:GDDR\w*|VRAM)"
_TOKEN = re.compile(rf"(?P<video>{_VIDEO})|(?P<memory>{_MEMORY})|(?P<storage>{_STORAGE})|{_SIZE}", re.I)
_CASED_SIZE = re.compile(_SIZE)
# 8/256, 16/512GB, 8GB+256GB
_PAIR = re.compile(r"(?<![\d.,/+])(\d{1,2})\s?(?:GB|Go)?\s?[/+]\s?(\d{1,4})\s?(GB|Go|TB|To)?(?![\w/+])", re.I)
# RAM 4G, RAM 8 -, 512SSD, and in Arabic the unit before the number
_SHORT = ((re.compile(r"\b((?:RAM|DDR\d)\W{0,2}\d{1,3}) ?G\b", re.I), r"\1GB"), (re.compile(r"\b(RAM\W{0,2}\d{1,2})(?= ?[-/|,;+])", re.I), r"\1GB"),
          (re.compile(r"\b(\d{1,4}) ?G?(?= ?(?:RAM|DDR\d|SSD|HDD))", re.I), r"\1GB"),
          (re.compile(r"(?<!\d)(?<!\d )(?:جيجابايت|جيجا) ?(\d{1,4})\b"), r" \1GB "))
_MEMORIES = frozenset((2, 3, 4, 6, 8, 12, 16, 18, 20, 24, 32, 36, 40, 48, 64, 96, 128, 192, 256))
_STORAGES = frozenset((32, 64, 128, 256, 512, 1000, 1024))
_KEYS = re.compile(r"\b(?:micro ?sd\w*|sd ?card|usb|carte mémoire|flash|pendrive)\b", re.I)


def _pair(match) -> str:
    """8/256 is a memory and a storage, but not 3/4 or 24/7"""
    first, second, unit = int(match[1]), int(match[2]), (match[3] or "").lower()
    if first in _MEMORIES and (unit in ("tb", "to") and second < 10 or second in _STORAGES and (unit or second > 64)):
        return f"{first}GB {second}{'TB' if unit in ('tb', 'to') else 'GB'}"
    return match[0]


def _is_right(kind: str, size: float) -> bool:
    return size in _MEMORIES or size in (1, 10) if kind == "memory" else size >= 16 if kind == "storage" else True


def _sizes(text: str, has_processor: bool) -> tuple:
    """The memory and the storage, in GB"""
    for pattern, written in _SHORT:
        text = pattern.sub(written, text)
    text = _PAIR.sub(_pair, text)
    tokens = []  # [kind, start, end, size]
    for match in _TOKEN.finditer(text):
        if match["size"]:
            if not _CASED_SIZE.match(text, match.start()):
                continue  # "1 to 3"
            size = float(match["size"].replace(",", ".")) * (1000 if match["tera"] else 1)
            tokens.append(["size", match.start(), match.end(), 1000 * round(size / 1000) if size in (1024, 2048, 4096) else size])
        elif tokens and tokens[-1][0] == match.lastgroup and match.start() - tokens[-1][2] < 12:
            tokens[-1][2] = match.end()  # LPDDR5 RAM: a single word
        else:
            tokens.append([match.lastgroup, match.start(), match.end(), None])

    said = {}  # position of a size -> what the word next to it says
    for i, (kind, start, end, _) in enumerate(tokens):
        if kind == "size":
            continue
        near = {}  # position of a size -> what is written between the word and it
        if i and tokens[i - 1][0] == "size" and i - 1 not in said:
            near[i - 1] = text[tokens[i - 1][2]:start]
        if i + 1 < len(tokens) and tokens[i + 1][0] == "size":
            near[i + 1] = text[end:tokens[i + 1][1]]
        near = {j: between for j, between in near.items() if re.fullmatch(r"\D{0,11}", between) and _is_right(kind, tokens[j][3])}
        # "128GB RAM, 60GB SSD": the comma separates. "16 Go SSD 512 Go": the word is that of the larger one.
        near = {j: 0 for j, between in near.items() if not re.search(r"[,;|/]| - ", between)} or near
        if near:
            said[(max if kind == "storage" else min)(near, key=lambda j: tokens[j][3])] = kind

    known = {kind: next((tokens[j][3] for j in sorted(said) if said[j] == kind), None) for kind in ("memory", "storage")}
    others = [token for j, token in enumerate(tokens) if token[0] == "size" and j not in said]
    if known["storage"] is None:
        known["storage"] = next((size for *_, size in others if size >= 128), None)
        if known["storage"] is None and known["memory"] is None and not has_processor and _KEYS.search(text):
            known["storage"] = next((size for *_, size in others if size in (8, 16, 32, 64)), None)
    if known["memory"] is None and (known["storage"] or has_processor):
        small = [token for token in others if token[3] in _MEMORIES and token[3] < 128 and token[3] != known["storage"]]
        if len(small) > 1 and re.search(rf"{_CARD.pattern}\W{{0,3}}$", text[:small[0][1]], re.I):
            del small[0]  # the memory of the graphics card
        known["memory"] = small[0][3] if small else None
    return known["memory"], known["storage"]


def _written_size(size: float) -> str:
    return f"{size / 1000:g} TB" if size >= 1000 else f"{size:g} GB"


# --------------------------------------------------------- processor, graphics

_LATIN = {"كور": "Core", "ألترا": "Ultra", "الترا": "Ultra", "رايزن": "Ryzen", "إنتل": "Intel", "انتل": "Intel",
          "سيليرون": "Celeron", "بنتيوم": "Pentium"}
_ARABIC_NAMES = re.compile("|".join(_LATIN))
_PROCESSORS = [(re.compile(pattern, re.I), name) for pattern, name in (
    (r"\bCore\W{0,3}Ultra\W{0,3}X?([3579])\b", "Core Ultra {}"),
    (r"\bUltra ([579]) \d{3}[A-Z]{0,2}\b", "Core Ultra {}"),
    (r"\bCore\W{0,3}i([3579])\b", "Core i{}"),
    (r"(?<!BMW )\bi([3579])(?=\b|-\d)", "Core i{}"),
    (r"(?<!\d[ -])\bCore\W{1,3}([3579])\b(?![.,]\d)", "Core {}"),
    (r"\bRyzen\W{0,3}AI\W{0,3}(Max|[3579])\b", "Ryzen AI {}"),
    (r"\bRyzen\W{0,3}([3579]) AI\b", "Ryzen AI {}"),
    (r"\bRyzen\W{0,3}([3579])\b", "Ryzen {}"),
    (r"\bR([3579])[ -]\d{4}[A-Z]{0,3}\b", "Ryzen {}"),
    (r"\b(Celeron|Pentium|Xeon|Athlon|Threadripper|Snapdragon|Exynos)\b", "{}"),
    (r"\b(Kompanio|Dimensity|Helio)\b", "MediaTek {}"),
    (r"\bIntel\W{0,3}(?:Processor )?(N\d{2,4})\b", "Intel {}"),
)]
# Clear only next to a memory or a storage: "| R7 | 16 Go", "Ultra 5 16 Go", "N5030 8Go"
_SHORT_PROCESSORS = [(re.compile(pattern), name) for pattern, name in (
    (r"\bR([3579])\b", "Ryzen {}"), (r"\bUltra ([579])\b", "Core Ultra {}"), (r"\b(N\d{4})\b", "Intel {}"))]
_APPLE_CHIP = re.compile(r"\b(M[1-6](?: (?:Pro|Max|Ultra)\b)?|A1\d(?: Pro\b)?)(?![\w.])")
_CARD = re.compile(r"\b(?:RTX|GTX) ?(?:PRO )?A?\d{3,4}(?: ?(?:Ti|SUPER))?\b|\bRX ?(?:\d{4}|[45][5-9]0)(?: ?(?:XTX|XT|GRE))?\b|\bArc\W{1,3}[AB]\d{3}\w?\b", re.I)


def _processor(text: str, brand: str, is_computer: bool) -> str:
    if brand == "Apple" and _APPLE_CHIP.search(text):
        return f"Apple {_APPLE_CHIP.search(text)[1]}"
    for pattern, name in _PROCESSORS + (_SHORT_PROCESSORS if is_computer else []):
        match = pattern.search(text)
        if match:
            return name.format(match[1].capitalize())
    return None


def _graphics(text: str) -> str:
    match = _CARD.search(text)
    if not match:
        return None
    name = re.sub(r"([A-Z]{2})(?=A?\d)", r"\1 ", match[0].upper()).replace("ARC", "Arc")
    return " ".join(re.sub(r"(?<=\d)(TI|SUPER|XTX|XT|GRE)$", r" \1", name).split()).replace(" TI", " Ti")


# ---------------------------------------------------------------------- screen

_SCREEN = re.compile(
    r"(?<![\d.,/x×])(\d{1,3}(?:[.,]\d{1,2})?)(?:\s?(?:''|\"|[”″“])|[\s-]?(?:inch(?:es)?|pouces?|pulgadas?|polegadas?|pollici|Zoll|"
    r"дюйм\w*|cal[ai]|tum|tommer?|tuuma\w*|inç|inci)\b|\s?(?:型|インチ|인치|英寸|寸|นิ้ว|بوصة|بوصه))", re.I)
_HAS_SCREEN = re.compile(
    r"screen|écran|ecran|display|monit|\bTVs?\b|télévis|televi|tablet|phone|laptop|notebook|portable|computer|ordinateur|LED\b|LCD|IPS\b|"
    r"\bU?F?Q?HD\b|pantalla|\btela\b|bildschirm|dizüstü|экран|ноутбук|телевиз|شاشة|لابتوب|تلفاز|液晶|ノート", re.I)


def _screen(text: str, is_computer: bool) -> str:
    if is_computer or _HAS_SCREEN.search(text):
        for match in _SCREEN.finditer(text):
            size = float(match[1].replace(",", "."))
            if 4 <= size <= 120:
                return f'{size:g}"'
    return None


# ------------------------------------------------------------ housing and cars

_NUMBER = r"(?<![\d.,x×])(\d{1,3}(?:[\s.,]\d{3})+|\d+)(?:[.,]\d{1,2})?"
_AREA = re.compile(rf"{_NUMBER}\s?(?:(m²|M²|m2|(?<=\d)M2|m\^2|mq|qm|㎡|кв\. ?м|м²|м2|متر مربع|م²|م2|平米|平方米)|(sq\.? ?(?:ft|feet)|[Ss]q[Ff]t|ft²|ft2|square feet))(?!\w)")
_HOUSING = re.compile(
    r"appart|maison|villa|studio|duplex|immeuble|étage|chambre|louer|location|m²|apartment|\bflat\b|house|bedroom|\brent\b|\bcasa\b|\bpiso\b|"
    r"wohnung|\bhaus\b|mieszkanie|квартир|kiralık|satılık|شقة|فيلا|منزل|للكراء|للإيجار", re.I)
_LIVING_ROOM = re.compile(r"\bS ?\+ ?(\d)\b", re.I)  # S+2: two bedrooms and a living room
_SHORT_ROOMS = re.compile(r"\b(?:[Ss] ?([0-9])|([TF][1-9]))\b")
_ROOMS = re.compile(r"\b(\d{1,2})[\s-]?(?:pi[eèé]ces?|pcs|rooms?|Zimmer|комн\w*|locali|pok\w{1,3}|kamers|غرف)(?!\w)", re.I)
_BEDROOMS = re.compile(
    r"\b(\d{1,2})[\s-]?(?:chambres?|ch\.|bed ?rooms?|beds?|bds?|br|bhk|habitaciones|hab\.|dormitorios?|dorms?|quartos?|camere|slaapkamers)(?!\w)", re.I)
_DISTANCE = re.compile(rf"{_NUMBER}\s?(?:(kms?|км|كم|كلم)|(miles?|mi))(?!\w)", re.I)
_YEAR = re.compile(r"(?<![\w.,/-])(?<!Peugeot )(?:(?:0?[1-9]|1[0-2])[/.])?(19[5-9]\d|20\d\d)(?![\w/]|[.,-]\d)")
_YEAR_ALONE = re.compile(r"\((19\d\d|20\d\d)\)")


def _whole(text: str) -> int:
    return int(re.sub(r"\D", "", text))


def _area(text: str) -> str:
    for match in _AREA.finditer(text):
        if 5 <= _whole(match[1]) <= 9_999_999:
            return f"{_whole(match[1])} {'m²' if match[2] else 'sq ft'}"
    return None


def _rooms(text: str, brand: str) -> str:
    match = _LIVING_ROOM.search(text)
    if match:
        return f"S+{match[1]}"
    if brand or not _HOUSING.search(text):
        return None  # "a set of 3 pieces"
    for pattern, name in ((_ROOMS, "room"), (_BEDROOMS, "bedroom")):
        match = pattern.search(text)
        if match and 0 < int(match[1]) < 30:
            return f"{int(match[1])} {name}{'s' if int(match[1]) > 1 else ''}"
    match = _SHORT_ROOMS.search(text)
    return match and (match[2] or f"S+{match[1]}")


def _distance(text: str) -> str:
    match = _DISTANCE.search(text)
    if match and 1000 <= _whole(match[1]) <= 2_000_000:
        return f"{_whole(match[1])} {'km' if match[2] else 'miles'}"
    return None


def _year(title: str, text: str, is_car: bool) -> str:
    """The year of a car, or that of a film: written alone between brackets"""
    match = _YEAR_ALONE.search(title) or is_car and _YEAR.search(text)
    return match[1] if match and int(match[1]) <= time.localtime().tm_year + 1 else None


# ------------------------------------------------------------------------- all

def read_features(item: dict) -> dict:
    """
    What the title and the details of an item say of it, as texts

    The names are brand, processor, graphics, memory, storage, screen, surface,
    rooms, year and distance. Only those that were found are given.
    """
    if any(name not in FIELDS and name != "section" for name in item):
        return {}  # a table has its own columns
    title, details = ("" if item[name] == "N/A" else _clean(item[name]) for name in ("title", "details"))
    text = f"{title} | {details}"
    brand = _brand(title) or next(filter(None, (_brand(part) for part in details.split(" | ")
                                                if any(finder[0].fullmatch(part.strip()) for finder in _FINDERS))), None)
    processor = _processor(text, brand, False)
    # The title first: the details may speak of what else can be bought
    memory, storage = _sizes(title, bool(processor))
    if memory is None or storage is None:
        more = _sizes(text, bool(processor))
        memory, storage = memory or more[0], storage or more[1]
    is_computer = bool(processor or memory or storage)
    processor = processor or _processor(text, brand, is_computer)
    distance = None if is_computer else _distance(text)
    found = {
        "brand": brand,
        "processor": processor,
        "graphics": _graphics(text),
        "memory": memory and _written_size(memory),
        "storage": storage and _written_size(storage),
        "screen": _screen(title, is_computer) or _screen(text, is_computer),
        "surface": None if is_computer else _area(title) or _area(details),
        "rooms": None if is_computer else _rooms(title, brand) or _rooms(text, brand),
        "year": _year(title, text, bool(distance)),
        "distance": distance,
    }
    return {name: value for name, value in found.items() if value}


def add_features(items: list) -> None:
    """Gives to the items of a page what their texts say, when enough of them say it for a filter to be useful"""
    found = [read_features(item) for item in items]
    counts = Counter(name for features in found for name in features)
    for item, features in zip(items, found):
        features = {name: value for name, value in features.items() if counts[name] > 1 and counts[name] >= len(items) / 4}
        if features:
            item["features"] = features


def _clean(text: str) -> str:
    text = re.sub(r"[®™\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", plain_figures(text)).replace("\xa0", " ").replace("\u202f", " ")
    return _ARABIC_NAMES.sub(lambda match: _LATIN[match[0]], text)
