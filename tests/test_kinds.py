"""Tests for list_scraper.kinds module: what the sentences of a page without a list say."""

import pytest

from list_scraper.extract import parse_html
from list_scraper.kinds import kind_of, says_nothing_found


@pytest.mark.parametrize("text", ["Sorry, no results were found for your search.", "Aucun résultat trouvé pour votre recherche."])
def test_nothing_found(text):
    assert says_nothing_found(parse_html(f"<html><body><p>{text}</p></body></html>"))


@pytest.mark.parametrize("text", ["Our shop opens every day at nine.", "The history of the town began by the river."])
def test_ordinary_sentences(text):
    root = parse_html(f"<html><body><p>{text}</p></body></html>")
    assert kind_of(root) == "other" and not says_nothing_found(root)
