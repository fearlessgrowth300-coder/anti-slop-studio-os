#!/usr/bin/env python3
"""Layer 0: what the studio remembers about you between jobs.

One file, ~/.anti-slop-studio/creator_profile.json, holds your brand, the mistakes the critic keeps finding, and what worked
with real audiences. It is read at gate 0. You can edit it by hand.

The maker gets this memory. The critic never does, because law 3 says it judges cold.

    python layer0_creator_memory/memory_store.py            show what is remembered
"""
from __future__ import annotations

import copy
import json
import os
import re
import sys
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

DEFAULT_PROFILE = {
    "brand_identity": {
        "creator_name": "Default Studio",
        "tone_and_voice": "Direct, high-energy, zero corporate fluff, conversational",
        "banned_words": ["game-changer", "delve", "unlock", "tapestry", "in today's fast-paced world"],
        "visual_signature": {
            "primary_colors": ["#0F172A", "#F8FAFC", "#EF4444"],
            "typography": "Clean grotesque sans-serif headings + legible neutral body",
            "audio_mix_target_lufs": -14.0,
        },
    },
    "recurring_critic_mistakes": [],
    "winning_patterns": [],
    "taste": [],
}
KEEP = 200        # entries of each kind kept on disk
SHOW_MISTAKES = 15
SHOW_WINNERS = 10
SHOW_TASTE = 12


class ProfileError(ValueError):
    """The profile can't be read. It is never overwritten, because it may hold hand-made edits."""


def profile_path() -> Path:
    return Path(os.environ.get("STUDIO_STATE_DIR") or Path.home() / ".anti-slop-studio") / "creator_profile.json"


def tidy(text: str, limit: int = 240) -> str:
    """One plain line. Notes can come from strangers' comments, so they are kept short and flat."""
    return re.sub(r"\s+", " ", str(text)).strip()[:limit]


class CreatorMemoryStore:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else profile_path()

    def load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return copy.deepcopy(DEFAULT_PROFILE)
        except (OSError, ValueError) as err:
            raise ProfileError(f"{self.path} can't be read ({err}). Fix the file, or delete it to start again.") from None
        if not isinstance(data, dict):
            raise ProfileError(f"{self.path} should hold one JSON object.")
        for key, value in DEFAULT_PROFILE.items():
            data.setdefault(key, copy.deepcopy(value))
        return data

    def save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(f".{os.getpid()}.tmp")
        temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, self.path)

    def create_if_missing(self) -> None:
        """Write the defaults once, so there is a file to edit."""
        if not self.path.exists():
            self.save(copy.deepcopy(DEFAULT_PROFILE))

    # ------------------------------------------------------------------ reading

    def is_default_brand(self) -> bool:
        return self.load()["brand_identity"] == DEFAULT_PROFILE["brand_identity"]

    def get_gate0_context(self) -> dict:
        """Everything the maker is told before gate 1. The mistakes that came back most often are first."""
        data = self.load()
        mistakes = sorted(data["recurring_critic_mistakes"], key=lambda m: (m.get("count", 1), m.get("timestamp", "")), reverse=True)
        return {
            "brand_identity": data["brand_identity"],
            "never_repeat_mistakes": mistakes[:SHOW_MISTAKES],
            "proven_winners": data["winning_patterns"][-SHOW_WINNERS:],
            "taste": data["taste"][-SHOW_TASTE:],
        }

    def taste(self, domains=None) -> list[dict]:
        """What the user chose over what, and why. Choices from the same kind of work come last, where they weigh most."""
        entries = self.load()["taste"]
        near = [t for t in entries if domains and t.get("domain") in domains]
        far = [t for t in entries if t not in near]
        return (far[-4:] + near[-SHOW_TASTE + 4:])[-SHOW_TASTE:]

    def banned_words(self) -> list[str]:
        words = self.load()["brand_identity"].get("banned_words") or []
        return [w for w in words if isinstance(w, str) and w.strip()]

    def loudness_target(self) -> float | None:
        value = (self.load()["brand_identity"].get("visual_signature") or {}).get("audio_mix_target_lufs")
        return float(value) if isinstance(value, (int, float)) else None

    # ------------------------------------------------------------------ writing

    def log_critic_rejection(self, domain: str, flaw_summary: str, source: str = "critic") -> None:
        """Remember a flaw. The same flaw again raises its count, so real habits rise to the top."""
        flaw = tidy(flaw_summary)
        if not flaw:
            return
        data = self.load()
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        known = next((m for m in data["recurring_critic_mistakes"]
                      if m.get("domain") == domain and SequenceMatcher(None, str(m.get("flaw", "")).lower(), flaw.lower()).ratio() > 0.85), None)
        if known:
            known.update(timestamp=now, count=known.get("count", 1) + 1)
        else:
            data["recurring_critic_mistakes"].append({"timestamp": now, "domain": domain, "flaw": flaw, "source": source, "count": 1})
            data["recurring_critic_mistakes"] = data["recurring_critic_mistakes"][-KEEP:]
        self.save(data)

    def log_winner(self, entry: dict) -> None:
        data = self.load()
        data["winning_patterns"].append({"timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"), **entry})
        data["winning_patterns"] = data["winning_patterns"][-KEEP:]
        self.save(data)

    def log_taste(self, domain: str, preferred: str, over: str, because: str) -> dict:
        """One real choice by the user: this over that, and the reason in their words."""
        entry = {"domain": domain, "preferred": tidy(preferred, 300), "over": tidy(over, 300), "because": tidy(because, 400)}
        if not all((entry["preferred"], entry["over"], entry["because"])):
            raise ValueError("Taste needs three things: what they preferred, what they turned down, and why.")
        data = self.load()
        data["taste"] = [*[t for t in data["taste"] if (t.get("preferred"), t.get("over")) != (entry["preferred"], entry["over"])],
                         {"timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"), **entry}][-KEEP:]
        self.save(data)
        return entry

    def set_brand(self, *, creator_name: str | None = None, tone_and_voice: str | None = None, banned_words: list[str] | None = None,
                  primary_colors: list[str] | None = None, typography: str | None = None, audio_mix_target_lufs: float | None = None) -> dict:
        """Change only what is given. banned_words replaces the list."""
        for color in primary_colors or []:
            if not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
                raise ValueError(f"'{color}' is not a colour like #0F172A.")
        if audio_mix_target_lufs is not None and not -40 <= audio_mix_target_lufs <= -5:
            raise ValueError("audio_mix_target_lufs should be between -40 and -5.")
        data = self.load()
        brand = data["brand_identity"]
        brand.update({k: v for k, v in {"creator_name": creator_name, "tone_and_voice": tone_and_voice, "banned_words": banned_words}.items() if v is not None})
        look = brand.setdefault("visual_signature", {})
        look.update({k: v for k, v in {"primary_colors": primary_colors, "typography": typography, "audio_mix_target_lufs": audio_mix_target_lufs}.items()
                     if v is not None})
        self.save(data)
        return brand


if __name__ == "__main__":
    store = CreatorMemoryStore()
    try:
        print(json.dumps(store.get_gate0_context(), indent=2, ensure_ascii=False))
    except ProfileError as err:
        sys.exit(str(err))
    print(f"\nFile: {store.path}" + ("" if store.path.exists() else " (not created yet, these are the defaults)"))
