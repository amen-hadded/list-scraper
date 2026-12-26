"""Tests for the command, and for what the package offers."""

import json
import subprocess
import sys

import pytest

import list_scraper
from list_scraper import cli
from list_scraper.cli import main

from .conftest import SHOP, shop_page


class TestPackageImport:
    """Tests for package import and metadata."""

    def test_version_format(self):
        """Test version format."""
        assert list_scraper.__version__ == "2.0.0"

    def test_everything_announced_exists(self):
        pytest.importorskip("selenium")
        for name in list_scraper.__all__:
            assert getattr(list_scraper, name) is not None

    def test_selenium_is_loaded_for_amazon_only(self):
        """It is slow to load, and the other sites do without it."""
        code = "import sys, list_scraper.cli; print('selenium' in sys.modules)"
        assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip() == "False"


@pytest.fixture
def here(tmp_path, monkeypatch):
    """Files are written in an empty folder"""
    monkeypatch.chdir(tmp_path)
    return tmp_path


def lines(file):
    return file.read_text(encoding="utf-8-sig").splitlines()


class TestCommand:
    """list-scraper with an address."""

    def test_filters_sorts_and_saves(self, web, here, capsys):
        web[SHOP] = shop_page(range(1, 11))
        assert main([SHOP, "--min-price", "1005", "--max-price", "1008", "--sort", "price-desc"]) == 0
        said = capsys.readouterr()
        assert [line.split(",")[0] for line in lines(here / "results.csv")] == [
            "title", '"Laptop number 7', '"Laptop number 6', '"Laptop number 5']
        assert "3 items saved in results.csv" in said.out
        assert "7 left out: outside the price range" in said.err

    def test_json(self, web, here):
        web[SHOP] = shop_page(range(1, 6))
        assert main([SHOP, "-n", "2", "-o", "laptops.json"]) == 0
        assert [item["amount"] for item in json.loads((here / "laptops.json").read_text(encoding="utf-8"))] == [1001.99, 1002.99]

    def test_several_sites(self, web, here):
        web[SHOP], web["https://other.test/"] = shop_page(range(1, 4)), shop_page(range(4, 7))
        assert main([SHOP, "https://other.test/"]) == 0
        assert [line.split(",")[0] for line in lines(here / "results.csv")] == ["site"] + ["shop.test"] * 3 + ["other.test"] * 3

    def test_failure(self, web, here, capsys):
        web[SHOP] = 403
        assert main([SHOP]) == 1
        assert "refuses automatic reading (403)" in capsys.readouterr().err
        assert not list(here.iterdir())

    def test_file_open_in_a_spreadsheet(self, web, here, monkeypatch):
        """What was read is not lost."""
        web[SHOP] = shop_page(range(1, 6))
        (here / "results.csv").mkdir()  # cannot be written
        assert main([SHOP]) == 0
        assert len(lines(next(here.glob("results-*.csv")))) == 6

    @pytest.mark.parametrize("arguments", [
        [SHOP, "-o", "list.txt"], [SHOP, "-n", "0"], [SHOP, "--browser"], [SHOP, "--sort", "color"]])
    def test_wrong_options(self, web, arguments):
        with pytest.raises(SystemExit) as end:
            main(arguments)
        assert end.value.code == 2
        assert web.asked == []

    def test_not_an_address(self, web, capsys):
        assert main(["iphone 17"]) == 2
        assert "not the address of a web page" in capsys.readouterr().err

    def test_opens_the_window_without_address(self, monkeypatch):
        opened = []
        monkeypatch.setattr(cli, "open_window", lambda port, show: opened.append((port, show)) or 0)
        assert main([]) == 0 and main(["--port", "9000", "--no-open"]) == 0
        assert opened == [(8421, True), (9000, False)]


class TestMenus:
    """list-scraper --menu, answered by the test. No answer means the default one."""

    @staticmethod
    def answer(monkeypatch, *answers):
        left = iter(answers)
        monkeypatch.setattr("builtins.input", lambda text: next(left, ""))

    def test_any_site(self, web, here, monkeypatch, capsys):
        web[SHOP] = shop_page(range(1, 6))
        self.answer(monkeypatch, "1", SHOP, "1", "", "", "", "y", "1003", "")
        assert main(["--menu"]) == 0
        assert len(lines(here / "results.csv")) == 4  # 1003.99 and above
        assert "N/A" not in capsys.readouterr().out

    def test_amazon(self, here, monkeypatch):
        amazon = pytest.importorskip("list_scraper.amazon")
        asked = {}

        class FakeScraper:
            def __init__(self, amazon_site):
                asked["site"] = amazon_site

            def scrape_amazon(self, **options):
                asked.update(options)
                return [{"title": "Red bicycle", "price": "99,00 €", "rating": "N/A", "asin": "A", "url": "https://a.test/A"}]

            def close(self):
                asked["closed"] = True

        monkeypatch.setattr(amazon, "AmazonScraperSelenium", FakeScraper)
        self.answer(monkeypatch, "2", "FR", "", "5")
        assert main(["--menu"]) == 0
        assert (asked["site"], asked["search_query"], asked["closed"]) == ("FR", "bicycle", True)
        assert lines(here / "amazon_results.csv")[1].startswith("Red bicycle,")

    def test_amazon_without_selenium(self, monkeypatch, capsys):
        monkeypatch.setitem(sys.modules, "list_scraper.amazon", None)
        monkeypatch.delattr(list_scraper, "amazon", raising=False)
        self.answer(monkeypatch, "2")
        assert main(["--menu"]) == 1
        assert "pip install selenium" in capsys.readouterr().out

    def test_interrupted(self, monkeypatch, capsys):
        def interrupt(text):
            raise KeyboardInterrupt

        monkeypatch.setattr("builtins.input", interrupt)
        assert main(["--menu"]) == 130
