#!/usr/bin/env python3
"""The direction room: think in several ideas, picture each one, and let someone else choose.

It sits between gate 2 and gate 3. The maker brings at least three different directions, each played through second by second.
Code checks that they're really different and really pictured. Then a separate call, which doesn't know who wrote them or which
one the maker likes, compares them two at a time. The winner becomes the plan.

Unlike the critic at gate 5, the director may see the user's own taste: what they chose before, and why.

    python direction_room/direction_gate.py directions.json --topics video,marketing     check the form only
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from difflib import SequenceMatcher
from itertools import combinations
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))

from experience import hook_judge, library  # noqa: E402
from layer3_blueprint_gate import why_gate  # noqa: E402

FORM = HERE / "direction_form.json"
DIRECTOR = HERE / "creative_director.md"
MAX_ROUNDS = 3          # after this many sets, the best one is taken even if the director wants more
SAME_WORDS = 0.5        # two directions that share more of their words than this are one direction
LETTERS = "ABCD"
SMALL = set("a an the and or but of to in on at for with is are was it its this that they them we you he she his her their from by as be has have not no then into one who what when".split())


class DirectionError(ValueError):
    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("\n- ".join(["These directions can't go to the director yet:", *problems]))


def form_text() -> str:
    return ("## THE DIRECTION ROOM\nBefore any plan, bring three different answers to this request. Play each one in your head from the first second to the last, and write down what you see. "
            "Use the playbooks above for the decisions. A separate director chooses, and never learns which one you prefer.\n" + FORM.read_text(encoding="utf-8"))


def _content(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9']+", text.lower()) if len(w) > 2 and w not in SMALL}


def _story(d: dict) -> str:
    return " ".join([d["idea"], d["opening"], *(b["see"] for b in d["beats"])])


def overlap(a: str, b: str) -> float:
    one, two = _content(a), _content(b)
    return len(one & two) / max(1, min(len(one), len(two)))


def check(data: dict, topics: list[str]) -> list[str]:
    """Every reason the set can't go to the director. Empty means it can."""
    from jsonschema import Draft202012Validator

    errors = sorted(Draft202012Validator(json.loads(FORM.read_text(encoding="utf-8"))).iter_errors(data), key=lambda e: [str(p) for p in e.path])
    if errors:
        return [f"{'.'.join(map(str, e.path)) or 'directions'}: {e.message[:200]}" for e in errors[:12]]
    problems, ideas = [], data["directions"]
    gate = why_gate.gate_settings()
    known = library.decision_ids(topics)

    pulls = [d["pull"] for d in ideas]
    if len(set(pulls)) < len(pulls):
        problems.append(f"Two directions use the same pull ({', '.join(sorted({p for p in pulls if pulls.count(p) > 1}))}). Each one has to hold people by a different force.")
    for one, two in combinations(ideas, 2):
        shared = overlap(_story(one), _story(two))
        if shared > SAME_WORDS or SequenceMatcher(None, one["idea"].lower(), two["idea"].lower()).ratio() > 0.75:
            problems.append(f"'{one['name']}' and '{two['name']}' are the same idea in other words. Start one again from a different person, place or moment.")
        elif overlap(one["opening"], two["opening"]) > 0.7:
            problems.append(f"'{one['name']}' and '{two['name']}' open the same way. People would see one video twice.")

    for d in ideas:
        name = f"'{d['name']}'"
        for field in ("idea", "bet"):
            fault = why_gate.vague(d[field], gate)
            if fault:
                problems.append(f"{name}: {field} {fault}.")
        times = [b["at"] for b in d["beats"]]
        if times != sorted(times) or len(set(times)) < len(times):
            problems.append(f"{name}: the beats have to run forward in time, each with its own second.")
        if times and times[0] > 1:
            problems.append(f"{name}: the first beat is at {times[0]:g}s. Picture it from second 0, because that is where most people are lost.")
        thoughts = [b["viewer_thinks"].lower().strip() for b in d["beats"]]
        twins = [b for a, b in zip(thoughts, thoughts[1:]) if SequenceMatcher(None, a, b).ratio() > 0.85]
        if twins:
            problems.append(f"{name}: the viewer thinks the same thing twice in a row (\"{twins[0][:60]}\"). If their mind doesn't move, that beat is dead. Change it or cut it.")
        end = max(times, default=0)
        for spot in [d["first_value"], *d["exits"]]:
            if spot["at"] > end + 5 and spot["at"] > end * 1.5:
                problems.append(f"{name}: second {spot['at']:g} is after the end.")
                break
        for x in d["exits"]:
            if SequenceMatcher(None, x["why"].lower(), x["answer"].lower()).ratio() > 0.8:
                problems.append(f"{name}: the answer to the exit at {x['at']:g}s only repeats the problem.")
        unknown = sorted({c["id"] for c in d["decisions"]} - known)
        if unknown:
            problems.append(f"{name}: {', '.join(unknown)} is not in the playbooks for this job. Use ids such as {', '.join(sorted(known)[:3])}.")
        for topic in topics:
            if not {c["id"] for c in d["decisions"]} & library.decision_ids([topic]):
                problems.append(f"{name}: no decision from the {topic} playbook.")
        for c in d["decisions"]:
            if SequenceMatcher(None, c["chose"].lower(), c["instead_of"].lower()).ratio() > 0.85:
                problems.append(f"{name}: {c['id']} gives up nothing. Name the real option you turned down.")
        for topic in topics:
            for cliche in why_gate.banned_in(f"{d['opening']}. " + ". ".join(b["see"] for b in d["beats"]), why_gate.load_vault(topic)):
                problems.append(f"{name}: BANNED CLICHÉ: {cliche}.")
    return problems[:14]


def enforce(data: dict, topics: list[str]) -> None:
    problems = check(data, topics)
    if problems:
        raise DirectionError(problems)


# ------------------------------------------------------------------ the director

def packet(messages: list[str], psychology: dict | None, data: dict, taste: list[dict], topics: list[str], seed: str) -> tuple[str, dict[str, int]]:
    """What the director gets. The order is shuffled, so the maker's favourite can't be guessed from its place."""
    ideas = data["directions"]
    order = sorted(range(len(ideas)), key=lambda i: hashlib.sha256(f"{seed}:{i}:{ideas[i]['name']}".encode()).hexdigest())
    letters = {LETTERS[place]: index for place, index in enumerate(order)}
    keep = ("name", "idea", "opening", "beats", "first_value", "exits", "obvious_version")  # what they argue for it (bet, decisions, risk) stays out
    parts = ["<REQUEST>\n" + "\n".join(messages) + "\n</REQUEST>"]
    if psychology:
        parts.append(f"<VIEWER>\n{json.dumps(psychology, ensure_ascii=False, indent=1)}\n</VIEWER>")
    if taste:
        parts.append(f"<TASTE>\n{json.dumps(taste, ensure_ascii=False, indent=1)}\n</TASTE>")
    for letter, index in letters.items():
        parts.append(f"<DIRECTION letter=\"{letter}\">\n{json.dumps({k: ideas[index][k] for k in keep}, ensure_ascii=False, indent=1)}\n</DIRECTION>")
    spoken = {letter: _first_words(ideas[index]) for letter, index in letters.items()}
    if set(topics) & {"viral_script", "marketing_persuasion", "video_editing"} and all(spoken.values()) and len(set(spoken.values())) == len(spoken):
        ranked = hook_judge.rank(list(spoken.values()))
        by_line = {r["line"]: r["beats_the_others_pct"] for r in ranked["ranking"]}
        parts.append("<HOOK_NUMBERS>\n" + "\n".join(f"{letter}: \"{line}\" would beat the others {by_line[line]}% of the time" for letter, line in spoken.items()) + f"\n{ranked['trust']}\n</HOOK_NUMBERS>")
    return "\n\n".join(parts), letters


def _first_words(idea: dict) -> str:
    """The first line that is spoken or shown in quotes, if the opening has one."""
    for text in (idea["opening"], idea["beats"][0].get("hear", ""), idea["beats"][0]["see"]):
        quoted = re.search(r"[\"\u201c]([^\"\u201d]{12,160})[\"\u201d]", text) or re.search(r"(?<!\w)'([^']{12,160})'(?!\w)", text)
        if quoted:
            return quoted.group(1).strip()
    return ""


def read_choice(raw: str | dict, letters: dict[str, int], last_round: bool = False) -> dict:
    """Read the director's answer and count the pairs. The count decides, not a sentence at the end."""
    if isinstance(raw, str):
        found = re.search(r"\{.*\}", raw, re.S)
        try:
            raw = json.loads(found.group(0)) if found else None
        except json.JSONDecodeError:
            raw = None
    if not isinstance(raw, dict):
        raise ValueError("The director did not return JSON.")
    wins = dict.fromkeys(letters, 0)
    reasons: dict[frozenset, tuple[str, str]] = {}
    for p in raw.get("pairs") or []:
        pair, winner, because = frozenset(re.findall(r"[A-D]", str(p.get("pair", "")).upper())), str(p.get("winner", "")).strip().upper(), str(p.get("because", "")).strip()
        if len(pair) == 2 and pair <= set(letters) and winner in pair and len(because.split()) >= 4 and pair not in reasons:
            reasons[pair] = (winner, because)
            wins[winner] += 1
    missing = [f"{a}{b}" for a, b in combinations(sorted(letters), 2) if frozenset((a, b)) not in reasons]
    if missing:
        raise ValueError(f"The director has to compare {', '.join(missing)} and give a reason.")
    walks = raw.get("walks") or {}
    stay = {}
    for letter in letters:
        walk = walks.get(letter)
        if not isinstance(walk, dict) or len(str(walk.get("because", "")).split()) < 3:
            raise ValueError(f"The director has to say where they would leave {letter}, and why.")
        stay[letter] = float(walk["leaves_at"]) if isinstance(walk.get("leaves_at"), (int, float)) else 1e9
    best = max(letters, key=lambda x: (wins[x], stay[x]))  # a circle of wins goes to the one that held longest
    refused = raw.get("make_one") is False and not last_round
    return {"refused": refused, "missing": str(raw.get("missing", "")).strip(), "index": letters[best], "wins": wins[best],
            "because": [why for winner, why in reasons.values() if winner == best], "leaves": {letters[x]: str(walks[x]["because"]) for x in letters},
            "leaves_at": {letters[x]: (stay[x] if stay[x] < 1e9 else None) for x in letters}, "steal": str(raw.get("steal", "")).strip(), "fix_first": str(raw.get("fix_first", "")).strip(),
            "settled_for": raw.get("make_one") is False and last_round}


def chosen(data: dict, choice: dict, receipt: dict | None) -> dict:
    """What the job remembers about the choice."""
    ideas = data["directions"]
    return {"direction": ideas[choice["index"]], "others": [{"name": d["name"], "idea": d["idea"], "left_because": choice["leaves"].get(i, "")} for i, d in enumerate(ideas) if i != choice["index"]],
            "because": choice["because"], "leaves_at": choice["leaves_at"].get(choice["index"]), "leaves_because": choice["leaves"].get(choice["index"], ""), "steal": choice["steal"],
            "fix_first": choice["fix_first"], "settled_for": choice["settled_for"], "judged_by": receipt}


def chosen_text(pick: dict) -> str:
    d = pick["direction"]
    out = [f"THE DIRECTOR CHOSE: {d['name']}", *(f"Because: {b}" for b in pick["because"])]
    when = f" at about {pick['leaves_at']:g}s" if pick["leaves_at"] is not None else ""
    out.append(f"Even so, the director would leave{when}: {pick['leaves_because']}. Solve that in the plan.")
    if pick["fix_first"]:
        out.append(f"Fix first: {pick['fix_first']}")
    if pick["steal"]:
        out.append(f"Take this from the others: {pick['steal']}")
    out += [f"Not chosen: {o['name']}. It lost them because: {o['left_because']}" for o in pick["others"]]
    if pick["settled_for"]:
        out.append("The director wasn't happy with any of them, even in the last round. Tell the user that the idea may be weak, and why.")
    receipt = pick["judged_by"]
    out.append(f"Chosen by a separate call ({receipt['by']}, model {receipt['model']}, call {receipt['call']})." if receipt else "Chosen by the maker itself, because STUDIO_CRITIC is set to host. Tell the user that.")
    return "\n".join(out)


def strays(blueprint: dict, pick: dict) -> str | None:
    """Say how a blueprint left the chosen direction, or None. Only the opening is held to it, because plans are allowed to grow."""
    opening = _content(pick["direction"]["opening"])
    first = sorted(blueprint["actions"], key=lambda a: a.get("at_seconds", a.get("paragraph", 0)) or 0)[:3]
    plan = _content(" ".join([blueprint["three_second_hook"], blueprint["emotional_north_star"], *(f"{a['action_description']} {a['how']}" for a in first)]))
    if len(opening & plan) >= min(3, len(opening)):
        return None
    return (f"The plan doesn't open the way the chosen direction does (\"{pick['direction']['opening'][:140]}\"). Build the plan on '{pick['direction']['name']}', or go back to choose_direction with new ideas.")


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[2] != "--topics":
        sys.exit(__doc__)
    try:
        enforce(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")), [library.SHORT.get(t, t) for t in sys.argv[3].split(",")])
    except DirectionError as err:
        sys.exit(str(err))
    print("Ready for the director.")
