#!/usr/bin/env python3
"""Rank opening lines, headlines, titles and subject lines by what real people clicked.

The judge was trained on headline experiments from the Upworthy Research Archive, where the same story went out with different
words to random visitors. It learned from one part of the archive and was then tested on experiments it had never seen. The
score of that test is in hook_judge.json, next to the weights.

It knows which words made people stop. It doesn't know whether the line is true, fits the brand, or whether the piece keeps
its promise. Use it to compare lines you would be proud of, never to pick one you wouldn't.

    python experience/hook_judge.py "First line" "Second line" "Third line"
"""
from __future__ import annotations

import json
import math
import re
import sys
from functools import lru_cache
from pathlib import Path

HYPE = r"\b(?:amazing|incredible|awesome|unbelievable|epic|insane|mind[- ]?blowing|brilliant|genius|stunning|perfect(?:ly)?|powerful|beautiful(?:ly)?|best|greatest)\b"
NEGATIVE = (r"\b(?:wrong|worst|bad|sad|hate\w*|kill\w*|dead|death|die[sd]?|dying|fail\w*|lost|lose|losing|lie[sd]?|lying|fear\w*|scar(?:y|ed|es)|hurt\w*|pain\w*|cry\w*|cried|ugly|"
            r"sick\w*|terribl\w*|horribl\w*|awful|disgust\w*|shame\w*|angry|anger|abus\w*|attack\w*|threat\w*|poor|poverty|crisis|danger\w*|broke\w*|suffer\w*|victim\w*|bull(?:y|ied)\w*|"
            r"rap(?:e|ed|ist)|war|racis\w*|never|nobody|don't|can't|won't|isn't|didn't|doesn't|not)\b")
SIGNS = {
    "has_number": r"\d", "is_question": r"\?", "speaks_to_you": r"\b(?:you|your|you're|you'll|yourself)\b", "first_person": r"\b(?:i|i'm|my|me|we|our|us)\b",
    "a_person": r"\b(?:he|she|his|her|him|man|woman|girl|boy|guy|mom|dad|mother|father|kid|kids|son|daughter|wife|husband|teen\w*|child|children)\b",
    "points_at_something_hidden": r"\b(?:this|these|here's|here is|what happen\w*|what he|what she|what they|the reason|find out|wait (?:until|till)|the one thing|next)\b",
    "turn": r"\b(?:but|until|then|instead|except|turns out|yet)\b", "hype_words": HYPE, "asks_to_watch": r"\b(?:watch|see|look|listen)\b", "why_or_how": r"\b(?:why|how)\b",
    "two_sentences": r"[.!?]\s+\S", "exclamation": r"!", "starts_with_a_person_or_this": r"^(?:he|she|they|i|a|this)\b", "a_length_of_time": r"\b(?:minute|second|day|year|week|hour|today|night|morning)s?\b",
}
PLAIN = {
    "has_number": "a number", "is_question": "it is a question", "speaks_to_you": "speaks to the viewer", "first_person": "first person", "a_person": "a real person in it",
    "points_at_something_hidden": "points at something not yet shown", "turn": "a turn in the sentence", "hype_words": "a hype word", "asks_to_watch": "asks them to watch or look", "why_or_how": "why or how",
    "two_sentences": "two sentences", "exclamation": "an exclamation mark", "starts_with_a_person_or_this": "opens on a person or 'this'", "a_length_of_time": "a length of time", "negative_count": "negative words",
    "words_per_10": "its length", "very_short": "fewer than 9 words", "very_long": "more than 18 words", "long_words": "long words",
}


def signs(line: str) -> dict[str, float]:
    line = str(line).replace("\u2019", "'")
    words = re.findall(r"[A-Za-z0-9']+", line)
    found = {name: float(bool(re.search(pattern, line, re.I))) for name, pattern in SIGNS.items()}
    n = len(words)
    return {**found, "negative_count": float(min(4, len(re.findall(NEGATIVE, line, re.I)))), "words_per_10": n / 10, "very_short": float(n < 9), "very_long": float(n > 18),
            "long_words": sum(map(len, words)) / max(1, n)}


def terms(line: str) -> set[str]:
    words = re.findall(r"\b[\w']+\b", str(line).replace("\u2019", "'").lower())
    return {*words, *(f"{a} {b}" for a, b in zip(words, words[1:]))}


@lru_cache(maxsize=1)
def model() -> dict:
    return json.loads(Path(__file__).with_name("hook_judge.json").read_text(encoding="utf-8"))


def score(line: str) -> tuple[float, list[tuple[str, float]]]:
    """The raw score, and what moved it the most."""
    judge, found = model(), signs(line)
    parts = [(PLAIN[name], weight * (found[name] - mean) / spread) for name, (weight, mean, spread) in judge["signs"].items()
             if found[name] or name in {"words_per_10", "long_words"}]
    absent = sum(weight * -mean / spread for name, (weight, mean, spread) in judge["signs"].items() if not found[name] and name not in {"words_per_10", "long_words"})
    parts += [(f"'{term}'", judge["words"][term]) for term in terms(line) if term in judge["words"]]
    return sum(value for _, value in parts) + absent, sorted(parts, key=lambda p: -abs(p[1]))


def _reasons(parts: list[tuple[str, float]], side: int) -> list[str]:
    """The habits first, because they carry over to other subjects. Single words come after them."""
    moved = [name for name, value in parts if value * side > 0.05]
    return ([n for n in moved if not n.startswith("'")][:3] + [n for n in moved if n.startswith("'")][:3])[:5]


def chance(a: float, b: float) -> float:
    """How often a line with score a beats one with score b, among experiments that had a clear winner."""
    return 1 / (1 + math.exp(-model()["steepness"] * (a - b)))


def rank(lines: list[str]) -> dict:
    lines = list(dict.fromkeys(line.strip() for line in lines if line.strip()))
    if len(lines) < 2:
        raise ValueError("Give at least two different lines. Ten very different ones is better.")
    scored = {line: score(line) for line in lines}
    order = sorted(lines, key=lambda line: -scored[line][0])
    out = []
    for line in order:
        value, why = scored[line]
        others = [chance(value, scored[o][0]) for o in lines if o != line]
        out.append({"line": line, "beats_the_others_pct": round(100 * sum(others) / len(others)), "helped_by": _reasons(why, 1), "hurt_by": _reasons(why, -1)})
    top = chance(scored[order[0]][0], scored[order[1]][0])
    judge = model()
    return {"ranking": out, "first_vs_second_pct": round(100 * top), "clear_winner": top >= 0.65,
            "trust": f"Tested on {judge['tested_on_pairs']:,} unseen pairs with a clear winner, it named the winner {judge['accuracy_pct']:g}% of the time. A coin gets 50%. "
                     f"With near ties included it is {judge['accuracy_on_every_pair_pct']:g}%. "
                     "The data is English headlines from one US news site, 2013 to 2015. Treat it as one experienced voice in the room, not the decision. Never choose a line the piece can't pay off."}


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    print(json.dumps(rank(sys.argv[1:]), indent=1, ensure_ascii=False))
