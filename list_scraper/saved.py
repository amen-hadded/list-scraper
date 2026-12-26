"""
Pages that a person saved, or copied from the browser: what is in them, and which
address they come from.
"""

import email
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

SUFFIXES = (".html", ".htm", ".xhtml", ".mhtml", ".mht")

_SAVED_FROM = re.compile(r"<!--\s*saved from url=\(\d+\)(https?://\S+?)\s*-->")


def unpack(text: str) -> tuple:
    """Returns the HTML in the text of a saved page, and its address if it is said somewhere"""
    start = text[:5000]
    if re.search(r"^MIME-Version:", start, re.I | re.M) and re.search(r"^Content-Type:\s*multipart/", start, re.I | re.M):
        message = email.message_from_string(text)
        for part in message.walk():
            if part.get_content_type() == "text/html":
                html = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
                address = message.get("Snapshot-Content-Location") or part.get("Content-Location") or ""
                return html, address if address.startswith("http") else ""
    saved = _SAVED_FROM.search(start)
    return text, saved.group(1) if saved else ""


def address_of(root) -> str:
    """The address that a page gives itself, or that of the site most of its links lead to, or an empty text"""
    if root is None:
        return ""
    for address in root.xpath("//link[@rel='canonical']/@href | //meta[@property='og:url']/@content"):
        if address.strip().startswith("http"):
            return address.strip()
    sites = Counter()
    for address in root.xpath("//a/@href"):
        if address.startswith("http"):
            try:
                parts = urlsplit(address)
                sites[f"{parts.scheme}://{parts.netloc}/"] += 1
            except ValueError:
                pass
    return sites.most_common(1)[0][0] if sites else ""


def is_saved_page(name: str) -> bool:
    """True for the name of a file of this computer that is a page"""
    try:
        return name.lower().endswith(SUFFIXES) and Path(name).is_file()
    except (OSError, ValueError):
        return False
