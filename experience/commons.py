#!/usr/bin/env python3
"""Learn how people really talk on YouTube, from YouTube-Commons.

YouTube-Commons is a free collection of transcripts. The creators published those videos under a licence (CC BY) that allows reuse.
It is about 163 GB in files of roughly 385 MB. This downloads one or more of them, measures the transcripts that were spoken in your
language, and deletes the files again. Only numbers are kept: no sentence, title or channel.

    npx github:fearlessgrowth300-coder/anti-slop-studio-os learn-youtube               one file, thousands of transcripts
    npx github:fearlessgrowth300-coder/anti-slop-studio-os learn-youtube --files 3     more, from other parts of the collection

The collection has no view counts. So this teaches what is usual, and not what performs. For that, give learn.py your own results.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from experience import learn  # noqa: E402

HOST = "https://huggingface.co"
SET = "PleIAs/YouTube-Commons"
PER_CHANNEL = 20      # one busy channel mustn't decide what "usual" means
AGENT = {"User-Agent": "anti-slop-studio-os (learns statistics from YouTube-Commons)"}
COLUMNS = ["video_id", "text", "channel_id", "original_language", "transcription_language"]


def listing() -> list[tuple[str, int]]:
    """Every transcript file of the collection, with its size."""
    found, address = [], f"{HOST}/api/datasets/{SET}/tree/main"
    while address:
        with urllib.request.urlopen(urllib.request.Request(address, headers=AGENT), timeout=60) as answer:
            found += [(f["path"], int(f.get("size") or 0)) for f in json.load(answer) if str(f.get("path", "")).endswith(".parquet")]
            more = re.search(r'<([^>]+)>;\s*rel="next"', answer.headers.get("Link") or "")
            address = more.group(1) if more else None
    if not found:
        raise RuntimeError("The collection has no transcript files where they used to be.")
    return sorted(found)


def download(name: str, size: int, folder: Path) -> Path:
    """Fetch one file. A broken connection carries on where it stopped."""
    target = folder / Path(name).name
    shown = -10
    for attempt in range(6):
        have = target.stat().st_size if target.exists() else 0
        if size and have >= size:
            break
        try:
            request = urllib.request.Request(f"{HOST}/datasets/{SET}/resolve/main/{name}", headers={**AGENT, **({"Range": f"bytes={have}-"} if have else {})})
            with urllib.request.urlopen(request, timeout=60) as answer:
                if have and answer.status != 206:  # the server started again from the beginning
                    have = 0
                with target.open("ab" if have else "wb") as out:
                    while block := answer.read(1 << 20):
                        out.write(block)
                        have += len(block)
                        if size and 100 * have // size >= shown + 10:
                            shown = 100 * have // size
                            print(f"  {shown}% of {size / 1e6:.0f} MB", file=sys.stderr)
            if not size or have >= size:
                break
        except (urllib.error.URLError, OSError) as err:
            if isinstance(err, urllib.error.HTTPError) and err.code in {401, 403, 404}:
                raise RuntimeError(f"The site refused {name} ({err.code}).") from None
        time.sleep(min(20, 2 ** attempt))
    else:
        raise RuntimeError(f"The download of {name} kept breaking off. Try again later.")
    if size and target.stat().st_size != size:
        raise RuntimeError(f"{name} arrived with the wrong size. Try again.")
    return target


def transcripts(file: Path, language: str, seen: set, channels: Counter, tally: Counter):
    """Yield the texts that were spoken in this language. The collection also holds machine translations, and those are left out."""
    import pyarrow.parquet as parquet
    table = parquet.ParquetFile(file)
    names = [c for c in COLUMNS if c in table.schema_arrow.names]
    missing = {"text", "original_language", "transcription_language"} - set(names)
    if missing:
        raise RuntimeError(f"{file.name} has no column {', '.join(sorted(missing))}. The collection has changed, so this can't tell originals from translations.")
    same = lambda value: str(value or "").lower().split("-")[0].split("_")[0] == language  # noqa: E731
    for batch in table.iter_batches(batch_size=256, columns=names):
        for row in batch.to_pylist():
            tally["rows"] += 1
            if not (same(row["original_language"]) and same(row["transcription_language"])):
                tally["other language or translated"] += 1
                continue
            video, channel = row.get("video_id"), row.get("channel_id")
            if video and video in seen:
                tally["seen before"] += 1
                continue
            if channel and channels[channel] >= PER_CHANNEL:
                tally["channel already has enough"] += 1
                continue
            seen.add(video)
            channels[channel] += 1
            yield re.sub(r"\[[^\]]{1,30}\]", " ", row["text"] or "")  # [Music], [Applause]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--files", type=int, default=1, help="how many files of about 385 MB (1 to 20)")
    parser.add_argument("--language", default="en", help="two letters, such as en, fr or es")
    parser.add_argument("--most", type=int, default=20_000, help="stop after this many transcripts")
    given = parser.parse_args()
    language = given.language.lower()
    if not 1 <= given.files <= 20 or not re.fullmatch(r"[a-z]{2,3}", language) or given.most < 100:
        parser.error("--files goes from 1 to 20, --language is a short code such as en, and --most is at least 100.")
    try:
        import pyarrow.parquet  # noqa: F401
    except ImportError:
        sys.exit(f"This needs one more package. Run: {sys.executable} -m pip install pyarrow")
    folder = Path(tempfile.mkdtemp(prefix="studio_commons_"))
    rows, seen, channels, tally = [], set(), Counter(), Counter()
    try:
        files = listing()
        chosen = random.Random(11).sample(files, min(given.files, len(files)))
        need = max(size for _, size in chosen)
        if shutil.disk_usage(folder).free < need * 1.2 + 5e8:
            raise RuntimeError(f"There isn't enough free space. One file needs about {need / 1e6:.0f} MB for a short while.")
        for number, (name, size) in enumerate(chosen, 1):
            print(f"File {number} of {len(chosen)}: {name}", file=sys.stderr)
            file = download(name, size, folder)
            for text in transcripts(file, language, seen, channels, tally):
                found = learn.measure(text)
                if found:
                    rows.append((f"transcript {len(rows) + 1}", found, None))
                    if len(rows) % 1000 == 0:
                        print(f"  {len(rows):,} transcripts measured", file=sys.stderr)
                if len(rows) >= given.most:
                    break
            file.unlink()
            if len(rows) >= given.most:
                break
    except (RuntimeError, urllib.error.URLError, OSError, ValueError) as err:
        reason = getattr(err, "reason", err)
        if len(rows) < 100:
            sys.exit(f"Nothing was learned. {reason}")
        print(f"Stopped early: {reason}. Going on with what was measured.", file=sys.stderr)
    except KeyboardInterrupt:
        sys.exit("Stopped. Nothing was saved.")
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    if len(rows) < 100:
        sys.exit(f"Only {len(rows)} transcripts were spoken in '{language}'. Try --files 3.")
    print(f"Read {tally['rows']:,} rows. Left out: " + (", ".join(f"{k} {v:,}" for k, v in tally.items() if k != "rows") or "none") + f". Kept {len(rows):,} transcripts from {sum(1 for c in channels.values() if c):,} channels.")
    learn.keep(f"YouTube-Commons ({language})", rows, None, "transcript",
               "This is how people usually talk on openly licensed YouTube videos. There are no view counts in it, so it shows the crowd and not the winners. Use it to know what is ordinary, and to choose on purpose when to be different.")
    print("Source: YouTube-Commons by PleIAs, videos published under CC BY. Nothing of the transcripts themselves was kept.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
