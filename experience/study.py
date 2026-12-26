#!/usr/bin/env python3
"""Measure finished work: videos, Blender scenes and web pages. learn.py uses this, and saves only the numbers.

Every number here is measured. What can't be measured from a file stays out, so there is no guessed "payoff second" and no invented
retention. The only results are the ones that you give in results.csv.

    python experience/study.py some_video.mp4 scene.blend page.html      show what is measured in each file
"""
from __future__ import annotations

import json
import re
import statistics
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve()
if __name__ != "__main__" or "--inside" not in sys.argv:
    sys.path.insert(0, str(HERE.parent.parent))

VIDEO = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
SCENE = {".blend"}
PAGE = {".html", ".htm"}
SIGNS = {
    "video": {"seconds": "length in seconds", "changes_per_minute": "big changes of picture per minute", "first_change_s": "second of the first big change", "longest_wait_s": "longest wait without a big change, in seconds",
              "cuts_per_minute": "hard cuts per minute", "middle_shot_s": "length of the middle shot in seconds", "longest_shot_s": "longest shot in seconds",
              "shot_variety": "how much shot length varies", "silent_share": "share of silence", "frozen_share": "share of frozen picture", "loudness": "loudness (LUFS)", "upright": "vertical picture"},
    "blender": {"lens_mm": "lens of the shot camera (mm)", "blurred_background": "depth of field switched on", "lamps": "number of lamps", "key_against_next": "strongest lamp divided by the next one", "area_lamps": "share of area lamps",
                "faces": "number of faces", "materials": "number of materials", "varied_roughness": "share of materials with varied roughness", "eased_keys": "share of eased keys, not linear", "seconds": "length in seconds",
                "path_traced": "rendered with Cycles"},
    "page": {"words": "words on the page", "headline_words": "words in the headline", "sections": "sections", "different_buttons": "different button texts", "first_button_at": "share of the text before the first button",
             "you_per_100": "'you' per 100 words", "we_per_100": "'we' per 100 words", "numbers_per_100": "numbers per 100 words", "sentence_words": "average sentence length", "pictures": "pictures", "form_fields": "form fields"},
}


BIG_CHANGE = 0.18        # how different two pictures half a second apart have to be. Catches slides and fades, which a cut detector misses


def kind_of(path: Path) -> str | None:
    suffix = path.suffix.lower()
    return "video" if suffix in VIDEO else "blender" if suffix in SCENE else "page" if suffix in PAGE else None


def measure(path: Path) -> dict[str, float] | None:
    """The numbers of one file, or None when it can't be read."""
    kind = kind_of(path)
    try:
        return {"video": video, "blender": scene, "page": page}[kind](path) if kind else None
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError):
        return None


# ------------------------------------------------------------------------- video

def video(path: Path) -> dict[str, float] | None:
    from layer4_sandboxes import video_playback_sim as sim
    info = sim.probe(path)
    total = info["seconds"]
    if total < 2:
        return None
    seen = sim.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-an", "-vf", f"scale=320:-2,freezedetect=n=-60dB:d=1,select='gt(scene,{sim.SCENE_THRESHOLD})',showinfo", "-f", "null", "-"]).stderr
    cuts = [float(x) for x in re.findall(r"showinfo.*?pts_time:([\d.]+)", seen)]
    cuts = [c for i, c in enumerate(cuts) if c > 0.1 and (i == 0 or c - cuts[i - 1] > 0.1)]
    edges = [0.0, *cuts, total]
    shots = [b - a for a, b in zip(edges, edges[1:])]
    frozen = sim.spans(seen, "lavfi.freezedetect.freeze", total) or sim.spans(seen, "freeze", total)
    out = {"seconds": total, "cuts_per_minute": 60 * len(cuts) / total, "middle_shot_s": statistics.median(shots), "longest_shot_s": max(shots), "frozen_share": sum(b - a for a, b in frozen) / total,
           "upright": float(info["height"] > info["width"])}
    steps = sim.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-an", "-vf", "fps=2,scale=160:-2,select='gte(scene,0)',metadata=print:key=lavfi.scene_score", "-f", "null", "-"]).stderr
    scores = [float(x) for x in re.findall(r"scene_score=([\d.]+)", steps)]
    changes = [i / 2 for i, x in enumerate(scores) if x >= BIG_CHANGE and i > 0 and not scores[i - 1] >= BIG_CHANGE]  # one fade is one change
    marks = [0.0, *changes, total]
    out.update(changes_per_minute=60 * len(changes) / total, longest_wait_s=max(b - a for a, b in zip(marks, marks[1:])))
    if changes:  # a video where nothing changes has no first change, and that isn't the same as a late one
        out["first_change_s"] = changes[0]
    if len(shots) >= 4:
        out["shot_variety"] = statistics.pstdev(shots) / statistics.mean(shots)
    if info["has_audio"]:
        heard = sim.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af", "silencedetect=n=-45dB:d=0.4,ebur128", "-f", "null", "-"]).stderr
        out["silent_share"] = min(1.0, sum(b - a for a, b in sim.spans(heard, "silence", total)) / total)
        loud = re.search(r"I:\s+(-?[\d.]+) LUFS", heard[heard.rfind("Summary:"):])
        if loud and float(loud.group(1)) > -60:
            out["loudness"] = float(loud.group(1))
    return out


# ------------------------------------------------------------------------- pages

class _Page(HTMLParser):
    HIDDEN = {"script", "style", "noscript", "template", "svg", "head"}
    EMPTY = {"img", "input", "br", "hr", "meta", "link", "source", "area", "col", "embed", "wbr", "base", "track"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.open: list[tuple[str, str]] = []
        self.words: list[str] = []
        self.headline, self.buttons, self.first_button = [], [], None
        self.sections = self.pictures = self.fields = 0

    def handle_starttag(self, tag, attrs):
        given = dict(attrs)
        self.sections += tag == "section"
        self.pictures += tag in {"img", "picture", "video"} and not (tag == "img" and any(t == "picture" for t, _ in self.open))
        self.fields += tag in {"textarea", "select"} or tag == "input" and (given.get("type") or "text").lower() not in {"hidden", "submit", "button", "image", "reset"}
        looks = f"{given.get('class') or ''} {given.get('role') or ''}".lower()
        role = "button" if tag == "button" or tag == "a" and re.search(r"\b(?:btn|button|cta)\b|btn-|button-|-btn|-button", looks) else ""
        if role:
            self.buttons.append("")
            self.first_button = len(self.words) if self.first_button is None else self.first_button
        if tag not in self.EMPTY:
            self.open.append((tag, role))

    def handle_endtag(self, tag):
        if any(t == tag for t, _ in self.open):
            while self.open.pop()[0] != tag:
                pass

    def handle_data(self, data):
        names = [t for t, _ in self.open]
        if self.HIDDEN & set(names) or not data.strip():
            return
        self.words += data.split()
        if "h1" in names:
            self.headline += data.split()
        if any(role for _, role in self.open):
            self.buttons[-1] = f"{self.buttons[-1]} {data.strip()}".strip()


def page(path: Path) -> dict[str, float] | None:
    reader = _Page()
    reader.feed(path.read_text(encoding="utf-8", errors="replace"))
    text = " ".join(reader.words)
    count = len(re.findall(r"[A-Za-z0-9']+", text))
    if count < 30:
        return None
    per = 100 / count
    sentences = [len(s.split()) for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    out = {"words": count, "sections": reader.sections, "different_buttons": len({b.lower() for b in reader.buttons if b}), "pictures": reader.pictures, "form_fields": reader.fields, "sentence_words": statistics.mean(sentences),
           "you_per_100": len(re.findall(r"\byou(?:r|'re)?\b", text, re.I)) * per, "we_per_100": len(re.findall(r"\b(?:we|our|us)\b", text, re.I)) * per, "numbers_per_100": len(re.findall(r"\b\d[\d,.]*\b", text)) * per}
    if reader.headline:
        out["headline_words"] = len(reader.headline)
    if reader.first_button is not None:
        out["first_button_at"] = reader.first_button / max(1, len(reader.words))
    return {k: float(v) for k, v in out.items()}


# ----------------------------------------------------------------------- Blender

def scene(path: Path) -> dict[str, float] | None:
    """Open the file in the background, with its own scripts switched off, because a downloaded file may contain some."""
    from layer4_sandboxes.blender_render_check import find_blender
    command = find_blender(HERE)
    if not command:
        raise RuntimeError("Blender was not found. Install it, or set STUDIO_BLENDER to its full path.")
    done = subprocess.run([*command, "--inside", str(Path(path).resolve())], capture_output=True, text=True, errors="replace", timeout=300, stdin=subprocess.DEVNULL)
    found = re.search(r"STUDIO_SCENE:(\{.*\})", done.stdout)
    if not found:
        raise ValueError(f"Blender could not read {path.name}.")
    return json.loads(found.group(1)) or None


def _curves(action):
    """The curves of an action, in the old form and in the layered form that came with Blender 4.4."""
    if hasattr(action, "layers") and len(action.layers):
        for layer in action.layers:
            for strip in layer.strips:
                for bag in getattr(strip, "channelbags", []):
                    yield from bag.fcurves
    else:
        yield from getattr(action, "fcurves", [])


def _inside(file: str) -> None:
    import bpy
    bpy.context.preferences.filepaths.use_scripts_auto_execute = False
    bpy.ops.wm.open_mainfile(filepath=file, load_ui=False, use_scripts=False)
    here = bpy.context.scene
    visible = [o for o in here.objects if not o.hide_render]
    lamps = [o.data for o in visible if o.type == "LIGHT" and o.data.energy > 0]
    out = {"lamps": len(lamps), "faces": sum(len(o.data.polygons) for o in visible if o.type == "MESH"), "path_traced": float(here.render.engine == "CYCLES")}
    if here.camera and here.camera.type == "CAMERA":
        lens = here.camera.data
        if lens.type == "PERSP":
            out["lens_mm"] = lens.lens
        out["blurred_background"] = float(lens.dof.use_dof)
    if lamps:
        out["area_lamps"] = sum(lamp.type == "AREA" for lamp in lamps) / len(lamps)
    watts = sorted((lamp.energy for lamp in lamps if lamp.type != "SUN"), reverse=True)  # a sun is measured in another unit
    if len(watts) > 1:
        out["key_against_next"] = watts[0] / watts[1]
    used = {slot.material for o in visible if o.type == "MESH" for slot in o.material_slots if slot.material and slot.material.node_tree}
    surfaces = [n for m in used for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"]
    out["materials"] = len(used)
    if surfaces:
        out["varied_roughness"] = sum(n.inputs["Roughness"].is_linked for n in surfaces) / len(surfaces)
    keys = [k.interpolation for action in bpy.data.actions for curve in _curves(action) for k in curve.keyframe_points]
    if keys:
        out["eased_keys"] = sum(k not in {"LINEAR", "CONSTANT"} for k in keys) / len(keys)
        out["seconds"] = (here.frame_end - here.frame_start + 1) / (here.render.fps / here.render.fps_base)
    print("STUDIO_SCENE:" + json.dumps({k: round(float(v), 4) for k, v in out.items()}))


if __name__ == "__main__":
    if "--inside" in sys.argv:
        _inside(sys.argv[sys.argv.index("--inside") + 1])
    elif len(sys.argv) < 2:
        sys.exit(__doc__)
    else:
        for name in sys.argv[1:]:
            print(name, json.dumps(measure(Path(name)), indent=1))
