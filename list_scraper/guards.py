"""
Recognizes what a site shows instead of its page: a check that its visitors are
people, or a sign-in form. The program never tries to get through: it says so, and
the reader may open the page.
"""

import re

SHORT = 1500  # these pages have few words: a longer one is a real page

# Written by the services that make these checks, in their answers...
_HEADERS = {
    "x-amzn-waf-action": re.compile(r"challenge|captcha", re.I),
    "cf-mitigated": re.compile(r"challenge", re.I),
}
# ... and in their pages. Real pages may also load a script of these services:
# only what the checks themselves are made of counts.
_SIGNS = re.compile(
    r"gokuProps|AwsWafIntegration\.checkForceRefresh|awswaf-captcha|validateCaptcha|captcha-delivery\.com"
    r"|Incapsula incident|_Incapsula_Resource\?[SC]WUDNSAI|_cf_chl_opt|cf[-_]chl[-_]|/cdn-cgi/challenge-platform/\S*orchestrate"
    r"|px-captcha|sec-if-cpt|/_sec/cp_challenge|x5secdata|/punish\?|/sorry/index|ddos-guard/js-challenge", re.I)
# Enough with a refusal: these words may also be in the forms of any page
_MAYBE = re.compile(r"captcha|turnstile|challenge|kpsdk|arkoselabs|datadome", re.I)
_REFUSALS = (202, 401, 403, 405, 429, 503)
# Some sites send to an address that says it
_ADDRESS = re.compile(r"/(?:[\w-]*captcha[\w-]*|are-you-(?:a-)?(?:human|robot)|bot-?(?:check|detection)|robot-?check|human-?verification)\b", re.I)

_SAID = re.compile(
    r"(?:verif|confirm|prov|check|mak)\w*\s(?:sure\s)?(?:that\s)?you(?:'re|’re|\sare)\s(?:a\s|not\sa\s)?(?:human|robot|bot|person)"
    r"|are\syou\s(?:a\s)?(?:human|robot)\b|not\sa\s(?:robot|bot)\b|unusual\s(?:traffic|activity)"
    r"|automated\s(?:access|quer|requests|traffic)|checking\s(?:if\sthe\ssite|your\sbrowser)|pardon\sour\sinterruption"
    r"|(?:enter|type)\sthe\scharacters|robot\scheck|security\s(?:check|verification)|just\sa\smoment\.\.\.|press\s(?:&|and)\shold"
    r"|click\sthe\sbutton\sbelow\sto\scontinue\sshopping"
    r"|vérifi\w*\sque\svous\s(?:êtes|n)|pas\sun\srobot|êtes[\s-]vous\sun\s(?:humain|robot)|trafic\s(?:inhabituel|suspect)"
    r"|saisi\w+\sles\scaractères|vérification\sde\ssécurité|bouton\sci-dessous\spour\scontinuer"
    r"|kein\sroboter|sicherheitsüberprüfung|ungewöhnlichen?\sdatenverkehr"
    r"|(?:no\ssoy|no\seres)\sun\srobot|tráfico\sinusual|que\seres\s(?:un\s)?human"
    r"|non\ssono\sun\srobot|traffico\s(?:insolito|anomalo)|não\ssou\sum\srobô|tráfego\sincomum"
    r"|لست\sروبوت|التحقق\sمن\sأنك", re.I)

_SIGN_IN = re.compile(r"[/._-](?:log-?in|sign-?in|connexion|authentification|auth|anmelden|entrar|accedi|sso|account-verification)\b", re.I)
_SIGN_IN_SAID = re.compile(
    r"(?:sign|log)\s?in\sto\s(?:continue|see|view|access)|please\s(?:sign|log)\s?in|ingresa\sa\stu\scuenta|inici\w+\ssesión\spara"
    r"|acesse\s(?:a\s)?sua\sconta|(?:faça\slogin|entre)\spara\s(?:continuar|ver)|(?:connect|identifi)ez-vous\s(?:pour|à)"
    r"|melden\ssie\ssich\san|anmelden,?\sum|accedi\sper|zaloguj\ssię|войдите|увійдіть|giriş\syap|سجل\sالدخول|ログインして|请登录|로그인", re.I)


def words_of(root) -> str:
    """The text of a page, without its scripts"""
    if root is None:
        return ""
    return " ".join(" ".join(root.xpath("//body//text()[not(parent::script or parent::style or parent::noscript)]")).split())


def is_check(root, source: str = "", status: int = 200, headers=None, url: str = "") -> bool:
    """
    True if a page checks that its visitor is a person

    Args:
        root: Page, from parse_html
        source: Its HTML, where the services that make these checks can be recognized
        status, headers: Answer of the site
        url: Its address, which may not be the one that was asked
    """
    headers = headers or {}
    if any(sign.search(headers.get(name) or "") for name, sign in _HEADERS.items()):
        return True
    text = words_of(root)
    if len(text) > SHORT:
        return False
    title = "" if root is None else root.findtext(".//title") or ""
    return bool(_SIGNS.search(source) or _SAID.search(f"{title} {text}")
                or _ADDRESS.search(url.partition("?")[0])
                or status in _REFUSALS and (_MAYBE.search(source) or headers.get("x-datadome")))


def asks_to_sign_in(root, url: str) -> bool:
    """True if a page is only there to sign in"""
    if root is None:
        return False
    text = words_of(root)
    if root.find(".//input[@type='password']") is None:
        return len(text) < SHORT / 2 and bool(_SIGN_IN_SAID.search(text) and _SIGN_IN.search(url.partition("?")[0]))
    return bool(_SIGN_IN.search(url)) or len(text) < SHORT
