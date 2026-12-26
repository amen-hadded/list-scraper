"""Tests for list_scraper.features module: what the texts of an entry say of it."""

import pytest

from list_scraper.features import add_features, read_features


def item(title, details="N/A"):
    return {"title": title, "price": "N/A", "amount": None, "currency": None, "rating": "N/A", "url": "N/A", "image": "N/A",
            "details": details}


@pytest.mark.parametrize("title, details, expected", [
    # The same computer, as sites write it in several languages
    ("Laptop Dell Latitude 5530 i5-1235U 16GB RAM 512GB SSD", 'Screen 15.6"',
     {"brand": "Dell", "processor": "Core i5", "memory": "16 GB", "storage": "512 GB", "screen": '15.6"'}),
    ("PC Portable Dell", "Intel Core i5-1235U 16 Go SSD 512 Go 15,6 pouces",
     {"brand": "Dell", "processor": "Core i5", "memory": "16 GB", "storage": "512 GB", "screen": '15.6"'}),
    ('Ноутбук Dell 15.6"', "Intel Core i5 / 16 ГБ / 512 ГБ SSD",
     {"brand": "Dell", "processor": "Core i5", "memory": "16 GB", "storage": "512 GB", "screen": '15.6"'}),
    ("لابتوب ديل، 15.6 بوصة، انتل كور i5، 16 جيجابايت رام، 512 جيجابايت SSD", "N/A",
     {"brand": "Dell", "processor": "Core i5", "memory": "16 GB", "storage": "512 GB", "screen": '15.6"'}),
    ("Dell ノートパソコン Core i5 メモリ16GB SSD512GB 15.6型", "N/A",
     {"brand": "Dell", "processor": "Core i5", "memory": "16 GB", "storage": "512 GB", "screen": '15.6"'}),
    ("Acer Aspire 8GB RAM 256GB SSD", "N/A", {"brand": "Acer", "memory": "8 GB", "storage": "256 GB"}),
    ("Server 128GB RAM, 64GB SSD", "N/A", {"memory": "128 GB", "storage": "64 GB"}),
    # The memory of the graphics card is not that of the computer
    ("Lenovo LOQ | Ryzen 7 | RTX 4060Ti 8Go | 32Go | 1To", "N/A",
     {"brand": "Lenovo", "processor": "Ryzen 7", "graphics": "RTX 4060 Ti", "memory": "32 GB", "storage": "1 TB"}),
    ("HP ELITEBOOK 630 G9 i5 12ème Gén 8/256", "N/A",
     {"brand": "HP", "processor": "Core i5", "memory": "8 GB", "storage": "256 GB"}),
    ("Samsung Galaxy S24 Ultra 5G 12GB+512GB", "N/A", {"brand": "Samsung", "memory": "12 GB", "storage": "512 GB"}),
    ("MacBook Air 13 M2 8 Go 256 Go", "N/A",
     {"brand": "Apple", "processor": "Apple M2", "memory": "8 GB", "storage": "256 GB"}),
    # Cars
    ("Volkswagen Golf 7 2015", "120 000 km | Diesel", {"brand": "Volkswagen", "year": "2015", "distance": "120000 km"}),
    ("Peugeot 2008 Allure", "03/2021 | 45.000 km", {"brand": "Peugeot", "year": "2021", "distance": "45000 km"}),
    ("2018 Honda Civic", "45,210 miles", {"brand": "Honda", "year": "2018", "distance": "45210 miles"}),
    # Housing
    ("Appartement S+2 à louer", "La Marsa, Tunis | 105 m² | 3 pièces", {"surface": "105 m²", "rooms": "S+2"}),
    ("Wohnung in Berlin", "3 Zimmer | 82,5 m²", {"surface": "82 m²", "rooms": "3 rooms"}),
    ("2 bedroom flat to rent", "1,250 sq ft", {"surface": "1250 sq ft", "rooms": "2 bedrooms"}),
    ("The Matrix (1999)", "N/A", {"year": "1999"}),
])
def test_what_the_texts_say(title, details, expected):
    assert read_features(item(title, details)) == expected


@pytest.mark.parametrize("title", [
    "Case for iPhone 15", "Coque pour Samsung Galaxy S24",  # not made by them
    "Set of 3 pieces", "Bicycle, 26 inch wheels", "Open 24/7", "Paracetamol 500 mg", "Delivery in 1 to 3 days", "SATA 6Gb/s cable",
    "Crema dell'uva", "The best of 2024", "Fresh orange juice",
])
def test_texts_that_say_nothing(title):
    assert read_features(item(title)) == {}


def test_only_what_enough_entries_say():
    """A feature that one entry in ten has makes no filter."""
    items = [item(f"Lenovo laptop number {n}") for n in range(9)] + [item("Old film (1987)")]
    add_features(items)
    assert [one.get("features") for one in items] == [{"brand": "Lenovo"}] * 9 + [None]


def test_tables_keep_their_own_columns():
    assert read_features({**item("Dell 16GB RAM 512GB SSD"), "Year": "2024"}) == {}
