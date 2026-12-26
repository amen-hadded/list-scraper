"""Tests for list_scraper.guards module: what sites show instead of their pages."""

import pytest

from list_scraper.agent import OPENED
from list_scraper.extract import parse_html
from list_scraper.guards import asks_to_sign_in, is_check
from list_scraper.scraper import ENDINGS, ListScraper

from .conftest import SHOP, shop_page

# What the services answer, reduced to what they are recognized by
CHECKS = {
    "amazon, silent": (202, {"x-amzn-waf-action": "challenge"}, ""),
    "amazon, silent, without its header": (202, {}, """<html><head><title></title><script>
        window.awsWafCookieDomainList = []; window.gokuProps = {"key":"AQID"};</script>
        <script src="https://a1.token.awswaf.com/a1/challenge.js"></script></head><body><div id="challenge-container"></div>
        </body></html>"""),
    "amazon, letters": (200, {}, """<html><title>Amazon.com</title><body><h4>Enter the characters you see below</h4>
        <form action="/errors/validateCaptcha"><input name="field-keywords"></form></body></html>"""),
    "cloudflare": (403, {"cf-mitigated": "challenge"}, "<title>Just a moment...</title>"),
    "cloudflare, without its header": (503, {}, """<html><title>Un instant…</title><body><script>
        window._cf_chl_opt = {cvId: '3'}; a.src = '/cdn-cgi/challenge-platform/h/b/orchestrate/chl_page/v1?ray=9';
        </script></body></html>"""),
    "datadome": (403, {"x-datadome": "protected"}, """<html><head><title>shop.test</title></head><body>
        <script src="https://ct.captcha-delivery.com/c.js"></script></body></html>"""),
    "perimeterx": (403, {}, '<html><body><div id="px-captcha"></div>Press &amp; Hold to confirm you are a human</body></html>'),
    "imperva": (200, {}, '<html><body><iframe id="main-iframe" src="/_Incapsula_Resource?SWUDNSAI=31"></iframe></body></html>'),
    "kasada": (429, {}, "<html><head></head><body><script>window.KPSDK={};</script></body></html>"),
    "akamai": (200, {}, '<html><body><div id="sec-if-cpt-container"></div></body></html>'),
    "alibaba": (200, {}, "<script>location.replace('https://shop.test/_____tmd_____/punish?x5secdata=xb1')</script>"),
    "any other": (429, {}, "<title>Security</title><div class='h-captcha' data-sitekey='1'></div>"),
    "said in English": (200, {}, "<p>Please verify you are a human</p>"),
    "said in French": (200, {}, "<p>Vérifions que vous n'êtes pas un robot</p>"),
}


@pytest.mark.parametrize("name", CHECKS)
def test_checks_are_recognized_and_left_alone(web, name):
    status, headers, body = CHECKS[name]
    web[SHOP] = {"status": status, "headers": headers, "body": body}
    scraper = ListScraper()
    assert scraper.scrape(SHOP) == []
    assert scraper.ended == "check"
    assert web.asked == ["https://shop.test/robots.txt", SHOP]  # and it is asked only once


# Real pages also load the scripts of these services
@pytest.mark.parametrize("script", [
    "<script>window.__CF$cv$params={r:'9'};a.src='/cdn-cgi/challenge-platform/scripts/jsd/main.js'</script>",
    "<script src='/_Incapsula_Resource?SWJIYLWA=719d34d31c8e3a6e6fffd425f7e032f3'></script>",
    "<script src='https://js.datadome.co/tags.js'></script>",
    "<script src='https://client.px-cloud.net/PX1/main.min.js'></script>",
    "<script src='https://a1.edge.sdk.awswaf.com/a1/challenge.js'></script><script>window.awsWafCookieDomainList=['.a']</script>",
    "<script src='https://www.google.com/recaptcha/api.js'></script><div class='g-recaptcha'></div>",
])
def test_real_pages_are_not_checks(web, script):
    empty = f"<html><body>{script}<div id='app'></div></body></html>"
    assert not is_check(parse_html(empty), empty)
    web[SHOP] = shop_page(range(1, 4), script)
    assert len(ListScraper().scrape(SHOP)) == 3


def test_a_list_about_robots_is_a_list(web):
    web[SHOP] = shop_page(range(1, 4)).replace("Laptop", "I am not a robot, volume")
    assert len(ListScraper().scrape(SHOP)) == 3


def test_a_plain_refusal_is_not_a_check(web):
    web[SHOP] = {"status": 403, "body": "<h1>Access Denied</h1><p>Reference #18.2f</p>"}
    scraper = ListScraper()
    scraper.scrape(SHOP)
    assert scraper.ended == "refused" and scraper.detail == "403"


def test_sign_in_pages(web):
    form = "<h1>Welcome</h1><form><input name='user'><input type='password'></form>"
    web[SHOP] = f"<html><body>{form}</body></html>"
    scraper = ListScraper()
    assert scraper.scrape(SHOP) == [] and scraper.ended == "account"
    # A shop may have the same form at the top of each page
    web[SHOP] = shop_page(range(1, 6), form)
    assert len(ListScraper().scrape(SHOP)) == 5
    assert not asks_to_sign_in(parse_html(shop_page(range(5))), SHOP)


def test_each_ending_has_a_sentence():
    assert OPENED < set(ENDINGS)
    assert all("{}" in ENDINGS[code] or ENDINGS[code].endswith(".") for code in ENDINGS)
