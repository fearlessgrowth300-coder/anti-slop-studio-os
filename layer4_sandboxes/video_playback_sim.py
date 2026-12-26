#!/usr/bin/env python3
"""Layer 4: make the AI watch and listen to its own edit.

Uses ffmpeg to pull frames into one contact sheet and to measure the timing:
cuts, shot lengths, frozen picture, black frames, silence and loudness.

    python layer4_sandboxes/video_playback_sim.py draft.mp4 --out /tmp/check

Needs ffmpeg and ffprobe on PATH.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

VAULT = Path(__file__).resolve().parent.parent / "layer2_veteran_vaults" / "video_editing_pro.json"
SCENE_THRESHOLD = 0.3
MAX_FRAMES = 16


class SandboxUnavailable(RuntimeError):
    """The tool this check depends on is missing, so nothing was verified."""


def run(cmd: list[str], timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)


def probe(path: Path) -> dict:
    out = run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)])
    if out.returncode:
        raise ValueError(f"ffprobe could not read {path.name}: {out.stderr.strip()[:300]}")
    data = json.loads(out.stdout)
    video = next((s for s in data["streams"] if s["codec_type"] == "video"), None)
    if not video:
        raise ValueError(f"{path.name} has no video stream.")
    num, den = (video.get("avg_frame_rate") or "0/1").split("/")
    return {
        "seconds": float(data["format"].get("duration") or video.get("duration") or 0),
        "width": video["width"], "height": video["height"],
        "fps": round(float(num) / float(den), 3) if float(den) else 0,
        "has_audio": any(s["codec_type"] == "audio" for s in data["streams"]),
    }


def spans(log: str, name: str, total: float) -> list[tuple[float, float]]:
    """Read start/end pairs that ffmpeg filters print. An open span runs to the end."""
    starts = [float(x) for x in re.findall(rf"{name}_start: ?(-?[\d.]+)", log)]
    ends = [float(x) for x in re.findall(rf"{name}_end: ?(-?[\d.]+)", log)]
    return [(max(0.0, s), ends[i] if i < len(ends) else total) for i, s in enumerate(starts)]


def is_planned(start: float, end: float, holds: list[dict]) -> bool:
    return any(h["start"] - 0.25 <= start and end <= h["end"] + 0.25 for h in holds)


def contact_sheet(path: Path, info: dict, cuts: list[float], out: Path) -> tuple[Path | None, list[float]]:
    total = info["seconds"]
    last = max(0.0, total - max(0.1, 2 / (info["fps"] or 25)))
    wanted = [0.0, 0.5, 1.0, 2.0, 3.0] + [c + 0.05 for c in cuts[:8]]
    spare = max(3, MAX_FRAMES - len(wanted))
    wanted += [last * (i + 1) / spare for i in range(spare)]
    times: list[float] = []
    for t in sorted(min(t, last) for t in wanted):
        if not times or t - times[-1] > 0.15:
            times.append(round(t, 2))
    times = times[:MAX_FRAMES - 1] + ([round(last, 2)] if len(times) >= MAX_FRAMES else times[MAX_FRAMES - 1:])

    with tempfile.TemporaryDirectory() as tmp:
        kept = []
        for t in times:
            frame = Path(tmp) / f"{len(kept):03d}.jpg"
            run(["ffmpeg", "-v", "error", "-y", "-ss", str(t), "-i", str(path), "-frames:v", "1",
                 "-vf", "scale=320:320:force_original_aspect_ratio=decrease,pad=320:320:(ow-iw)/2:(oh-ih)/2,setsar=1",
                 "-pix_fmt", "yuvj420p", str(frame)])
            if frame.exists():
                kept.append(t)
        if not kept:
            return None, []
        rows = -(-len(kept) // 4)
        sheet = out / f"{path.stem}_frames.jpg"
        run(["ffmpeg", "-v", "error", "-y", "-i", str(Path(tmp) / "%03d.jpg"), "-frames:v", "1",
             "-vf", f"tile=4x{rows}:padding=6:color=white", str(sheet)])
        return (sheet if sheet.exists() else None), kept


def analyse(path: str | Path, target_seconds: float | None = None, holds: list | None = None,
            silent_ok: bool = False, aspect: str | None = None, out_dir: str | Path | None = None) -> dict:
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        raise SandboxUnavailable("ffmpeg and ffprobe are not installed. Install ffmpeg, then submit again.")
    path = Path(path)
    out = Path(out_dir or tempfile.mkdtemp(prefix="studio_video_"))
    out.mkdir(parents=True, exist_ok=True)
    lim = json.loads(VAULT.read_text(encoding="utf-8"))["limits"]
    holds = holds or []
    info = probe(path)
    total = info["seconds"]
    hard, warn = [], []

    log = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-an", "-vf",
               f"scale=480:-2,blackdetect=d=0.1:pix_th=0.08,freezedetect=n=-60dB:d=1,select='gt(scene,{SCENE_THRESHOLD})',showinfo",
               "-f", "null", "-"]).stderr
    cuts = [float(x) for x in re.findall(r"showinfo.*?pts_time:([\d.]+)", log)]
    cuts = [c for i, c in enumerate(cuts) if c > 0.1 and (i == 0 or c - cuts[i - 1] > 0.1)]
    freezes = spans(log, "lavfi.freezedetect.freeze", total) or spans(log, "freeze", total)
    blacks = [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", log)]

    edges = [0.0] + cuts + [total]
    shots = [round(b - a, 2) for a, b in zip(edges, edges[1:])]
    long_limit = lim["longest_shot_max_s_short_form"] if total <= lim["short_form_under_s"] else lim["longest_shot_max_s_long_form"]

    for start, end in blacks:
        if start < 0.05 and end - start > lim["black_open_max_s"] and not is_planned(start, end, holds):
            hard.append(f"Opens on {end - start:.1f}s of black. The first frame should already be interesting.")
        elif start >= 0.05 and end - start > 0.5 and end < total - 0.1 and not is_planned(start, end, holds):
            warn.append(f"Black picture from {start:.1f}s to {end:.1f}s.")
    for start, end in freezes:
        if end - start > lim["freeze_max_s"] and not is_planned(start, end, holds):
            hard.append(f"The picture is frozen from {start:.1f}s to {end:.1f}s. Cut it, or list it in specs.intentional_holds with a reason.")
    if cuts and cuts[0] > lim["first_visual_change_max_s"]:
        warn.append(f"First cut is at {cuts[0]:.1f}s. Check that something else changes in the first {lim['first_visual_change_max_s']:.0f}s.")
    for i, length in enumerate(shots):
        if length > long_limit:
            warn.append(f"Shot {i + 1} ({edges[i]:.1f}s to {edges[i + 1]:.1f}s) lasts {length:.1f}s. Does it earn that?")
    if len(shots) >= 5:
        middle = shots[1:-1]
        variation = statistics.pstdev(middle) / statistics.mean(middle)
        if variation < lim["even_rhythm_variation_min"]:
            warn.append(f"Shots are nearly all the same length (variation {variation:.2f}). The rhythm will feel mechanical.")

    audio: dict = {"present": info["has_audio"]}
    if info["has_audio"]:
        alog = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af",
                    f"silencedetect=n=-45dB:d={lim['dead_air_max_s']},ebur128=peak=true", "-f", "null", "-"]).stderr
        summary = alog[alog.rfind("Summary:"):]
        lufs = re.search(r"I:\s+(-?[\d.]+|-inf) LUFS", summary)
        peak = re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", summary)
        audio["lufs"] = float(lufs.group(1)) if lufs else None
        audio["true_peak_db"] = float(peak.group(1)) if peak else None
        audio["silences"] = [(round(a, 2), round(b, 2)) for a, b in spans(alog, "silence", total)]
        whole_track_silent = audio["lufs"] is not None and audio["lufs"] <= -60
        if whole_track_silent and not silent_ok:
            hard.append("The audio track is silent from start to end.")
        elif not whole_track_silent:
            for start, end in audio["silences"]:
                if not is_planned(start, end, holds):
                    hard.append(f"Dead air from {start:.1f}s to {end:.1f}s. Fill it, cut it, or list it in specs.intentional_holds.")
            if audio["lufs"] is not None and abs(audio["lufs"] - lim["loudness_target_lufs"]) > lim["loudness_tolerance_lu"]:
                warn.append(f"Loudness is {audio['lufs']} LUFS. Studio target is about {lim['loudness_target_lufs']}.")
            if audio["true_peak_db"] is not None and audio["true_peak_db"] > lim["true_peak_max_db"]:
                warn.append(f"True peak is {audio['true_peak_db']} dB, so it may distort after upload.")
    elif not silent_ok:
        hard.append("There is no audio track. Add sound, or set specs.silent to true in the blueprint.")

    if target_seconds and abs(total - target_seconds) / target_seconds > 0.2:
        hard.append(f"Runs {total:.1f}s. The blueprint says {target_seconds:.0f}s.")
    if aspect:
        w, h = (float(x) for x in aspect.split(":"))
        if abs(info["width"] / info["height"] - w / h) > 0.03:
            hard.append(f"Frame is {info['width']}x{info['height']}. The blueprint says {aspect}.")

    sheet, times = contact_sheet(path, info, cuts, out)
    return {"kind": "video", **info, "cuts": [round(c, 2) for c in cuts], "shot_lengths": shots,
            "freezes": [(round(a, 2), round(b, 2)) for a, b in freezes], "audio": audio,
            "hard_fails": hard, "warnings": warn,
            "images": [str(sheet)] if sheet else [],
            "image_guide": f"Contact sheet, left to right then down, at seconds: {times}"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--out", help="folder for the contact sheet")
    ap.add_argument("--target-seconds", type=float)
    ap.add_argument("--aspect", help="for example 9:16")
    ap.add_argument("--silent-ok", action="store_true")
    args = ap.parse_args()
    try:
        report = analyse(args.video, args.target_seconds, silent_ok=args.silent_ok, aspect=args.aspect, out_dir=args.out)
    except (SandboxUnavailable, ValueError) as err:
        print(f"NOT CHECKED: {err}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 1 if report["hard_fails"] else 0


if __name__ == "__main__":
    sys.exit(main())
