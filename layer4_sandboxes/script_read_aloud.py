#!/usr/bin/env python3
"""Layer 4: read a script the way a mouth would.

Works out when each sentence starts and ends when spoken, then flags lines that
run out of breath, tangle the tongue, fall into a flat rhythm, use banned AI
phrases, or go too long without giving the listener a reason to stay.

Timing is an estimate from syllables and punctuation (English). Drop-off points
are predictions from the text, not audience data.

    python layer4_sandboxes/script_read_aloud.py script.txt --target-seconds 45
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

VAULT = Path(__file__).resolve().parent.parent / "veteran_vaults" / "viral_script_pro.json"

ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
        "sixteen seventeen eighteen nineteen").split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()

# Things that make a listener want the next sentence.
TENSION = {
    "question": r"\?",
    "turn": r"\b(?:but|except|until|unless|instead|although|yet|suddenly|then i|turns out)\b",
    "trouble": r"\b(?:never|nobody|wrong|lost|lose|broke\w*|fail\w*|can't|couldn't|won't|wouldn't|didn't|stop(?:ped)?|"
               r"afraid|scared|worst|quit|fired|late|missing|secret|lie[ds]?|stole\w*|mistake)\b",
    "specific_number": r"\d",
    "someone_speaks": r"[\"\u201c][^\"\u201d]{3,}[\"\u201d]",
}


def number_words(n: int) -> str:
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ("" if n % 10 == 0 else " " + ONES[n % 10])
    for size, name in ((10**9, "billion"), (10**6, "million"), (1000, "thousand"), (100, "hundred")):
        if n >= size:
            rest = n % size
            return number_words(n // size) + " " + name + ("" if not rest else " " + number_words(rest))
    return str(n)


def spoken(text: str) -> str:
    """Turn digits and symbols into the words that would be said."""
    def money(m):
        amount = int(m.group(1).replace(",", ""))
        return number_words(amount) + " dollars " if amount < 10**12 else m.group(0)

    text = re.sub(r"\$(\d[\d,]*)", money, text)
    text = text.replace("%", " percent").replace("&", " and ")
    return re.sub(r"\d[\d,]*", lambda m: number_words(int(m.group(0).replace(",", "") or 0) % 10**12), text)


# Common words the spelling rules get wrong.
ODD_WORDS = {"people": 2, "business": 2, "every": 2, "something": 2, "someone": 2, "everyone": 3, "everything": 3, "sometimes": 2,
             "area": 3, "idea": 3, "ideas": 3, "real": 1, "really": 2, "being": 2, "doing": 2, "going": 2, "any": 2, "ago": 2, "into": 2,
             "video": 3, "videos": 3, "maybe": 2, "somewhere": 2, "homework": 2, "ok": 2}


def syllables(word: str) -> int:
    word = re.sub(r"[^a-z]", "", word.lower().replace("'", ""))
    if not word:
        return 0
    if word in ODD_WORDS:
        return ODD_WORDS[word]
    if len(word) <= 3:
        return 1
    count = len(re.findall(r"[aeiouy]+", word))
    if word.endswith("e") and not re.search(r"[^aeiouy]le$", word):
        count -= 1
    if re.search(r"[^aeioutd]ed$", word):
        count -= 1
    if re.search(r"(?:ia|io(?!u|n)|eo|ua|iet|ien(?=c)|crea(?!m|s))(?!u)", word):
        count += 1
    return max(1, count)


def strip_directions(text: str) -> list[str]:
    """Return spoken paragraphs only, without stage directions, speaker names or headings."""
    text = text.replace("\u2019", "'").replace("\r", "")
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)", "\0", text)
    paragraphs, current = [], []
    for line in text.split("\n"):
        line = line.strip()
        if "\0" in line and not line.strip("\0 .,"):
            continue  # a stage direction on its own line doesn't start a new paragraph
        line = line.replace("\0", " ").strip()
        if not line or line.startswith(("#", "---", "```", "INT.", "EXT.")):
            if current:
                paragraphs.append(" ".join(current))
                current = []
            continue
        line = re.sub(r"^(?:[A-Z][A-Z0-9 .]{1,24}|Host|Narrator|VO|Voiceover|Speaker ?\d*)\s*:\s*", "", line)
        line = re.sub(r"[*_`>]+", "", line).strip()
        if line:
            current.append(line)
    if current:
        paragraphs.append(" ".join(current))
    return paragraphs


def split_sentences(paragraph: str) -> list[str]:
    protected = re.sub(r"\b(Mr|Mrs|Ms|Dr|St|vs|etc)\.", r"\1<dot>", paragraph)
    protected = re.sub(r"(\d)\.(\d)", r"\1<dot>\2", protected)
    parts = re.findall(r"[^.!?\u2026]+[.!?\u2026]*[\"\u201d']?", protected)
    return [p.replace("<dot>", ".").strip() for p in parts if re.search(r"\w", p)]


def tongue_twist(words: list[str]) -> str | None:
    """Find three neighbouring words that start with the same awkward sound."""
    def onset(word):
        m = re.match(r"(?:sh|ch|th|str|spr|scr|st|sp|sk|sl|sw|fl|fr|pr|br|tr|gr|cr|cl|pl|bl|[sfpbtk])", word.lower())
        return m.group(0) if m else None
    for i in range(len(words) - 2):
        trio = words[i:i + 3]
        sounds = [onset(w) for w in trio]
        if all(sounds) and all(len(w) > 3 for w in trio):
            if len(set(sounds)) == 1 or {s[0] for s in sounds} == {"s"}:
                return " ".join(trio)
    return None


def longest_breath(sentence: str) -> int:
    """Most syllables spoken without a place to breathe."""
    return max(sum(syllables(w) for w in re.findall(r"[A-Za-z']+", chunk))
               for chunk in re.split(r"[,;:.!?\u2026\u2014\u2013]| - ", spoken(sentence)))


def analyse(text: str, target_seconds: float | None = None, holds: list | None = None) -> dict:
    vault = json.loads(VAULT.read_text(encoding="utf-8"))
    lim = vault["limits"]
    listed = {item["phrase"] for item in vault["banned_phrases"]}
    banned = vault["banned_phrases"] + [{"phrase": p, "instead": "Say the specific thing"} for p in vault.get("anti_slop_ban_list", []) if p.lower() not in listed]
    hard, warn, lines = [], [], []
    clock = 0.0

    paragraphs = strip_directions(text)
    for number, paragraph in enumerate(paragraphs, 1):
        for sentence in split_sentences(paragraph):
            words = re.findall(r"[A-Za-z']+", spoken(sentence))
            count = sum(syllables(w) for w in words)
            start = clock
            clock += count / lim["syllables_per_second"]
            clock += 0.18 * len(re.findall(r"[,;:]", sentence)) + 0.3 * len(re.findall(r"[\u2014\u2013\u2026]|\.\.\.", sentence))
            end = clock
            clock += 0.35
            lines.append({
                "paragraph": number, "start": round(start, 1), "end": round(end, 1), "words": len(words), "syllables": count,
                "breath": longest_breath(sentence), "text": sentence,
                "pull": [name for name, p in TENSION.items() if re.search(p, sentence, re.I)],
            })
        clock += 0.25

    if not lines:
        return {"kind": "script", "hard_fails": ["No spoken lines found in the script."], "warnings": [], "lines": [], "seconds": 0, "paragraphs": [], "images": []}
    total = lines[-1]["end"]

    def at(line):
        return f"{line['start']}s \"{line['text'][:70]}\""

    # Banned language
    for line in lines:
        low = line["text"].lower()
        for item in banned:
            stem = re.escape(item["phrase"].lower()).replace("\\ ", r"[\s,]+")
            stem = stem[:-1] + r"(?:e[sd]?|ing)" if item["phrase"] in {"delve", "leverage", "revolutionize"} else stem
            if re.search(r"\b" + stem + r"\b", low):
                note = f"{at(line)} uses \"{item['phrase']}\". Instead: {item['instead']}."
                (warn if item.get("severity") == "warn" else hard).append(note)
        for item in vault["banned_patterns"]:
            if re.search(item["regex"], line["text"], re.I):
                hard.append(f"{at(line)}: {item['problem']}. Instead: {item['instead']}.")
    joined = " ".join(line["text"] for line in lines)
    for item in vault["banned_patterns"]:
        crossing = re.search(item["regex"], joined, re.I)
        if crossing and not any(re.search(item["regex"], line["text"], re.I) for line in lines):
            hard.append(f"\"{crossing.group(0)[:70]}\": {item['problem']}. Instead: {item['instead']}.")

    # Hook
    opening = [line for line in lines if line["start"] < lim["hook_window_s"]]
    if not any(line["pull"] for line in opening):
        # A pattern can't tell a quiet, strong hook from a weak one, so the critic decides.
        warn.append(f"Critic, check the hook: no question, trouble, turn, number or voice was detected in the first "
                    f"{lim['hook_window_s']:.0f} seconds. {at(lines[0])}")

    # Breath and tongue
    for line in lines:
        if line["breath"] > lim["breath_max_syllables"]:
            hard.append(f"{at(line)} needs {line['breath']} syllables in one breath (limit {lim['breath_max_syllables']}). Split it.")
        twist = tongue_twist(re.findall(r"[A-Za-z']+", line["text"]))
        if twist:
            warn.append(f"{at(line)}: \"{twist}\" is hard to say quickly.")

    # Flat rhythm
    run = 1
    for i in range(1, len(lines)):
        same = abs(lines[i]["syllables"] - lines[i - 1]["syllables"]) <= 2
        run = run + 1 if same else 1
        if run == lim["flat_run_sentences"]:
            warn.append(f"Flat rhythm: {run} sentences in a row have almost the same length, ending at {at(lines[i])}")

    # Predicted drop-off points
    drop_offs, last_pull = [], 0.0
    for line in lines + [{"start": total, "end": total, "pull": ["end"], "text": "the end"}]:
        if line["pull"]:
            if line["start"] - last_pull > lim["tension_gap_max_s"]:
                drop_offs.append({"from": round(last_pull, 1), "to": line["start"]})
            last_pull = line["end"]
    for gap in drop_offs:
        warn.append(f"Likely drop-off: nothing new pulls the listener between {gap['from']}s and {gap['to']}s.")

    if target_seconds:
        off = (total - target_seconds) / target_seconds
        if abs(off) > lim["length_tolerance"]:
            hard.append(f"Reads at about {total:.0f}s. The blueprint says {target_seconds:.0f}s ({off:+.0%}).")

    return {"kind": "script", "seconds": round(total, 1), "words": sum(line["words"] for line in lines),
            "words_per_minute": round(sum(line["words"] for line in lines) / total * 60) if total else 0,
            "hard_fails": hard, "warnings": warn, "drop_offs": drop_offs, "lines": lines, "paragraphs": paragraphs, "images": []}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("script", help="text file, or - for stdin")
    ap.add_argument("--target-seconds", type=float)
    args = ap.parse_args()
    text = sys.stdin.read() if args.script == "-" else Path(args.script).read_text(encoding="utf-8")
    report = analyse(text, args.target_seconds)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if report["hard_fails"] else 0


if __name__ == "__main__":
    sys.exit(main())
