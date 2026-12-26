#!/usr/bin/env python3
"""The studio's experience: how veterans decide, what large studies found, and what well-known work chose.

This is for thinking, not for obeying. The vaults hold rules. This holds judgement: the question to ask, what to look at, what
each option costs, and how to tell that you chose badly.

    python experience/library.py blender                          the playbook for one kind of work
    python experience/library.py --ask "the middle feels slow"    search everything
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
from collections import Counter
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHORT = {"video": "video_editing", "motion": "motion_graphics", "script": "viral_script", "blender": "blender_3d", "web": "full_stack_product", "marketing": "marketing_persuasion"}
NICK = {long: short for short, long in SHORT.items()}
STOP = set("a an the and or but of to in on for with is are was be it its this that these those my your our their i you we they he she do does did how what why when where which should can could would "
           "make made want need get have has not no so as at by from about into more very just some any one if than then too out up feel feels nobody people thing things my video videos ad ads".split())
# Words people use for the same worry. A match through one of these counts a little less than the word itself.
SAME = ["slow boring dull drag sag dead flat long tired boredom", "trust believe believable doubt proof prove credible sceptic honest", "tree forest grass copies copy many scatter crowd duplicate instance thousand hundred",
        "hook opening open first start intro beginning line", "drop leave left retention exit lose swipe", "end ending last finish final close", "fast speed quick pace rhythm tempo", "light lamp dark shadow bright",
        "price cost offer expensive cheap", "real realistic fake believable plastic", "button press click action act", "grainy noise noisy fireflies dots", "logo brand name", "funny joke humour laugh",
        "heavy weight weightless floaty impact hit", "sound audio music voice silence", "form field sign checkout", "simple plain clutter busy"]


@lru_cache(maxsize=None)
def _read(name: str) -> dict:
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def playbook(topic: str) -> dict:
    return _read(f"decisions/{SHORT.get(topic, topic)}.json")


def decision_ids(topics) -> set[str]:
    return {d["id"] for topic in topics for d in playbook(topic)["decisions"]}


def evidence(topics=None) -> list[dict]:
    return [e for e in _read("evidence.json")["evidence"] if not topics or set(topics) & set(e["domains"])]


def cases(topics=None) -> list[dict]:
    return [c for c in _read("cases.json")["cases"] if not topics or {NICK.get(t, t) for t in topics} & set(c["domains"])]


def patterns() -> dict:
    return _read("patterns.json")


def learned() -> list[dict]:
    """What learn.py found in the user's own material. Statistics only, kept on their computer."""
    folder = Path(os.environ.get("STUDIO_STATE_DIR") or Path.home() / ".anti-slop-studio") / "learned"
    found = []
    for file in sorted(folder.glob("*.json"))[:8]:
        try:
            found.append(json.loads(file.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return found


# ---------------------------------------------------------------------- search

def _words(text: str) -> list[str]:
    out = []
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        if word in STOP or len(word) < 2:
            continue
        word = re.sub(r"(?<=(?:ch|sh))es$|(?<=[sx])es$|(?<=[^s])s$", "", word) if len(word) > 3 else word
        for end in ("ing", "ed", "ly"):
            if word.endswith(end) and len(word) - len(end) >= 3:
                word = word[:-len(end)]
                break
        out.append(word)
    return out


def _flat(value) -> str:
    if isinstance(value, dict):
        return " ".join(_flat(v) for k, v in value.items() if k not in {"id", "url", "bpy", "domains", "year"})
    return " ".join(map(_flat, value)) if isinstance(value, list) else str(value)


@lru_cache(maxsize=1)
def _shelf() -> tuple[list[tuple[str, str | None, dict, Counter]], Counter]:
    books = [("decision", topic, d) for topic in NICK for d in playbook(topic)["decisions"]]
    books += [("evidence", None, e) for e in evidence()] + [("case", None, c) for c in cases()]
    books += [("blender feature", "blender_3d", m) for m in _read("blender_map.json")["map"]]
    shelf = []
    for kind, topic, item in books:
        counted = Counter(_words(_flat(item)))
        for key in ("question", "need", "reach_for", "finding", "borrow"):  # the heart of an entry counts more
            counted.update(_words(str(item.get(key, ""))) * 2)
        shelf.append((kind, topic, item, counted))
    return shelf, Counter(word for *_, counted in shelf for word in counted)


def ask(question: str, topics=None, limit: int = 6) -> list[dict]:
    """The entries that fit a question best. topics only moves them up, because good answers often come from another craft."""
    shelf, seen_in = _shelf()
    wanted = {w: 1.0 for w in _words(question)}
    for group in SAME:
        group = _words(group)
        if set(group) & set(wanted):
            for word in group:
                wanted.setdefault(word, 0.45)
    topics = {SHORT.get(t, t) for t in topics or []}
    average = sum(sum(c.values()) for *_, c in shelf) / len(shelf)
    ranked = []
    for kind, topic, item, counted in shelf:
        size = sum(counted.values())
        value = sum(weight * math.log(1 + (len(shelf) - seen_in[w] + 0.5) / (seen_in[w] + 0.5)) * counted[w] * 2.2 / (counted[w] + 1.2 * (0.25 + 0.75 * size / average)) for w, weight in wanted.items() if w in counted)
        home = {topic} if topic else {SHORT.get(d, d) for d in item.get("domains", [])}
        if value:
            ranked.append((value * (1.4 if topics & home else 1.0), kind, item))
    ranked.sort(key=lambda r: -r[0])
    return [{"kind": kind, **item} for value, kind, item in ranked[:limit] if value > ranked[0][0] * 0.25]


# --------------------------------------------------------------- what the AI is given

def _decision_text(d: dict) -> str:
    options = "\n".join(f"   - {o['choose']}. When: {o['when']}. Cost: {o['cost']}." for o in d["options"])
    return (f"{d['id']} {d['question']}\n   Look at: {'; '.join(d['look_at'])}\n{options}\n   Veteran: {d['think']}\n   You chose badly if: {'; '.join(d['tells'])}"
            + (f"\n   See {', '.join(d['evidence'])}" if d["evidence"] else ""))


FITS = {"transcript": {"viral_script", "video_editing", "marketing_persuasion"}, "video": {"video_editing", "motion_graphics", "marketing_persuasion"}, "blender": {"blender_3d"},
        "page": {"full_stack_product", "marketing_persuasion"}}


def _own_text(item: dict) -> str:
    text = f"{item['name']} ({item['pieces']} pieces): " + " ".join(item["lessons"][:6])
    for which in ("best", "weakest"):
        for piece in item.get(which, [])[:2]:
            text += f"\n   {which}, {piece['piece']}: " + ", ".join(f"{k} {v:g}" for k, v in piece.items() if k != "piece")
    return text


def brief(topics: list[str], message: str = "") -> str:
    """Everything gate 2 adds for judgement: the playbooks, the evidence that belongs to them and the cases that fit this request."""
    parts = []
    for topic in topics:
        parts.append(f"## HOW A VETERAN DECIDES: {topic}\nQuestions, not rules. Work through the ones that matter for this request.\n" + "\n".join(map(_decision_text, playbook(topic)["decisions"])))
    parts.append("## WHAT LARGE STUDIES FOUND\n" + "\n".join(f"{e['id']} ({e['trust']}, {e['size']}) {e['finding']} So: {e['use_it_to']} Limit: {e['limits']}" for e in evidence(topics)))
    if set(topics) & {"viral_script", "marketing_persuasion", "video_editing"}:
        signs = patterns()["opening_lines"]
        parts.append("## WHAT MOVED CLICKS IN REAL HEADLINE TESTS\n" + "; ".join(f"{s['sign']} {s['change_in_clicks_pct']:+g}%" for s in signs["signs"] if s["verdict"] == "holds up")
                     + ". Not reliable: " + "; ".join(s["sign"] for s in signs["signs"] if s["verdict"] != "holds up") + f".\n{signs['lesson']}")
    near = [c for c in ask(message or " ".join(topics), topics, 60) if c["kind"] == "case" and {NICK[t] for t in topics} & set(c["domains"])][:4]
    near = near or cases(topics)[:4]
    parts.append("## WHAT OTHERS CHOSE (borrow the thinking, never the work)\n" + "\n".join(
        f"{c['work']} ({c['year']}): {c['decision']}. The obvious choice was: {c['obvious_choice']}. Why it worked: {c['why_it_worked']}. Borrow: {c['borrow']}." for c in near))
    if "blender_3d" in topics:
        hits = [m for m in ask(message or "scene light material", topics, 60) if m["kind"] == "blender feature"][:6]
        parts.append("## BLENDER FEATURES THAT MAY FIT (ask look_up_experience for others)\n" + "\n".join(
            f"{m['need']}: {m['reach_for']}. {m['why']}. Instead of: {m['instead_of']}. Watch out: {m['watch_out']}. Code: {m['bpy']}" for m in hits))
    own = [_own_text(item) for item in learned() if item.get("lessons") and set(topics) & FITS[item.get("kind", "transcript")]]
    if own:
        parts.append("## LEARNED FROM THIS USER'S OWN MATERIAL (worth more than general findings)\n" + "\n".join(own))
    return "\n\n".join(parts)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--ask":
        print(json.dumps(ask(sys.argv[2]), indent=1, ensure_ascii=False))
    elif len(sys.argv) == 2 and (sys.argv[1] in SHORT or sys.argv[1] in NICK):
        print(brief([SHORT.get(sys.argv[1], sys.argv[1])]))
    else:
        sys.exit(__doc__)
