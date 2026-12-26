#!/usr/bin/env python3
"""Layer 1: read what the person means, not only what they typed.

scan() looks for tone signals in the message and lists what the AI still has to
look at or listen to. check_reading() then refuses a blueprint whose tone, body
language and audience vibe were skipped or guessed.

The text signals are hints found by pattern matching. They are not a verdict on
how somebody feels, so each one is returned with the words that triggered it.

    python layer1_psychology/subtext_scanner.py "make it pop, but like, not cringe" clip.mp4
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

CHANNELS = ("tone", "body_language", "audience_vibe")

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".heic"}

# signal -> (pattern, what it usually means for the work)
SIGNALS: dict[str, tuple[str, str]] = {
    "possible_sarcasm": (
        r"\b(?:oh )?(?:great|wow|nice|lovely|amazing|sure|perfect)\b[^.!?\n]{0,40}\b(?:again|another|as usual|of course)\b"
        r"|\byeah,? right\b|\b(?:so|soo+) (?:original|creative)\b|\bjust what (?:i|we) needed\b",
        "The words may mean the opposite. Work out what they are fed up with.",
    ),
    "tired_of_cliche": (
        r"\b(?:cringe\w*|generic|cheesy|corny|ai[- ]?(?:slop|looking|sounding|generated)|slop|soulless|robotic|template\w*|boring|same old)\b",
        "They are telling you what to avoid. Name the cliché and plan its opposite.",
    ),
    "frustration": (
        r"\b(?:still|keeps?|already told|i said|once again|for the (?:last|third|fourth) time|stop (?:doing|making|adding))\b|[!?]{2,}",
        "Something was missed before. Fix that exact thing first.",
    ),
    "urgency": (
        r"\b(?:asap|urgent\w*|tonight|today|right now|deadline|in an hour|quick(?:ly)?)\b",
        "Prefer one strong idea that can be finished over an ambitious one that can't.",
    ),
    "status_or_pride": (
        r"\b(?:premium|luxury|high[- ]end|professional|like (?:apple|nike)|expensive|classy)\b",
        "They want to be taken seriously. Restraint will read better than effects.",
    ),
    "wants_energy": (
        r"\b(?:insane|crazy|hype|fire|epic|banger|go(?:es)? hard|unhinged|chaotic)\b",
        "They want impact. Impact comes from contrast, so plan the quiet part too.",
    ),
    "vague_quality_word": (
        r"\b(?:make it pop|cool|better|nice|good|cinematic|viral|engaging|clean|vibe\w*|aesthetic)\b",
        "This word has no single meaning. Turn it into something you can see or hear.",
    ),
    "softened_request": (
        r"\b(?:maybe|kinda|kind of|i guess|not sure|idk|if possible|sort of)\b",
        "They are unsure. Offer a clear choice instead of asking an open question.",
    ),
}

LOOK_FOR = {
    "video": [
        "tone: speed and volume of the voice, and where it tightens or drops",
        "body_language: weight, shoulders, hands, eye line, distance from others",
        "audience_vibe: who this is clearly made for, and what they'd be tired of",
    ],
    "audio": [
        "tone: speed, volume, breath, and pauses that say more than the words",
        "audience_vibe: how close the speaker sounds to the listener",
    ],
    "image": [
        "body_language: posture, hands, eye line, tension in the pose",
        "audience_vibe: styling, setting, and what world this belongs to",
    ],
}


def media_kind(path: str) -> str | None:
    ext = Path(path).suffix.lower()
    if ext in VIDEO_EXT:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    if ext in IMAGE_EXT:
        return "image"
    return None


def scan(message: str, media: list[str] | None = None) -> dict:
    """Return tone signals with their evidence, plus what still has to be observed."""
    signals = []
    for name, (pattern, meaning) in SIGNALS.items():
        found = [m.group(0).strip() for m in re.finditer(pattern, message, re.I)]
        if found:
            signals.append({"signal": name, "evidence": sorted(set(found))[:4], "so": meaning})

    letters = [c for c in message if c.isalpha()]
    if len(letters) > 12 and sum(c.isupper() for c in letters) / len(letters) > 0.6:
        signals.append({"signal": "shouting", "evidence": ["mostly capital letters"],
                        "so": "High emotion. Check whether it is excitement or anger."})

    to_observe = []
    for path in media or []:
        kind = media_kind(path)
        if kind:
            to_observe.append({"file": path, "kind": kind, "look_for": LOOK_FOR[kind]})

    return {
        "signals": signals,
        "to_observe": to_observe,
        "must_answer": [
            "What did they literally ask for?",
            "What do they want to happen after someone sees this?",
            "What would disappoint them even if it matched the request?",
            "Who is watching, where are they, and what mood are they in just before it starts?",
        ],
    }


def check_reading(channels: dict, media: list[str] | None = None) -> list[str]:
    """Return the reasons a subtext reading can't be accepted. An empty list means it passes."""
    problems = []
    for name in CHANNELS:
        entry = channels.get(name)
        if not isinstance(entry, dict):
            problems.append(f"subtext.channels.{name} is missing.")
            continue
        if len(str(entry.get("evidence", "")).split()) < 4:
            problems.append(
                f"subtext.channels.{name}: say what you saw, heard or read, in at least four words. "
                "If there was nothing to observe, use status 'not_available' and say why."
            )

    # With media attached, "I couldn't observe anything" isn't acceptable for what that media shows.
    kinds = {media_kind(m) for m in media or []} - {None}
    needed = set()
    if kinds & {"video", "audio"}:
        needed.add("tone")
    if kinds & {"video", "image"}:
        needed.add("body_language")
    for name in sorted(needed):
        if (channels.get(name) or {}).get("status") != "observed":
            problems.append(
                f"subtext.channels.{name} is marked not_available, but the person attached media. "
                "Open it, then describe what you observed. If nobody appears in it, describe the "
                "weight, stance or movement of the main subject."
            )
    return problems


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    print(json.dumps(scan(sys.argv[1], sys.argv[2:]), indent=2, ensure_ascii=False))
