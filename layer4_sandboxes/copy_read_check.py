#!/usr/bin/env python3
"""Layer 4: read an ad, email or sales page the way a busy sceptic would.

Counts who the copy talks about, how many things it asks for, buzzwords, long sentences, and every claim that needs proof.
It can't know whether a claim is true. It lists them so a person can check.

    python layer4_sandboxes/copy_read_check.py email.txt

Start a line with "Subject:" or "Headline:" to have it checked as one.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

VAULT = Path(__file__).resolve().parent.parent / "veteran_vaults" / "marketing_persuasion_pro.json"

# What the reader is asked to do. Verbs in one group count as the same request.
ASKS = {
    "buy": r"buy|order|shop|purchase|add to (?:cart|basket)|get yours|claim",
    "start": r"sign up|start(?: your| my| a)? (?:free )?trial|get started|try (?:it|the|our)|create (?:an|your) account|register|join",
    "book": r"book|schedule|reserve",
    "download": r"download|install",
    "subscribe": r"subscribe",
    "reply": r"reply|hit reply|write back|message (?:me|us)|call (?:me|us)|email (?:me|us)",
    "read": r"learn more|read more|see how|find out more|watch (?:the|this)",
    "share": r"share (?:this|it)|forward (?:this|it)|follow (?:me|us)|tag a",
}


def split_paragraphs(text: str) -> list[str]:
    text = text.replace("\u2019", "'").replace("\r", "")
    return [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n", text) if re.search(r"\w", p)]


def asks_in(text: str) -> dict[str, list[str]]:
    """Requests made of the reader: a command at the start of a sentence, a line or a [button]."""
    found: dict[str, list[str]] = {}
    for kind, verbs in ASKS.items():
        hits = re.findall(rf"(?:^|[.!?:\u2192>\[\n]\s*|\*\*|\bP\.?S\.?:?\s*)((?:{verbs})\b[^.!?\n\]]{{0,40}})", text, re.I | re.M)
        if hits:
            found[kind] = [h.strip() for h in hits]
    return found


def banned_hits(text: str, items: list[dict]) -> list[tuple[dict, str]]:
    hits = []
    for item in items:
        pattern = r"[\s,]+".join(re.escape(w) for w in item["phrase"].lower().split())
        found = re.search(rf"(?<!\w){pattern}(?!\w)", text.lower())
        if found:
            hits.append((item, text[max(0, found.start() - 20):found.end() + 20].strip()))
    return hits


def analyse(text: str) -> dict:
    vault = json.loads(VAULT.read_text(encoding="utf-8"))
    lim = vault["limits"]
    paragraphs = split_paragraphs(text)
    if not paragraphs:
        return {"kind": "copy", "hard_fails": ["There is no text in this draft."], "warnings": [], "paragraphs": [], "images": []}
    hard, warn = [], []
    whole = text.replace("\u2019", "'")

    for item, around in banned_hits(whole, vault["banned_phrases"]):
        (warn if item.get("severity") == "warn" else hard).append(f"\"...{around}...\" uses \"{item['phrase']}\". Instead: {item['instead']}.")
    if re.search(r"lorem ipsum|\[(?:name|company|product|insert)[^\]]*\]", whole, re.I):
        hard.append("There is placeholder text left in the draft.")

    subject = re.search(r"^\s*subject(?: line)?\s*:\s*(.+)$", whole, re.I | re.M)
    if subject:
        line = subject.group(1).strip()
        if len(line) > lim["subject_max_chars"]:
            warn.append(f"The subject line has {len(line)} characters. Phones cut it at about {lim['subject_max_chars']}.")
        if re.match(r"(?:re|fwd?)\s*:", line, re.I):
            hard.append("The subject line pretends to be a reply or a forward. That is deception, not curiosity.")
        if len(re.findall(r"[A-Z]{4,}", line)) > 1 or line.count("!") > 1:
            warn.append("The subject line shouts. It will read like spam.")

    we, you = len(re.findall(r"\b(?:we|our|ours|us|we're|we've)\b", whole, re.I)), len(re.findall(r"\b(?:you|your|yours|you're|you'll|you've)\b", whole, re.I))
    if we >= 3 and we > you * lim["we_to_you_max"]:
        warn.append(f"It talks about the company more than the reader ({we} times we or our, {you} times you or your).")

    asks = asks_in(whole)
    if len(asks) > lim["cta_kinds_hard_max"]:
        hard.append(f"It asks for {len(asks)} different things ({', '.join(v[0][:30] for v in asks.values())}). Keep one.")
    elif len(asks) > lim["cta_kinds_max"]:
        warn.append(f"It asks for {len(asks)} different things ({', '.join(v[0][:30] for v in asks.values())}). One is stronger.")
    elif not asks:
        warn.append("No clear next step was found.")

    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", whole) if re.search(r"\w", s)]
    for s in sentences:
        if len(s.split()) > lim["sentence_words_max"]:
            warn.append(f"\"{s[:60]}...\" has {len(s.split())} words. A reader will slide off it.")

    # Things only a person can confirm.
    claims = [s for s in sentences if re.search(r"\d+(?:[.,]\d+)?\s*(?:%|percent|x\b|times\b|\+)|\$\s?\d|\b\d[\d,]{2,}\b|\bproven\b|\bguarantee|\bstudies\b|\bscientific", s, re.I)]
    quotes = re.findall(r"[\"\u201c][^\"\u201d]{25,}[\"\u201d]\s*(?:[-\u2014\u2013~]|,)?\s*[A-Z][a-z]+", whole)
    deadlines = [s for s in sentences if re.search(r"\bonly \d+ (?:left|spots?|seats?)|\bends (?:tonight|today|soon|in)|\blast chance|\bexpires|\b\d+ hours? left", s, re.I)]
    check = [f"claim: {s[:140]}" for s in claims] + [f"quote: {q[:140]}" for q in quotes] + [f"urgency: {s[:140]}" for s in deadlines]
    if check:
        warn.append(f"{len(check)} thing(s) need real proof. See claims_to_confirm, and ask the user about any you can't source.")

    return {"kind": "copy", "words": len(whole.split()), "we_words": we, "you_words": you, "asks": {k: v[:3] for k, v in asks.items()},
            "claims_to_confirm": check, "hard_fails": hard, "warnings": warn, "paragraphs": paragraphs, "images": []}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    report = analyse(Path(sys.argv[1]).read_text(encoding="utf-8"))
    print(json.dumps(report, indent=2, ensure_ascii=False))
    sys.exit(1 if report["hard_fails"] else 0)
