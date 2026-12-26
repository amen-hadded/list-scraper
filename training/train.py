"""
Trains the small model that says what a page without any list is: see list_scraper/kinds.py

    python training/train.py            trains it, and writes list_scraper/kinds.json
    python training/train.py --check    measures it on sentences that it has not seen

It learns from phrases.txt only. It needs numpy and scipy, which the model itself does not.
"""

import base64
import json
import random
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.sparse import csr_matrix

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
from list_scraper.kinds import FILE, KINDS, SIZE, features  # noqa: E402

TURNS, KEEP_SMALL = 150, 1e-5
PAIRS = 2           # sentences are also joined two by two, as they often are in a paragraph
WORTH_OF_OTHER = 3  # to say nothing is better than to be wrong


def read_phrases() -> dict:
    """{(language, kind): [sentences]}"""
    known = {}
    for line in (HERE / "phrases.txt").read_text(encoding="utf-8").splitlines():
        found = re.match(r"(\w\w) (\w+): (.+)", line)
        if found:
            known[found[1], found[2]] = [sentence.strip() for sentence in found[3].split(" | ")]
    return known


def make_examples(phrases: dict, chance: random.Random) -> list:
    """[(text, number of its kind)]"""
    examples = []
    for (language, kind), mine in phrases.items():
        usual = phrases.get((language, "other"), [])
        for sentence in mine:
            examples.append((sentence, KINDS.index(kind)))
            for _ in range(PAIRS):
                # With another of the same kind, or with what any page says
                other = chance.choice(mine if kind == "other" or chance.random() < 0.6 or not usual else usual)
                examples.append((". ".join(chance.sample([sentence, other], 2)), KINDS.index(kind)))
    return examples


def table_of(texts: list) -> csr_matrix:
    known = [features(text) for text in texts]
    ends = np.cumsum([0] + [len(one) for one in known])
    return csr_matrix((np.array([value for one in known for value in one.values()], np.float32),
                       np.array([place for one in known for place in one], np.int32), ends), shape=(len(texts), SIZE))


def train(examples: list) -> tuple:
    """(start, weights) of a softmax regression"""
    table, kinds = table_of([text for text, _ in examples]), np.array([kind for _, kind in examples])
    turned, wanted = table.T.tocsr(), np.eye(len(KINDS), dtype=np.float32)[kinds]
    # The rare kinds count as much as the others
    worth = len(kinds) / len(KINDS) / np.bincount(kinds, minlength=len(KINDS))
    worth[0] *= WORTH_OF_OTHER
    worth = (worth[kinds] / worth[kinds].sum()).astype(np.float32)[:, None]
    lines = np.arange(len(kinds))

    def loss(known: np.ndarray) -> tuple:
        """How wrong the model is, and which way to go to be less so"""
        known = known.reshape(SIZE + 1, len(KINDS)).astype(np.float32)
        weights, start = known[:-1], known[-1]
        sums = table @ weights + start
        sums -= sums.max(1, keepdims=True)
        powers = np.exp(sums)
        total = powers.sum(1, keepdims=True)
        gap = (powers / total - wanted) * worth
        value = -float((worth[:, 0] * (sums[lines, kinds] - np.log(total[:, 0]))).sum()) + KEEP_SMALL / 2 * float((weights ** 2).sum())
        return value, np.vstack([turned @ gap + KEEP_SMALL * weights, gap.sum(0)]).astype(np.float64).ravel()

    found = minimize(loss, np.zeros((SIZE + 1) * len(KINDS)), jac=True, method="L-BFGS-B", options={"maxiter": TURNS})
    known = found.x.reshape(SIZE + 1, len(KINDS))
    return known[-1], known[:-1]


def check(phrases: dict, parts: int = 5) -> None:
    """Hides one sentence in five, trains with the others, then asks for the hidden ones"""
    chance, right, asked, said = random.Random(1), defaultdict(int), defaultdict(int), defaultdict(int)
    order = {key: chance.sample(mine, len(mine)) for key, mine in phrases.items()}
    for part in range(parts):
        seen = {key: [one for i, one in enumerate(mine) if i % parts != part] for key, mine in order.items()}
        hidden = [(one, KINDS.index(key[1])) for key, mine in order.items() for i, one in enumerate(mine) if i % parts == part]
        start, weights = train(make_examples({key: mine for key, mine in seen.items() if mine}, random.Random(part)))
        for guess, (_, kind) in zip((table_of([text for text, _ in hidden]) @ weights + start).argmax(1), hidden):
            asked[kind] += 1
            said[int(guess)] += 1
            right[kind] += guess == kind
    for number, kind in enumerate(KINDS):
        print(f"{kind:8} found {right[number]:3} of {asked[number]:3} ({right[number] / asked[number]:.0%}), "
              f"right {right[number]:3} times out of {said[number]:3} ({right[number] / max(1, said[number]):.0%})")
    print(f"all      {sum(right.values())} of {sum(asked.values())} ({sum(right.values()) / sum(asked.values()):.0%})")


def save(start: np.ndarray, weights: np.ndarray) -> None:
    steps, lines = [], []
    for line in weights.T:  # one byte for each weight is enough
        step = float(np.abs(line).max()) / 127
        steps.append(round(step, 6))
        lines.append(base64.b64encode(np.round(line / step).astype(np.int8).tobytes()).decode())
    text = json.dumps({"start": [round(float(one), 4) for one in start], "steps": steps, "weights": lines}, indent=1)
    FILE.write_text(text + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    known = read_phrases()
    if "--check" in sys.argv:
        check(known)
    else:
        save(*train(make_examples(known, random.Random(0))))
        print(f"{sum(map(len, known.values()))} sentences in {len({language for language, _ in known} - {'xx'})} languages: "
              f"{FILE.name}, {FILE.stat().st_size // 1024} KB")
