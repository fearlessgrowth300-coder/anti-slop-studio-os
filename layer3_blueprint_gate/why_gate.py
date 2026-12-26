#!/usr/bin/env python3
"""LAW 1: the Why-Gate.

Every video cut, main graphic, 3D object, paragraph and page section needs a human_reason. It is enforced twice:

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
    "video_editing": ROOT / "veteran_vaults" / "video_editing_pro.json",
    "blender_3d": ROOT / "veteran_vaults" / "blender_3d_game.json",
    "viral_script": ROOT / "veteran_vaults" / "viral_script_pro.json",
    "motion_graphics": ROOT / "veteran_vaults" / "motion_graphics_pro.json",
    "full_stack_product": ROOT / "veteran_vaults" / "full_stack_product_pro.json",
    "marketing_persuasion": ROOT / "veteran_vaults" / "marketing_persuasion_pro.json",
}


class WhyGateError(ValueError):
    """The blueprint was refused. problems holds every reason, so they can all be fixed in one go."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("WHY-GATE: blueprint refused. Rethink these before making anything:\n- " + "\n- ".join(problems))


def load_vault(topic: str) -> dict:
    return json.loads(VAULTS[topic].read_text(encoding="utf-8"))


def citable(vault: dict) -> set[str]:
    """Everything an action may cite: every law or rule with an id, wherever it sits in the vault, and the ids in law_ids."""
    found = set(vault.get("law_ids", {}))
    stack = list(vault.values())
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            if "id" in item and "rule" in item:
                found.add(item["id"])
            stack += item.values()
        elif isinstance(item, list):
            stack += item
    return found


def gate_settings() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))["x-gate"]


def banned_in(text: str, vault: dict) -> list[str]:
    """Clichés from the vault's ban list that a plan intends to use. Saying what to avoid is fine: 'no stock footage' passes."""
    found = [(re.escape(item).replace(r"\ ", r"[\s,]+"), item) for item in vault.get("anti_slop_ban_list", [])]
    found += [(item["regex"], item["problem"]) for item in vault.get("plan_ban_patterns", [])]
    hits = []
    for pattern, name in found:
        for match in re.finditer(pattern, text, re.I):
            if not re.search(r"\b(?:no|not|never|without|avoid\w*|instead of|rather than|don't|isn't|nor)\b[^.!?]{0,25}$", text[:match.start()], re.I):
                hits.append(name)
                break
    return hits


def is_video_ad(topics) -> bool:
    return "marketing_persuasion" in topics and bool({"video_editing", "motion_graphics"} & set(topics))


def departures(blueprint: dict) -> set[str]:
    """Studio defaults that this plan breaks on purpose, each with a reason and something else that holds the viewer."""
    return {d["rule"] for d in blueprint["specs"].get("departures", [])}


def ad_problems(blueprint: dict) -> list[str]:
    """By default a paid video shows the product at once and ends on something to press. A plan may depart from that, but not by accident."""
    specs, limits = blueprint["specs"], load_vault("marketing_persuasion")["limits"]
    free = departures(blueprint)
    seen, button, total = specs.get("product_seen_at"), specs.get("cta_from"), specs.get("total_seconds")
    problems = []
    if seen is None:
        problems.append("specs.product_seen_at is missing. Say at which second the product is first seen working.")
    elif seen > limits["ad_product_seen_max_s"] and "MKT-07" not in free:
        problems.append(f"The product is first seen working at {seen:g}s. In an ad that normally has to happen by {limits['ad_product_seen_max_s']:g}s (MKT-07). Open with the result, or "
                        "add MKT-07 to specs.departures and say what holds a stranger until then.")
    if button is None:
        problems.append("specs.cta_from is missing. Say at which second the final button appears.")
    elif total and total - button < limits["ad_cta_hold_min_s"] and "MKT-09" not in free:
        problems.append(f"The button is only on screen for {max(0, total - button):g}s. Hold it for at least {limits['ad_cta_hold_min_s']:g}s (MKT-09).")
    return problems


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

    moves = blueprint["actions"]
    kinds = {m["kind"] for m in moves}
    for topic, kind, what in (("blender_3d", "object", "object in the scene"), ("viral_script", "paragraph", "paragraph"), ("marketing_persuasion", "paragraph", "paragraph"),
                              ("full_stack_product", "section", "section of the page"), ("motion_graphics", "graphic", "main graphic")):
        shown_as_video = topic == "marketing_persuasion" and {"video_editing", "motion_graphics", "full_stack_product"} & set(topics)
        if topic in topics and kind not in kinds and not shown_as_video:
            problems.append(f"This blueprint needs an action with kind '{kind}' for each {what}.")
    if re.search(r"\blinear\b", blueprint["specs"].get("easing", ""), re.I):
        problems.append("specs.easing is linear. Law MG-01 forbids it. Use a curve that arrives fast and settles.")

    if is_video_ad(topics):
        problems += ad_problems(blueprint)
    for d in blueprint["specs"].get("departures", []):
        for field in ("human_reason", "what_holds_them"):
            fault = vague(d[field], gate)
            if fault:
                problems.append(f"specs.departures ({d['rule']}): {field} {fault}. Breaking a default is a bet. Name what you win and what keeps people there.")

    if len({m["step_id"] for m in moves}) < len(moves):
        problems.append("Every action needs its own step_id.")

    vaults = {t: load_vault(t) for t in topics}
    rules = {t: citable(v) for t, v in vaults.items()}
    known = set().union(*rules.values())
    cited: set[str] = set()
    seen: list[str] = []
    total = blueprint["specs"].get("total_seconds")
    for i, move in enumerate(moves):
        name = f"actions.{i} ({move['kind']})"
        reason = move["human_reason"].lower().strip()
        fault = vague(reason, gate)
        if fault:
            problems.append(f"{name}: human_reason {fault}. Say what a person feels or understands here that they would miss without it.")
        if SequenceMatcher(None, reason, move["how"].lower()).ratio() > gate["reason_how_overlap_max"]:
            problems.append(f"{name}: human_reason and how say the same thing. One is the reason, the other is the method.")
        twin = next((j for j, other in enumerate(seen) if SequenceMatcher(None, reason, other).ratio() > gate["reason_copy_max"]), None)
        if twin is not None:
            problems.append(f"{name}: human_reason is a copy of actions.{twin}. Each one needs its own reason.")
        seen.append(reason)
        unknown = set(move["rule_refs"]) - known
        if unknown:
            problems.append(f"{name}: {', '.join(sorted(unknown))} is not a rule or law in the loaded vaults. Cite rules or law_ids, not ban-list items.")
        if move["kind"] == "cut" and not any(r.startswith("VE-M") for r in move["rule_refs"]):
            problems.append(f"{name}: a cut has to say which Murch priority it serves. Add one of VE-M1 (emotion, 51%) to VE-M6 (3D continuity, 4%).")
        for vault in vaults.values():
            for cliche in banned_in(f"{move['action_description']}. {move['how']}", vault):
                problems.append(f"{name}: BANNED CLICHÉ: {cliche}. Remove it and redesign.")
        cited |= set(move["rule_refs"])
        if total and move["at_seconds"] > total:
            problems.append(f"{name}: at_seconds is after the end of the piece ({total}s).")
        if move["kind"] == "object" and len(re.sub(r"[*?\[\]]", "", move["object_name"])) < 3:
            problems.append(f"{name}: object_name '{move['object_name']}' is too broad. Name the object, or a real group such as 'Rock*'.")
        if move["kind"] == "section" and move["selector"].strip().lower() in {"*", "html", "body", "main", "div", "section", "#root", "#app", "#__next"}:
            problems.append(f"{name}: selector '{move['selector']}' is too broad. Point at one section, such as '#pricing'.")
    for topic, ids in rules.items():
        if len(cited & ids) < gate["min_rules_cited_per_topic"]:
            problems.append(f"Use at least {gate['min_rules_cited_per_topic']} different {topic} rules or laws across the actions (found {len(cited & ids)}).")

    if "viral_script" in topics:
        hook = blueprint["three_second_hook"].lower()
        for item in load_vault("viral_script")["banned_phrases"]:
            if item.get("severity") != "warn" and item["phrase"] in hook:
                problems.append(f"three_second_hook uses \"{item['phrase']}\". Instead: {item['instead']}.")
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
    moves = blueprint["actions"]
    gate = gate_settings()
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
    elif report["kind"] == "web":
        found = [f"The section '{s['name']}' (\"{s['text'][:40]}\") has no human_reason. {remedy}" for s in report["sections"] if not s["planned"]]
        met = {q for s in report["sections"] for q in s["planned"]}
        found += [f"The planned section '{m['selector']}' is not a section on the page. Check the selector, or take it out of the blueprint."
                  for m in moves if m["kind"] == "section" and m["selector"] not in met]
    elif report["kind"] in {"script", "copy"}:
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
