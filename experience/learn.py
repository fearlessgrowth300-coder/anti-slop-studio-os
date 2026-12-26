#!/usr/bin/env python3
"""Learn from thousands of transcripts, on your own computer.

Point it at a folder or a dataset. It reads every transcript, measures how each one is built, and saves only the statistics. No
sentence from any transcript is kept. If you also give it results, such as views or average percentage viewed, it finds out which
habits go together with doing well, and checks each finding on a part of the data that it had set aside.

    python experience/learn.py my_transcripts/ --name "my channel"
    python experience/learn.py my_transcripts/ --results results.csv --metric avg_viewed --name "my channel"
    python experience/learn.py youtube_commons.parquet --text text --metric view_count --name "youtube commons"

It reads .srt, .vtt and .txt files, and .csv, .jsonl and .parquet tables (parquet needs: pip install pandas pyarrow).
results.csv has the columns file and one or more numbers. Good open sources: YouTube-Commons (CC BY videos, on Hugging Face), and the
subtitle files and analytics of your own channel. Use only material that you're allowed to use.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import random
import re
import statistics
import sys
from datetime import date
from pathlib import Path

csv.field_size_limit(10_000_000)
TEXTS = {".srt", ".vtt", ".txt"}
TABLES = {".csv", ".jsonl", ".parquet"}
MIN_WORDS = 30
MIN_WITH_RESULTS = 60
SIGNS = {
    "opening_words_first_sentence": "words in the first sentence", "opening_has_number": "a number in the opening", "opening_is_question": "opens with a question", "opening_you": "speaks to the viewer in the opening",
    "opening_i": "first person in the opening", "opening_greeting": "opens with a greeting or 'in this video'", "opening_negative": "something negative in the opening",
    "words": "length in words", "words_per_minute": "speaking speed", "sentence_words": "average sentence length", "sentence_variety": "how much sentence length varies", "you_per_100": "'you' per 100 words",
    "i_per_100": "'I' per 100 words", "questions_per_100": "questions per 100 words", "numbers_per_100": "numbers per 100 words", "turns_per_100": "turns ('but', 'so', 'until') per 100 words",
    "and_then_per_100": "'and then' per 100 words", "vocabulary": "variety of words", "last_words_short": "short last sentence",
}
CLOCK = r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})"


def _clock(parts) -> float:
    hours, minutes, seconds, small = parts
    return int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds) + int(small.ljust(3, "0")) / 1000


def timed_lines(text: str, duration: float | None = None) -> tuple[list[tuple[float, float, str]], bool]:
    """Lines of an .srt or .vtt file with their times. Plain text gets estimated times, and the second value says so."""
    lines, last = [], ""
    for block in re.split(r"\n\s*\n", text.replace("\r", "")):
        found = re.search(CLOCK + r"\s*-->\s*" + CLOCK, block)
        if not found:
            continue
        g = found.groups()
        words = re.sub(r"<[^>]+>|\{[^}]+\}", "", block[found.end():].split("\n", 1)[1] if "\n" in block[found.end():] else "")
        fresh = [w.strip() for w in words.split("\n") if w.strip() and w.strip() != last]  # automatic captions repeat the line before
        if fresh:
            last = fresh[-1]
            lines.append((_clock(g[:4]), _clock(g[4:]), " ".join(fresh)))
    if lines:
        return lines, False
    sentences = [s for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]
    total = sum(len(s.split()) for s in sentences) or 1
    pace, at = (duration or total / 2.5) / total, 0.0
    for sentence in sentences:
        length = len(sentence.split()) * pace
        lines.append((at, at + length, sentence.strip()))
        at += length
    return lines, True


def measure(text: str) -> dict[str, float] | None:
    """How one transcript is built, in numbers."""
    lines, estimated = timed_lines(text)
    spoken = " ".join(w for *_, w in lines)
    words = re.findall(r"[A-Za-z0-9']+", spoken)
    if len(words) < MIN_WORDS:
        return None
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", spoken) if re.search(r"\w", s)]
    per = 100 / len(words)
    count = lambda pattern, where=spoken: len(re.findall(pattern, where, re.I))  # noqa: E731
    lengths = [len(s.split()) for s in sentences]
    first = " ".join(spoken.split()[:25])
    punctuated = len(sentences) >= max(2, len(words) / 60)  # automatic captions often have no full stops
    out = {
        "opening_has_number": float(bool(re.search(r"\d", first))), "opening_you": float(bool(count(r"\byou(?:r|'re)?\b", first))), "opening_i": float(bool(count(r"\b(?:i|i'm|my|me)\b", first))),
        "opening_greeting": float(bool(count(r"\b(?:hi|hey|hello|welcome|what's up|in this video|today (?:we|i))\b", first))), "opening_negative": float(bool(count(r"\b(?:never|wrong|lost|fail\w*|broke\w*|bad|worst|not|don't|can't|won't|hate\w*|mistake\w*)\b", first))),
        "words": float(len(words)), "you_per_100": count(r"\byou(?:r|'re)?\b") * per, "i_per_100": count(r"\b(?:i|i'm|my|me)\b") * per, "numbers_per_100": count(r"\b\d[\d,.]*\b") * per,
        "turns_per_100": count(r"\b(?:but|so|until|instead|except|however)\b") * per, "and_then_per_100": count(r"\band then\b") * per,
        "vocabulary": len({w.lower() for w in words[:300]}) / min(300, len(words)),
    }
    if punctuated:
        out.update(opening_words_first_sentence=float(lengths[0]), opening_is_question=float(sentences[0].strip().endswith("?")), sentence_words=statistics.mean(lengths),
                   sentence_variety=statistics.pstdev(lengths) / statistics.mean(lengths), questions_per_100=spoken.count("?") * per, last_words_short=float(lengths[-1] <= 8))
    if not estimated and lines[-1][1] - lines[0][0] > 5:
        out["words_per_minute"] = len(words) / (lines[-1][1] - lines[0][0]) * 60
    return out


# ----------------------------------------------------------------------- reading

def _number(value) -> float | None:
    try:
        number = float(str(value).replace(",", "").rstrip("%"))
        return number if math.isfinite(number) else None
    except ValueError:
        return None


def _rows(path: Path, text: str | None, metric: str | None):
    """Yield (transcript, result) from a table, one row at a time."""
    if path.suffix == ".parquet":
        try:
            import pyarrow.parquet as parquet
        except ImportError:
            sys.exit(f"Parquet files need two more packages. Run: {sys.executable} -m pip install pandas pyarrow")
        file = parquet.ParquetFile(path)
        names, rows = file.schema_arrow.names, (row for batch in file.iter_batches(batch_size=512) for row in batch.to_pylist())
    elif path.suffix == ".jsonl":
        def read():
            with path.open(encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    if line.strip():
                        yield json.loads(line)
        rows = read()
        first = next(rows, {})
        names, rows = list(first), _chain(first, rows)
    else:
        handle = path.open(encoding="utf-8-sig", errors="replace", newline="")
        reader = csv.DictReader(handle)
        names, rows = reader.fieldnames or [], reader
    column = text or next((n for n in ("transcript", "text", "transcription", "captions", "subtitles", "content") if n in names), None)
    if column not in names:
        sys.exit(f"{path.name} has the columns {', '.join(map(str, names))}. Say which one holds the transcript with --text.")
    if metric and metric not in names:
        sys.exit(f"{path.name} has no column '{metric}'. It has {', '.join(map(str, names))}.")
    for row in rows:
        yield str(row.get(column) or ""), _number(row.get(metric)) if metric else None


def _chain(first, rest):
    yield first
    yield from rest


def gather(source: Path, results: Path | None, metric: str | None, text: str | None, limit: int):
    """Yield (measurements, result). The transcript itself is dropped as soon as it has been measured."""
    known: dict[str, float] = {}
    if results:
        with results.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            names = reader.fieldnames or []
            metric = metric or next((n for n in names if n != "file"), None)
            if "file" not in names or metric not in names:
                sys.exit(f"{results.name} needs a column called file and one called {metric or 'your number'}. It has {', '.join(names)}.")
            for row in reader:
                value = _number(row[metric])
                if value is not None:
                    known[Path(row["file"]).stem.lower()] = value
    files = [source] if source.is_file() else sorted(f for f in source.rglob("*") if f.suffix.lower() in TEXTS | TABLES and f != results)
    seen = 0
    for file in files:
        if file.suffix.lower() in TABLES:
            pairs = _rows(file, text, metric if not results else None)
        else:
            pairs = [(file.read_text(encoding="utf-8-sig", errors="replace"), known.get(file.stem.lower()))]
        for words, value in pairs:
            found = measure(words)
            if found:
                yield found, value
                seen += 1
                if seen >= limit:
                    return


# ---------------------------------------------------------------------- learning

def _ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=values.__getitem__)
    out, i = [0.0] * len(values), 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            out[order[k]] = (i + j) / 2
        i = j + 1
    return out


def _link(a: list[float], b: list[float]) -> float:
    """Rank correlation, from -1 to 1."""
    a, b = _ranks(a), _ranks(b)
    ma, mb = statistics.mean(a), statistics.mean(b)
    up = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    down = math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b))
    return up / down if down else 0.0


def study(rows: list[tuple[dict, float | None]], name: str, metric: str | None) -> dict:
    out = {"name": name, "made": date.today().isoformat(), "pieces": len(rows), "words_read": int(sum(r["words"] for r, _ in rows)), "typical": {}, "links": [], "lessons": []}
    for sign, plain in SIGNS.items():
        values = sorted(r[sign] for r, _ in rows if sign in r)
        if len(values) >= 5:
            if set(values) <= {0.0, 1.0}:
                out["typical"][plain] = f"{100 * statistics.mean(values):.0f}% of pieces"
            else:
                out["typical"][plain] = [round(values[int(len(values) * q)], 2) for q in (0.25, 0.5, 0.75)]
    scored = [(r, v) for r, v in rows if v is not None]
    out["with_results"] = len(scored)
    if len(scored) >= MIN_WITH_RESULTS:
        random.Random(7).shuffle(scored)
        cut = len(scored) * 2 // 3
        for sign, plain in SIGNS.items():
            learn, check = ([(r[sign], v) for r, v in part if sign in r] for part in (scored[:cut], scored[cut:]))
            if min(len(learn), len(check)) < 20 or len({x for x, _ in learn}) < 2 or len({x for x, _ in check}) < 2:
                continue
            a, b = _link(*zip(*learn)), _link(*zip(*check))
            # Many signs are tried at once, so the bar is higher than usual: three standard errors, and the same direction in unseen pieces.
            holds = abs(a) > 3 / math.sqrt(len(learn) - 1) and a * b > 0 and abs(b) > 1.65 / math.sqrt(len(check) - 1)
            out["links"].append({"sign": plain, "link": round(a, 2), "in_unseen_pieces": round(b, 2), "holds": holds})
        out["links"].sort(key=lambda x: (not x["holds"], -abs(x["link"])))
        solid = [x for x in out["links"] if x["holds"]]
        out["lessons"] = [f"{'More' if x['link'] > 0 else 'Less'} of this went together with better {metric}: {x['sign']} (link {x['link']:+.2f}, and {x['in_unseen_pieces']:+.2f} in unseen pieces)." for x in solid[:8]]
        if not solid:
            out["lessons"] = [f"None of the {len(out['links'])} habits measured was clearly linked to {metric}. In this material the subject and the promise probably matter more than the wording."]
        out["caution"] = "These things go together. That doesn't prove one causes the other: a famous creator or a hot subject can be behind both."
    else:
        middle = {k: v[1] for k, v in out["typical"].items() if isinstance(v, list)}
        out["lessons"] = [f"Typical here: {', '.join(f'{k} {v:g}' for k, v in list(middle.items())[:6])}.",
                          f"There are results for {len(scored)} pieces. With {MIN_WITH_RESULTS} or more, this can say what goes together with doing well."]
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0], epilog="See the top of this file for examples.")
    parser.add_argument("source", type=Path)
    parser.add_argument("--name", required=True)
    parser.add_argument("--results", type=Path)
    parser.add_argument("--metric")
    parser.add_argument("--text")
    parser.add_argument("--limit", type=int, default=100_000)
    given = parser.parse_args()
    if not given.source.exists():
        sys.exit(f"There is nothing at {given.source}.")
    rows = []
    for row in gather(given.source, given.results, given.metric, given.text, given.limit):
        rows.append(row)
        if len(rows) % 5000 == 0:
            print(f"{len(rows):,} transcripts measured", file=sys.stderr)
    if len(rows) < 5:
        sys.exit(f"Only {len(rows)} usable transcripts were found. It needs at least 5, with {MIN_WORDS} words or more each.")
    found = study(rows, given.name, given.metric or "results")
    folder = Path(os.environ.get("STUDIO_STATE_DIR") or Path.home() / ".anti-slop-studio") / "learned"
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / (re.sub(r"[^\w-]+", "-", given.name.lower()).strip("-")[:50] + ".json")
    file.write_text(json.dumps(found, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{found['pieces']:,} transcripts, {found['words_read']:,} words. Only the statistics were kept.\n" + "\n".join(f"- {x}" for x in found["lessons"]) + (f"\n{found['caution']}" if "caution" in found else "")
          + f"\nSaved to {file}. Gate 2 uses it from now on.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
