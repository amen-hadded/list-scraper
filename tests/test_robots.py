"""Tests for list_scraper.robots module: the rules that sites give to programs."""

import pytest

from list_scraper.robots import RobotRules

RULES = """
User-agent: *
Disallow: /private
Allow: /private/open
Disallow: /*?sort=
Disallow: /*.pdf$
Disallow: /café
Crawl-delay: 2,5

User-agent: other-robot
User-agent: list-scraper/9
Disallow: /only-for-us
"""


@pytest.mark.parametrize("path, allowed", [
    ("/", True),
    ("/private/page", False),
    ("/private/open/page", True),     # the most precise rule wins
    ("/list?sort=price", False),
    ("/list?page=2", True),
    ("/guide.pdf", False),
    ("/guide.pdf.html", True),
    ("/caf%C3%A9/menu", False),       # the same address, written in another way
    ("/robots.txt", True),
])
def test_general_rules(path, allowed):
    rules = RobotRules(RULES, "someone")
    assert rules.allows(f"https://shop.test{path}") is allowed
    assert rules.crawl_delay == 2.5


def test_rules_for_this_robot_replace_the_general_ones():
    rules = RobotRules(RULES, "list-scraper")
    assert not rules.allows("https://shop.test/only-for-us")
    assert rules.allows("https://shop.test/private/page")
    assert rules.crawl_delay == 0


@pytest.mark.parametrize("text", ["", "<html>Not found</html>", "User-agent: *\nDisallow:"])
def test_no_rule_allows_everything(text):
    assert RobotRules(text, "list-scraper").allows("https://shop.test/list?page=2")
