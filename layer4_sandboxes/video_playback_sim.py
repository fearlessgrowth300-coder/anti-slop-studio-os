#!/usr/bin/env python3
"""Layer 4: make the AI watch and listen to its own edit.

Uses ffmpeg to pull one frame for every second, the frames right after each cut,
and a drawing of the sound wave. Also measures cuts, shot lengths, frozen picture,
black frames, silence and loudness.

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

VAULT = Path(__file__).resolve().parent.parent / "veteran_vaults" / "video_editing_pro.json"
SCENE_THRESHOLD = 0.3
MAX_CUT_FRAMES = 16
PER_SHEET = 30       # 6 x 5
MAX_SECOND_FRAMES = 120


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
    turned = next((s.get("rotation") for s in video.get("side_data_list") or [] if "rotation" in s), 0)
    if abs(int(float(turned or 0))) % 180 == 90:  # phones store a vertical video lying down, with a note to turn it
        video["width"], video["height"] = video["height"], video["width"]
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


FIT = "scale=240:240:force_original_aspect_ratio=decrease,pad=240:240:(ow-iw)/2:(oh-ih)/2,setsar=1"


def every_second(path: Path, info: dict, out: Path) -> tuple[list[Path], float]:
    """One frame per second in sheets of 30, read left to right. Long videos get wider steps, and the step is reported."""
    step = float(max(1, -(-int(info["seconds"]) // MAX_SECOND_FRAMES)))
    for old in out.glob(f"{path.stem}_seconds_*.jpg"):
        old.unlink()
    run(["ffmpeg", "-v", "error", "-y", "-i", str(path), "-an", "-vf",
         f"select='isnan(prev_selected_t)+gte(t-prev_selected_t,{step - 0.001})',{FIT},tile=6x{PER_SHEET // 6}:padding=4:color=white",
         "-fps_mode", "vfr", "-pix_fmt", "yuvj420p", str(out / f"{path.stem}_seconds_%02d.jpg")])
    return sorted(out.glob(f"{path.stem}_seconds_*.jpg")), step


def cut_frames(path: Path, info: dict, cuts: list[float], out: Path, ad: bool = False) -> tuple[Path | None, list[float]]:
    """The first moments, and the first frame after each cut. These are the frames that one-second steps can miss."""
    last = max(0.0, info["seconds"] - 0.1)
    # An ad is won or lost in its first two seconds and its last three, so those are always shown.
    fixed = [0.0, 0.5, 1.0, 1.5, 2.0, last - 2.5, last - 1.2, last] if ad else [0.0, 0.25, 0.5]
    fixed = {round(min(max(t, 0.0), last), 2) for t in fixed}
    after_cuts = [round(min(c + 0.04, last), 2) for c in cuts]
    times = sorted(fixed | set(after_cuts[:MAX_CUT_FRAMES - len(fixed)]))
    with tempfile.TemporaryDirectory() as tmp:
        kept = []
        for t in times:
            frame = Path(tmp) / f"{len(kept):03d}.jpg"
            run(["ffmpeg", "-v", "error", "-y", "-ss", str(t), "-i", str(path), "-frames:v", "1", "-vf", FIT, "-pix_fmt", "yuvj420p", str(frame)])
            if frame.exists():
                kept.append(t)
        if not kept:
            return None, []
        sheet = out / f"{path.stem}_cuts.jpg"
        run(["ffmpeg", "-v", "error", "-y", "-i", str(Path(tmp) / "%03d.jpg"), "-frames:v", "1",
             "-vf", f"tile=4x{-(-len(kept) // 4)}:padding=4:color=white", str(sheet)])
        return (sheet if sheet.exists() else None), kept


def waveform(path: Path, info: dict, out: Path) -> tuple[Path | None, int]:
    """Draw the sound wave with a vertical line at a regular number of seconds."""
    sheet = out / f"{path.stem}_waveform.png"
    grid = next((g for g in (1, 5, 10, 30, 60) if info["seconds"] / g <= 40), 300)
    width = 1200
    spacing = max(2, round(width * grid / max(info["seconds"], 0.1)))
    run(["ffmpeg", "-v", "error", "-y", "-i", str(path), "-filter_complex",
         f"color=white:s={width}x260,drawgrid=w={spacing}:h=0:t=1:c=gray@0.6[bg];"
         f"[0:a]aformat=channel_layouts=mono,showwavespic=s={width}x260:colors=0x1F5FBF:scale=sqrt[w];[bg][w]overlay=format=auto",
         "-frames:v", "1", str(sheet)])
    return (sheet if sheet.exists() else None), grid


def analyse(path: str | Path, target_seconds: float | None = None, holds: list | None = None,
            silent_ok: bool = False, aspect: str | None = None, out_dir: str | Path | None = None,
            loudness_target: float | None = None, ad: bool = False) -> dict:
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        raise SandboxUnavailable("ffmpeg and ffprobe are not installed. Install ffmpeg, then submit again.")
    path = Path(path)
    out = Path(out_dir or tempfile.mkdtemp(prefix="studio_video_"))
    out.mkdir(parents=True, exist_ok=True)
    lim = json.loads(VAULT.read_text(encoding="utf-8"))["limits"]
    if loudness_target is not None:
        lim["loudness_target_lufs"] = loudness_target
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

    seconds, step = every_second(path, info, out)
    cut_sheet, cut_times = cut_frames(path, info, cuts, out, ad)
    images = [str(p) for p in seconds]
    guide = [f"{len(seconds)} sheet(s) with one frame every {step:g}s from 0s, 6 per row, 30 per sheet"]
    if cut_sheet:
        images.append(str(cut_sheet))
        guide.append(f"one sheet with the opening, {"the ending " if ad else ""}and the first frame after each cut, 4 per row, at seconds {cut_times}")
    if info["has_audio"]:
        wave, grid = waveform(path, info, out)
        if wave:
            images.append(str(wave))
            guide.append(f"the sound wave from 0s to {total:.1f}s, left to right, with a grey line every {grid}s")
    return {"kind": "video", **info, "cuts": [round(c, 2) for c in cuts], "shot_lengths": shots,
            "freezes": [(round(a, 2), round(b, 2)) for a, b in freezes], "audio": audio, "frame_every_s": step, "ad": ad,
            "hard_fails": hard, "warnings": warn, "images": images, "image_guide": "; ".join(guide)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--out", help="folder for the pictures")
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
