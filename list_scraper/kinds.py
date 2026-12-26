"""
What a page without any list is: a check that its visitor is a person, a sign-in
form, an error... in thirty languages.

A small model reads the page sentence by sentence: it adds up what each group of
letters says. It was trained on sentences only, by training/train.py, and needs
nothing but Python.
"""

import base64
import json
import math
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from zlib import crc32

from lxml import etree

FILE = Path(__file__).with_name("kinds.json")
KINDS = ("other", "check", "account", "refused", "error", "empty", "choice")
SIZE = 8192     # groups of letters that the model tells from one another
SHORT = 1500    # letters: a page that says more than this is a real page, that only has no list
SURE = 0.6      # what the model must reach to be believed
SHARE = 0.1     # and the part of the sentences of a page that must agree
VERY_SURE = 0.9  # when a single sentence is enough

_NUMBERS = frozenset("0 18 403 404 429 500 503".split())  # the only ones that say something
# Writings that put no space between their words
_JOINED = r"\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af"
_WORD = re.compile(rf"[{_JOINED}]+|\d+|(?:(?![{_JOINED}])[^\W\d_])+")
_INLINE = frozenset("a abbr b bdi bdo cite code em font i kbd label mark q s small span strong sub sup time u".split())
_UNSEEN = frozenset("head script style template svg select textarea".split())


def features(text: str) -> dict:
    """What is known about a sentence, as {number of a group of letters: its weight}"""
    plain = unicodedata.normalize("NFKD", text.lower())
    plain = unicodedata.normalize("NFC", "".join(sign for sign in plain if unicodedata.category(sign) != "Mn"))
    met = {}
    for word in _WORD.findall(plain):
        if word[0].isdigit():
            groups = [word if word in _NUMBERS else "7"]
        elif re.match(f"[{_JOINED}]", word):
            groups = [word[i:i + size] for size in (1, 2, 3) for i in range(len(word) - size + 1)]
        else:
            word = f"<{word}>"
            groups = [word] + [word[i:i + size] for size in (3, 4, 5) for i in range(len(word) - size + 1) if size < len(word)]
        for group in groups:
            place = crc32(group.encode()) % SIZE
            met[place] = met.get(place, 0) + 1
    weights = {place: 1 + math.log(count) for place, count in met.items()}
    length = math.sqrt(sum(weight * weight for weight in weights.values())) or 1
    return {place: weight / length for place, weight in weights.items()}


@lru_cache(maxsize=1)
def _model() -> tuple:
    """(what each kind starts with, one line of weights for each kind)"""
    kept = json.loads(FILE.read_text(encoding="utf-8"))
    lines = [memoryview(base64.b64decode(line)).cast("b") for line in kept["weights"]]
    return kept["start"], list(zip(lines, kept["steps"]))


def chances(sentence: str) -> dict:
    """The chance of each kind for a sentence, between 0 and 1"""
    known = features(sentence)
    start, lines = _model()
    sums = [first + step * sum(weight * line[place] for place, weight in known.items()) for first, (line, step) in zip(start, lines)]
    most = max(sums)
    powers = [math.exp(value - most) for value in sums]
    return {kind: power / sum(powers) for kind, power in zip(KINDS, powers)}


def sentences_of(root) -> list:
    """The texts of a page, one for each of its boxes: its title, its paragraphs, its buttons..."""
    if root is None:
        return []
    texts, now = [" ".join((root.findtext(".//title") or "").split())], []

    def close():
        text = " ".join("".join(now).split())
        if text:
            texts.append(text)
        now.clear()

    unseen = 0
    for event, node in etree.iterwalk(root, events=("start", "end")):
        is_tag = isinstance(node.tag, str)
        hides = is_tag and node.tag in _UNSEEN
        if is_tag and node.tag not in _INLINE and not unseen:
            close()
        if event == "start":
            unseen += hides
            if is_tag and not unseen:
                if node.tag == "input" and (node.get("type") or "").lower() in ("submit", "button"):
                    now.append(node.get("value") or "")
                now.append(node.text or "")
        else:
            unseen -= hides
            if not unseen:
                now.append(node.tail or "")
    close()
    return [text for text in texts if text]


def says_nothing_found(root) -> bool:
    """True if one of the sentences of a page says that it found nothing, whatever else this page shows"""
    texts = dict.fromkeys(text for text in sentences_of(root) if 5 < len(text) < 200)
    return any(chances(text)["empty"] >= VERY_SURE for text in texts)


def kind_of(root) -> str:
    """One of KINDS. "other" when nothing is sure, or when the page says too much to be only one of these."""
    texts = list(dict.fromkeys(sentences_of(root)))
    if sum(map(len, texts)) > SHORT:
        return "other"
    proofs = dict.fromkeys(KINDS, 0)
    for text in texts:
        kind, chance = max(chances(text).items(), key=lambda pair: pair[1])
        if chance >= SURE:
            proofs[kind] += chance
    del proofs["other"]
    kind = max(proofs, key=proofs.get)
    return kind if proofs[kind] > SHARE * len(texts) else "other"
