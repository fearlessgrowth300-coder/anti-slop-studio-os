"""The surgical patch: a re-do may only touch what was flagged.

After a rejection, every flaw is matched to the step it belongs to. Those steps are open. All the others are locked, in the
blueprint and in the work itself, so fixing step 3 can't quietly break step 7.

The critic never sees the plan, so it can't name step ids. It says where the flaw is (a second, a paragraph, an object, a
section) and flagged_steps() does the matching. A flaw that can't be tied to one place opens everything.

What is compared in the finished work:
    scripts and copy   every paragraph, word for word
    Blender            every object: its mesh, position, movement and materials
    web pages          every section's HTML
    video              nothing. Exporting changes every frame, so only the blueprint is locked
"""
from __future__ import annotations

import re
from fnmatch import fnmatchcase


class SurgicalPatchError(ValueError):
    pass


def enforce_surgical_patch(previous_actions: list[dict], updated_actions: list[dict], flagged_step_ids: list[int], retime: bool = False) -> list[dict]:
    """Refuse a blueprint that changes, adds or removes a step nobody flagged.

    retime is for re-dos that come from a retention graph. Those often cut a stretch out or add a beat, so the other steps may slide in
    time. They still have to do the same thing for the same reason.
    """
    before = {a["step_id"]: a for a in previous_actions}
    after = {a["step_id"]: a for a in updated_actions}
    problems = []
    if retime:
        slide = {"at_seconds", "paragraph"}
        gone = set(before) - set(after) - set(flagged_step_ids)
        if gone:
            problems.append(f"step {sorted(gone)} was not flagged and is gone")
        if set(before) == set(after) and all(before[s] == after[s] for s in flagged_step_ids if s in before):
            problems.append(f"none of the flagged steps {flagged_step_ids} changed")
        before, after = ({s: {k: v for k, v in a.items() if k not in slide} for s, a in steps.items() if s not in flagged_step_ids} for steps in (before, after))
        flagged_step_ids = []
    elif set(before) != set(after):
        problems.append(f"steps can't be added or removed during a patch (added {sorted(set(after) - set(before))}, removed {sorted(set(before) - set(after))})")
    for step in sorted(set(before) & set(after)):
        if step not in flagged_step_ids and before[step] != after[step]:
            changed = sorted(k for k in {*before[step], *after[step]} if before[step].get(k) != after[step].get(k))
            problems.append(f"step {step} was not flagged and its {', '.join(changed)} changed")
    if not problems and not retime and all(before[s] == after[s] for s in flagged_step_ids if s in after):
        problems.append(f"none of the flagged steps {flagged_step_ids} changed")
    if problems:
        raise SurgicalPatchError("SURGICAL LOCK: " + "; ".join(problems) + (f". Only change {flagged_step_ids}." if flagged_step_ids else ". The other steps may move in time, but not change."))
    return updated_actions


def steps_around(actions: list[dict], spans: list[tuple[float, float]]) -> list[int]:
    """The steps that are on screen or being spoken during any of these stretches of time."""
    timed = sorted((a for a in actions if isinstance(a.get("at_seconds"), (int, float))), key=lambda a: a["at_seconds"])
    found = set()
    for start, end in spans:
        begun = [a["at_seconds"] for a in timed if a["at_seconds"] <= start]
        since = max(begun) if begun else 0
        found |= {a["step_id"] for a in timed if since <= a["at_seconds"] <= end}
    return sorted(found)


def _names(failure: dict) -> dict:
    at = failure.get("at")
    return at if isinstance(at, dict) else {}


def _step_for(failure: dict, actions: list[dict]) -> list[int]:
    """The steps one flaw belongs to. Empty when it isn't about one place."""
    at, where = _names(failure), str(failure.get("where", ""))
    paragraph = at.get("paragraph")
    if paragraph is None:
        found = re.search(r"\b(?:P|paragraph )(\d+)\b", where, re.I)
        paragraph = int(found.group(1)) if found else None
    if paragraph is not None:
        return [a["step_id"] for a in actions if a.get("paragraph") == paragraph]

    name = str(at.get("object") or "")
    objects = [a for a in actions if a["kind"] == "object"]
    hits = [a["step_id"] for a in objects if (name and fnmatchcase(name, a["object_name"])) or (not name and a["object_name"].strip("*").lower() in where.lower())]
    if hits:
        return hits

    section = str(at.get("section") or where)
    hits = [a["step_id"] for a in actions if a["kind"] == "section" and (a["selector"] == section or re.search(re.escape(a["selector"]) + r"(?![\w-])", section))]
    if hits:
        return hits

    second = at.get("seconds")
    if second is None:
        found = re.search(r"(\d+(?:\.\d+)?)\s*s\b", where)
        second = float(found.group(1)) if found else None
    timed = [a for a in actions if a["kind"] in {"cut", "graphic", "camera", "sound", "text", "effect", "pose", "light"}]
    if isinstance(second, (int, float)) and timed:
        # The step in force at that second is the latest one that has already started.
        started = [a["at_seconds"] for a in timed if a["at_seconds"] <= second + 0.25]
        if started:
            return [a["step_id"] for a in timed if a["at_seconds"] == max(started)]
    return []


def flagged_steps(failures: list[dict], actions: list[dict]) -> list[int]:
    """Match every flaw to its steps. Returns [] when any flaw is about the whole piece, which means nothing gets locked."""
    flagged: set[int] = set()
    for failure in failures:
        steps = _step_for(failure, actions)
        if not steps:
            return []
        flagged |= set(steps)
    return sorted(flagged) if len(flagged) < len(actions) else []


def part_keys(action: dict, parts: dict[str, str]) -> list[str]:
    """Which pieces of the finished work belong to a step."""
    if action["kind"] == "paragraph":
        return [f"paragraph:{action['paragraph']}"]
    if action["kind"] == "object":
        return [k for k in parts if k.startswith("object:") and fnmatchcase(k[7:], action["object_name"])]
    if action["kind"] == "section":
        return [f"section:{action['selector']}"]
    return []


def broken_locks(before: dict[str, str], after: dict[str, str], actions: list[dict], flagged: list[int]) -> list[str]:
    """Compare two versions of the work. Lists locked pieces that changed, or says that nothing flagged was changed."""
    if not flagged or not before:
        return []
    problems, touched, checkable = [], False, False
    for action in actions:
        keys = part_keys(action, {**before, **after})
        same = all(before.get(k) == after.get(k) for k in keys)
        if action["step_id"] in flagged:
            checkable = checkable or bool(keys)
            touched = touched or not same
        elif not same:
            # A piece shared with a flagged step is open, for example two steps about one object.
            shared = {k for a in actions if a["step_id"] in flagged for k in part_keys(a, {**before, **after})}
            changed = [k for k in keys if before.get(k) != after.get(k) and k not in shared]
            if changed:
                problems.append(f"step {action['step_id']} was not flagged, but {', '.join(changed[:3])} changed. Put it back exactly as it was.")
    if not problems and checkable and not touched:
        problems.append(f"The flagged steps {flagged} came back unchanged.")
    return problems


def splice_paragraphs(before: dict[str, str], after: dict[str, str], actions: list[dict], flagged: list[int]) -> dict[str, str]:
    """For the SDK: take the flagged paragraphs from the new draft and every other one from the old draft."""
    open_keys = {k for a in actions if a["step_id"] in flagged for k in part_keys(a, before)}
    return {k: after.get(k, v) if k in open_keys else v for k, v in before.items()}
