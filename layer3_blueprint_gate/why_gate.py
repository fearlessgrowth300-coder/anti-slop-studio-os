#!/usr/bin/env python3
"""LAW 1: the Why-Gate.

Every video cut, 3D object and script paragraph needs a human_reason. It is enforced twice:

    enforce()      before making: raises WhyGateError if the plan is incomplete or a reason is vague
    unexplained()  after making: compares the finished work with the plan, and lists every cut, object
                   and paragraph that nobody gave a reason for

Vagueness is measured by rules, not by an AI. It catches empty and copied reasons. A reason can still be specific and
wrong, which is what the critic is for.

    python layer3_blueprint_gate/why_gate.py blueprint.json      check a plan by hand
"""
from __future__ import annotations

import json
import re
import sys
from difflib import SequenceMatcher
from fnmatch import fnmatchcase
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from layer1_psychology.subtext_scanner import check_reading  # noqa: E402

SCHEMA_PATH = ROOT / "layer3_blueprint_gate" / "blueprint_schema.json"
VAULTS = {
    "video_editing": ROOT / "layer2_veteran_vaults" / "video_editing_pro.json",
    "blender_3d": ROOT / "layer2_veteran_vaults" / "blender_3d_game.json",
    "viral_script": ROOT / "layer2_veteran_vaults" / "viral_script_pro.json",
}


class WhyGateError(ValueError):
    """The blueprint was refused. problems holds every reason, so they can all be fixed in one go."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("WHY-GATE: blueprint refused. Rethink these before making anything:\n- " + "\n- ".join(problems))


def load_vault(topic: str) -> dict:
    return json.loads(VAULTS[topic].read_text(encoding="utf-8"))


def vague(reason: str, gate: dict) -> str | None:
    """Say why a human_reason is too vague, or return None."""
    low = reason.lower()
    phrase = next((p for p in gate["empty_reasons"] if p in low), None)
    if phrase:
        return f"says \"{phrase}\", which would fit any piece"
    empty = set(gate["empty_words"])
    solid = {w for w in re.findall(r"[a-z']+", low) if len(w) > 2 and w not in empty}
    if len(solid) < gate["min_solid_words"]:
        return f"is vague: only {len(solid)} words in it say anything specific to this piece ({', '.join(sorted(solid)) or 'none'})"
    return None


def review(blueprint: dict, job: dict) -> list[str]:
    """Every reason the blueprint can't be approved. An empty list means it passes."""
    from jsonschema import Draft202012Validator

    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    gate = schema["x-gate"]
    errors = sorted(Draft202012Validator(schema).iter_errors(blueprint), key=lambda e: [str(p) for p in e.path])
    if errors:
        return [f"{'.'.join(map(str, e.path)) or 'blueprint'}: {e.message[:220]}" for e in errors[:15]]

    problems = []
    topics = blueprint["topics"]
    missing = set(job["topics"]) - set(topics)
    if missing:
        problems.append(f"topics must include {', '.join(sorted(missing))}.")

    sub = blueprint["subtext"]
    if SequenceMatcher(None, sub["literal_ask"].lower(), sub["real_ask"].lower()).ratio() > 0.8:
        problems.append("subtext.real_ask repeats literal_ask. Say what they want to happen underneath the request.")
    problems += check_reading(sub["channels"], job.get("media"))

    moves = blueprint["moves"]
    kinds = {m["kind"] for m in moves}
    if "blender_3d" in topics and "object" not in kinds:
        problems.append("A 3D blueprint needs a move with kind 'object' for each object in the scene.")
    if "viral_script" in topics and "paragraph" not in kinds:
        problems.append("A script blueprint needs a move with kind 'paragraph' for each paragraph.")

    rules = {t: {r["id"] for r in load_vault(t)["rules"]} for t in topics}
    known = set().union(*rules.values())
    cited: set[str] = set()
    seen: list[str] = []
    total = blueprint["specs"].get("total_seconds")
    for i, move in enumerate(moves):
        name = f"moves.{i} ({move['kind']})"
        reason = move["human_reason"].lower().strip()
        fault = vague(reason, gate)
        if fault:
            problems.append(f"{name}: human_reason {fault}. Say what a person feels or understands here that they would miss without it.")
        if SequenceMatcher(None, reason, move["how"].lower()).ratio() > gate["reason_how_overlap_max"]:
            problems.append(f"{name}: human_reason and how say the same thing. One is the reason, the other is the method.")
        twin = next((j for j, other in enumerate(seen) if SequenceMatcher(None, reason, other).ratio() > gate["reason_copy_max"]), None)
        if twin is not None:
            problems.append(f"{name}: human_reason is a copy of moves.{twin}. Each one needs its own reason.")
        seen.append(reason)
        unknown = set(move["rule_refs"]) - known
        if unknown:
            problems.append(f"{name}: {', '.join(sorted(unknown))} is not a rule in the loaded rulebooks. Cite rules, not ban-list items.")
        cited |= set(move["rule_refs"])
        if total and move["at_seconds"] > total:
            problems.append(f"{name}: at_seconds is after the end of the piece ({total}s).")
        if move["kind"] == "object" and len(re.sub(r"[*?\[\]]", "", move["object_name"])) < 3:
            problems.append(f"{name}: object_name '{move['object_name']}' is too broad. Name the object, or a real group such as 'Rock*'.")
    for topic, ids in rules.items():
        if len(cited & ids) < gate["min_rules_cited_per_topic"]:
            problems.append(f"Use at least {gate['min_rules_cited_per_topic']} different {topic} rules across the moves (found {len(cited & ids)}).")

    if "viral_script" in topics:
        hook = blueprint["attention"]["hook"].lower()
        for item in load_vault("viral_script")["banned_phrases"]:
            if item.get("severity") != "warn" and item["phrase"] in hook:
                problems.append(f"attention.hook uses \"{item['phrase']}\". Instead: {item['instead']}.")
    for i, hold in enumerate(blueprint["specs"].get("intentional_holds", [])):
        if hold["end"] <= hold["start"]:
            problems.append(f"specs.intentional_holds.{i}: end must be after start.")
        elif total and hold["end"] - hold["start"] > total / 2:
            problems.append(f"specs.intentional_holds.{i} covers more than half the piece. Holds are exceptions.")
    return problems


def enforce(blueprint: dict, job: dict) -> None:
    """Raise WhyGateError unless the blueprint passes. Nothing may be made before this returns."""
    problems = review(blueprint, job)
    if problems:
        raise WhyGateError(problems)


def unexplained(report: dict, blueprint: dict) -> list[str]:
    """Compare finished work with the plan. Each entry is something made without a human_reason, or planned and not there."""
    moves = blueprint["moves"]
    gate = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))["x-gate"]
    remedy = "Remove it, or give it a human_reason in an updated blueprint."
    found = []
    if report["kind"] == "video":
        planned = [m["at_seconds"] for m in moves if m["kind"] == "cut"]
        found = [f"The cut at {cut:.1f}s has no human_reason. {remedy}" for cut in report["cuts"]
                 if not any(abs(cut - p) <= gate["cut_tolerance_s"] for p in planned)]
        # Detection can miss a cut between two similar shots, so a missing one is a warning.
        report["warnings"] += [f"The planned cut at {p:g}s was not detected." for p in planned
                               if not any(abs(cut - p) <= gate["cut_tolerance_s"] for cut in report["cuts"])]
    elif report["kind"] == "blender":
        names = [m["object_name"] for m in moves if m["kind"] == "object"]
        found = [f"The object '{o['name']}' has no human_reason. {remedy}" for o in report.get("objects", [])
                 if not any(fnmatchcase(n, pattern) for n in [o["name"], *o["groups"]] for pattern in names)]
        found += [f"The planned object '{pattern}' is not in the scene. Add it, or take it out of the blueprint." for pattern in dict.fromkeys(names)
                  if not any(fnmatchcase(n, pattern) for o in report.get("objects", []) for n in [o["name"], *o["groups"]])]
    elif report["kind"] == "script":
        planned = {m["paragraph"] for m in moves if m["kind"] == "paragraph"}
        found = [f"Paragraph {i} (\"{text[:50]}\") has no human_reason. {remedy}" for i, text in enumerate(report["paragraphs"], 1) if i not in planned]
        absent = sorted(planned - set(range(1, len(report["paragraphs"]) + 1)))
        if absent:
            found.append(f"The blueprint plans paragraph {', '.join(map(str, absent))}, but the draft has {len(report['paragraphs'])}. Put an empty line "
                         "between paragraphs, or update the blueprint.")
    if len(found) > 8:
        found = found[:8] + [f"And {len(found) - 8} more without a human_reason."]
    return found


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    plan = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    try:
        enforce(plan, {"topics": plan.get("topics", [])})
    except WhyGateError as err:
        sys.exit(str(err))
    print("Approved.")
