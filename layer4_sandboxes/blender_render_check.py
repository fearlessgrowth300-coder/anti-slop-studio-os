#!/usr/bin/env python3
"""Layer 4: give the AI eyes inside Blender.

Opens a .blend file in background mode and renders small views: the shot camera
at several frames, a turnaround, and a solid black silhouette. It also measures
topology, scale, lights, exposure, movement and anything sinking through the floor. The original file is never saved.

    python layer4_sandboxes/blender_render_check.py scene.blend --out /tmp/check
    python layer4_sandboxes/blender_render_check.py scene.blend --subject Knight --frames 1,14,16,24

Finds Blender through STUDIO_BLENDER, PATH, the usual install folders, or the
`bpy` Python package. Written for Blender 4.2 and later.
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import importlib.util
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

VAULT = Path(__file__).resolve().parent.parent / "veteran_vaults" / "blender_3d_game.json"
SIZE = 400


class SandboxUnavailable(RuntimeError):
    """The tool this check depends on is missing, so nothing was verified."""


# ---------------------------------------------------------------- outside Blender

def find_blender(script: str | Path = __file__) -> list[str] | None:
    """Return the command that runs a script with bpy available."""
    me = str(Path(script).resolve())
    candidates = [os.environ.get("STUDIO_BLENDER"), shutil.which("blender"),
                  "/Applications/Blender.app/Contents/MacOS/Blender",
                  *sorted(glob.glob(r"C:\Program Files\Blender Foundation\Blender *\blender.exe"), reverse=True)]
    for exe in candidates:
        if exe and Path(exe).exists():
            return [exe, "--background", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1", "--python", me, "--"]
    if importlib.util.find_spec("bpy"):
        return [sys.executable, me]
    return None


def analyse(path: str | Path, frames: list[int] | None = None, subject: str | None = None,
            engine: str = "auto", out_dir: str | Path | None = None, timeout: int = 900) -> dict:
    cmd = find_blender()
    if not cmd:
        raise SandboxUnavailable("Blender was not found. Install it or set STUDIO_BLENDER to its full path. "
                                 "You can also submit a rendered video of the shot instead.")
    out = Path(out_dir or tempfile.mkdtemp(prefix="studio_blender_")).resolve()
    out.mkdir(parents=True, exist_ok=True)
    result = out / "report.json"
    result.unlink(missing_ok=True)
    cmd += ["--inside", str(Path(path).resolve()), "--out", str(out), "--engine", engine]
    if frames:
        cmd += ["--frames", ",".join(map(str, frames))]
    if subject:
        cmd += ["--subject", subject]
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise ValueError(f"The Blender check took longer than {timeout}s. Simplify the scene or pass fewer frames.") from None
    if not result.exists():
        tail = "\n".join((done.stderr or done.stdout).strip().splitlines()[-6:])
        raise ValueError(f"Blender could not check this file.\n{tail}")
    return json.loads(result.read_text(encoding="utf-8"))


# ----------------------------------------------------------------- inside Blender

def inside(args) -> None:
    import bpy  # first: with the bpy package, bmesh only exists after this
    import bmesh
    import numpy as np
    from mathutils import Vector

    lim = json.loads(VAULT.read_text(encoding="utf-8"))["limits"]
    out = Path(args.out)
    bpy.ops.wm.open_mainfile(filepath=args.blend, use_scripts=False)
    scene = bpy.context.scene
    hard: list[str] = []
    warn: list[str] = []

    def finish(**extra):
        report = {"kind": "blender", "hard_fails": hard, "warnings": warn, "images": [], **extra}
        (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    hidden_before = {o.name for o in scene.objects if o.hide_render}

    def _parents(o):
        while o.parent:
            o = o.parent
            yield o

    meshes = [o for o in scene.objects if o.type == "MESH" and not o.hide_render and len(o.data.polygons)]
    if not meshes:
        hard.append("There is no visible mesh in the scene.")
        return finish()

    # The subject is what we frame and check. Flat ground planes and backdrops are left out.
    def is_backdrop(o):
        dims = sorted(o.dimensions)
        return dims[0] < 0.02 * max(dims[1], 1e-6)

    if args.subject:
        root = scene.objects.get(args.subject)
        if root is None:
            hard.append(f"No object is named '{args.subject}'.")
            return finish()
        subject = [o for o in meshes if o == root or o in root.children_recursive]
    else:
        subject = [o for o in meshes if not is_backdrop(o)]
    subject = subject or meshes

    # ---- mesh health
    mesh_report = []
    for o in subject:
        bm = bmesh.new()
        bm.from_mesh(o.data)
        faces = len(bm.faces)
        ngons = sum(len(f.verts) > 4 for f in bm.faces)
        tris = sum(len(f.verts) == 3 for f in bm.faces)
        loose = sum(not e.is_manifold for e in bm.edges)
        bm.free()
        deforms = any(m.type in {"ARMATURE", "SUBSURF"} for m in o.modifiers)
        mesh_report.append({"name": o.name, "faces": faces, "tris": tris, "ngons": ngons, "non_manifold_edges": loose,
                            "scale": [round(s, 3) for s in o.scale], "deforms": deforms, "materials": len(o.data.materials)})
        if ngons and deforms:
            hard.append(f"{o.name} is rigged or subdivided but has {ngons} n-gons. They will pinch.")
        elif faces and ngons / faces > lim["ngon_share_max"]:
            warn.append(f"{o.name}: {ngons} of {faces} faces are n-gons.")
        if loose:
            warn.append(f"{o.name}: {loose} non-manifold edges. Fine for open surfaces, a problem for solid ones.")
        if any(abs(s - 1) > 0.001 for s in o.scale):
            hard.append(f"{o.name}: scale is not applied {[round(s, 2) for s in o.scale]}. Apply it (Ctrl+A, Scale).")
        if not any(o.data.materials):
            warn.append(f"{o.name} has no material.")

    # ---- plastic look: every material with the same plain roughness
    roughness = {}
    for m in {m for o in subject for m in o.data.materials if m and m.node_tree}:
        for node in m.node_tree.nodes:
            if node.type == "BSDF_PRINCIPLED" and not node.inputs["Roughness"].is_linked:
                roughness[m.name] = round(node.inputs["Roughness"].default_value, 2)
    if len(roughness) > 1 and len(set(roughness.values())) == 1:
        warn.append(f"All {len(roughness)} materials have the same plain roughness ({next(iter(roughness.values()))}), which looks like plastic.")

    # ---- PBR values: base colour and metal
    for m in {m for o in subject for m in o.data.materials if m and m.node_tree}:
        for node in m.node_tree.nodes:
            if node.type != "BSDF_PRINCIPLED":
                continue
            colour, metal = node.inputs["Base Color"], node.inputs["Metallic"]
            if not colour.is_linked:
                rgb = list(colour.default_value)[:3]
                if max(rgb) <= 0.001 or min(rgb) >= 0.999:
                    hard.append(f"Material {m.name} is pure {'black' if max(rgb) <= 0.001 else 'white'}. Real surfaces stay between {lim['albedo_min']} and {lim['albedo_max']}.")
                elif max(rgb) < lim["albedo_min"] or min(rgb) > lim["albedo_max"]:
                    warn.append(f"Material {m.name} has a base colour outside the real range ({lim['albedo_min']} to {lim['albedo_max']}).")
            if not metal.is_linked and 0.1 < metal.default_value < 0.9:
                warn.append(f"Material {m.name} is {metal.default_value:.0%} metal. Real materials are either metal or not.")

    # ---- texel density: how much texture each square metre gets, compared between objects
    density = {}
    for o in subject:
        layer = o.data.uv_layers.active
        if not layer:
            continue
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bm.transform(o.matrix_world)
        bmesh.ops.triangulate(bm, faces=bm.faces)
        uv = bm.loops.layers.uv[layer.name]
        flat = 0.0
        for f in bm.faces:
            a, b, c = (loop[uv].uv for loop in f.loops)
            flat += abs((b - a).cross(c - a)) / 2
        area = sum(f.calc_area() for f in bm.faces)
        bm.free()
        if flat > 0 and area > 0:
            density[o.name] = round(math.sqrt(flat / area), 3)
            sizes = [n.image.size[0] for m in o.data.materials if m and m.node_tree for n in m.node_tree.nodes if n.type == "TEX_IMAGE" and n.image and n.image.size[0]]
            if sizes:
                pixels = density[o.name] * max(sizes)
                if not lim["texel_px_per_m_min"] <= pixels <= lim["texel_px_per_m_max"]:
                    warn.append(f"{o.name} gets about {pixels:.0f} texture pixels per metre. The budget is {lim['texel_px_per_m_min']} to {lim['texel_px_per_m_max']}.")
    if len(density) > 1 and max(density.values()) / min(density.values()) > lim["texel_density_ratio_max"]:
        sharp, soft = max(density, key=density.get), min(density, key=density.get)
        warn.append(f"Texture sharpness doesn't match: {sharp} gets {density[sharp] / density[soft]:.1f} times the texel density of {soft}.")

    # ---- movement, sampled frame by frame so it works with every action type
    fps = scene.render.fps / scene.render.fps_base
    first, last = scene.frame_start, scene.frame_end
    sample = range(first, min(last, first + 600) + 1)
    movers = [o for o in scene.objects if o.animation_data or o.parent or o.constraints or o.type == "ARMATURE"]
    tracks: dict[str, list] = {}
    for f in sample:
        scene.frame_set(f)
        for o in movers:
            tracks.setdefault(o.name, []).append(o.matrix_world.translation.copy())
            if o.type == "ARMATURE" and o.pose:
                for b in o.pose.bones:
                    tracks.setdefault(f"{o.name}/{b.name}", []).append(o.matrix_world @ b.tail)
    motion = []
    for name, points in tracks.items():
        speed = np.array([(b - a).length for a, b in zip(points, points[1:])])
        if speed.size < 3 or speed.max() < 1e-4:
            continue
        moving = speed > speed.max() * 0.02
        inner = speed[moving]
        variation = float(inner.std() / inner.mean())
        # A hold is a still stretch with movement on both sides. That is what a hit-stop looks like.
        holds, start = [], None
        for i, m in enumerate(moving):
            if not m and start is None:
                start = i
            if m and start is not None:
                if start > 0:
                    holds.append({"frame": first + start, "frames": i - start})
                start = None
        motion.append({"name": name, "peak_speed_m_per_s": round(float(speed.max() * fps), 2),
                       "speed_variation": round(variation, 3), "holds": holds})
        if inner.size >= 6 and variation < lim["constant_speed_variation_min"]:
            warn.append(f"{name} moves at a constant speed, which looks weightless. Shape the curve.")
    motion.sort(key=lambda m: -m["peak_speed_m_per_s"])

    # ---- floor: the largest thin, level surface. Anything standing over it must not sink into it.
    def world_points(o):
        evaluated = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
        mesh = evaluated.to_mesh()
        flat = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
        mesh.vertices.foreach_get("co", flat)
        evaluated.to_mesh_clear()
        matrix = np.array(evaluated.matrix_world)
        return flat.reshape(-1, 3) @ matrix[:3, :3].T + matrix[:3, 3]

    floors = []
    for o in meshes:
        if o in subject:
            continue
        pts = world_points(o)
        size = pts.max(0) - pts.min(0)
        if size[2] <= 0.02 * max(size[0], size[1]):
            floors.append((float(size[0] * size[1]), o.name, float(pts[:, 2].max()), pts.min(0), pts.max(0)))
    floor_report = None
    if floors:
        _, floor_name, top, low_corner, high_corner = max(floors, key=lambda f: f[0])
        floor_report = {"name": floor_name, "height": round(top, 3), "sunk": []}
        step = max(1, len(sample) // 24)
        deepest: dict[str, tuple[float, int]] = {}
        for f in (list(sample)[::step] if movers else [first]):
            scene.frame_set(f)
            for o in subject:
                pts = world_points(o)
                over = (pts[:, 0] > low_corner[0]) & (pts[:, 0] < high_corner[0]) & (pts[:, 1] > low_corner[1]) & (pts[:, 1] < high_corner[1])
                if not over.any():
                    continue
                depth = top - float(pts[over, 2].min())
                allowed = max(0.01, 0.02 * float(np.ptp(pts[:, 2])))
                if depth > allowed and depth > deepest.get(o.name, (0, 0))[0]:
                    deepest[o.name] = (depth, f)
        for name, (depth, f) in deepest.items():
            floor_report["sunk"].append({"object": name, "depth_m": round(depth, 3), "frame": f})
            warn.append(f"{name} sinks {depth:.2f} m into {floor_name} at frame {f}.")

    # ---- a fingerprint of every object, so a later version can prove what didn't change
    prints = {o.name: hashlib.sha256() for o in meshes}
    for o in meshes:
        prints[o.name].update(repr([m.name if m else None for m in o.data.materials]).encode())
        prints[o.name].update(np.round(np.array([v.co for v in o.data.vertices], dtype=np.float64), 3).tobytes())
    for f in sorted({first, last, *(first + (last - first) * k // 4 for k in (1, 2, 3))}):
        scene.frame_set(f)
        for o in meshes:
            prints[o.name].update((np.round(np.array(o.matrix_world, dtype=np.float64), 3) + 0.0).tobytes())
    parts = {f"object:{name}": h.hexdigest()[:16] for name, h in prints.items()}

    # ---- lights and camera
    lights = [{"name": o.name, "type": o.data.type, "energy": round(o.data.energy, 1)}
              for o in scene.objects if o.type == "LIGHT" and not o.hide_render]
    if len(lights) == 1:
        warn.append("There is only one light. Check that the subject separates from the background.")
    camera = scene.camera
    cam_report = None
    if camera is None:
        hard.append("The scene has no active camera, so there is no shot.")
    else:
        cam_report = {"name": camera.name, "lens_mm": round(camera.data.lens, 1), "animated": camera.name in {m["name"] for m in motion}}
        if camera.data.type == "PERSP" and not lim["camera_lens_min_mm"] <= camera.data.lens <= lim["camera_lens_max_mm"]:
            warn.append(f"Camera lens is {camera.data.lens:.0f} mm, outside the usual range. Make sure that's deliberate.")

    # ---- render settings, changed in memory only
    r = scene.render
    ratio = r.resolution_y / r.resolution_x
    width, height = (SIZE, round(SIZE * ratio)) if ratio <= 1 else (round(SIZE / ratio), SIZE)
    r.resolution_percentage = 100
    r.use_border = False
    r.use_compositing = r.use_sequencer = False
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGBA"
    no_display = sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    engine = args.engine
    if engine == "auto":
        engine = "CYCLES" if no_display else r.engine
    r.engine = engine
    if engine == "CYCLES":
        scene.cycles.samples = 24
        scene.cycles.use_denoising = False
        scene.cycles.use_adaptive_sampling = True
        if no_display:
            scene.cycles.device = "CPU"
    elif hasattr(scene, "eevee"):
        scene.eevee.taa_render_samples = 16

    def shoot(name, cam, w, h):
        scene.camera = cam
        r.resolution_x, r.resolution_y = w, h
        r.filepath = str(out / f"{name}.png")
        bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(r.filepath, check_existing=False)
        px = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(px)
        bpy.data.images.remove(img)
        return px.reshape(h, w, 4)

    def save_sheet(name, tiles, columns):
        h = max(t.shape[0] for t in tiles)
        w = max(t.shape[1] for t in tiles)
        rows = -(-len(tiles) // columns)
        sheet = np.ones((rows * (h + 6), columns * (w + 6), 4), dtype=np.float32)
        for i, t in enumerate(tiles):
            row, col = rows - 1 - i // columns, i % columns  # Blender stores pixels from the bottom up
            sheet[row * (h + 6):row * (h + 6) + t.shape[0], col * (w + 6):col * (w + 6) + t.shape[1]] = t
        sheet[..., 3] = 1
        img = bpy.data.images.new(name, sheet.shape[1], sheet.shape[0])
        img.pixels.foreach_set(sheet.ravel())
        img.filepath_raw = str(out / f"{name}.png")
        img.file_format = "PNG"
        img.save()
        return img.filepath_raw

    images, guide = [], []
    frames = args.frames or sorted({first, first + (last - first) // 3, first + 2 * (last - first) // 3, last})
    # Without a request for certain frames, add the first hold: that's where an impact would be.
    if not args.frames:
        hold = next((h for m in motion for h in m["holds"]), None)
        if hold:
            frames = sorted({*frames, hold["frame"]})
    if not motion:
        frames = frames[:1]
    frames = [f for f in frames if first <= f <= last][:8] or [first]

    # ---- the shot itself
    coverage = None
    if camera:
        shots = []
        for f in frames:
            scene.frame_set(f)
            shot = shoot(f"shot_{f:04d}", camera, width, height)
            shots.append(shot)
            brightness = float(shot[..., :3].mean())
            if brightness < lim["camera_mean_brightness_min"]:
                hard.append(f"Frame {f} is almost black in the camera (brightness {brightness:.2f}).")
            elif brightness > lim["camera_mean_brightness_max"]:
                hard.append(f"Frame {f} is blown out in the camera (brightness {brightness:.2f}).")
        images.append(save_sheet("sheet_shot", shots, min(4, len(shots))))
        guide.append(f"sheet_shot: the shot camera at frames {frames}")

    # ---- turnaround of the subject
    key = frames[len(frames) // 2]
    scene.frame_set(key)
    dg = bpy.context.evaluated_depsgraph_get()
    corners = [o.evaluated_get(dg).matrix_world @ Vector(c) for o in subject for c in o.evaluated_get(dg).bound_box]
    low = Vector([min(c[i] for c in corners) for i in range(3)])
    high = Vector([max(c[i] for c in corners) for i in range(3)])
    centre, radius = (low + high) / 2, max((high - low).length / 2, 0.01)
    data = bpy.data.cameras.new("studio_check")
    data.lens = 50
    data.clip_start, data.clip_end = radius / 100, radius * 100
    helper = bpy.data.objects.new("studio_check", data)
    scene.collection.objects.link(helper)
    distance = radius / math.sin(data.angle / 2) * 1.05
    turns = []
    for name, direction in (("front", (0, -1, 0.1)), ("side", (1, 0, 0.1)), ("three_quarter", (0.8, -1, 0.5)), ("top", (0, -0.01, 1)),
                            ("ground", (0.6, -1, 0.02))):
        way = Vector(direction).normalized()
        helper.location = centre + way * distance
        helper.rotation_euler = (-way).to_track_quat("-Z", "Y").to_euler()
        turns.append(shoot(f"turn_{name}", helper, SIZE // 2, SIZE // 2))
    images.append(save_sheet("sheet_turnaround", turns, 5))
    guide.append(f"sheet_turnaround: front, side, three-quarter, top and ground level at frame {key}")

    # ---- silhouettes: subject only, solid black on white
    r.film_transparent = True
    for o in scene.objects:
        if o not in subject and o.type not in {"CAMERA", "LIGHT", "ARMATURE", "EMPTY"}:
            o.hide_render = True
    outlines = []
    for f in (frames if camera else [key]):
        scene.frame_set(f)
        alpha = shoot(f"silhouette_{f:04d}", camera or helper, width, height)[..., 3]
        flat = np.ones((*alpha.shape, 4), dtype=np.float32)
        flat[..., :3] = (1 - alpha)[..., None]
        outlines.append(flat)
        if camera:
            coverage = float((alpha > 0.5).mean())
            if coverage < 0.0005:
                warn.append(f"Frame {f}: the subject is not in the camera's view.")
            elif coverage < lim["subject_coverage_min"]:
                warn.append(f"Frame {f}: the subject fills only {coverage:.1%} of the frame.")
            elif coverage > lim["subject_coverage_max"]:
                warn.append(f"Frame {f}: the subject fills {coverage:.0%} of the frame, so there is no readable outline.")
    images.append(save_sheet("sheet_silhouette", outlines, min(4, len(outlines))))
    guide.append(f"sheet_silhouette: subject outline at frames {frames if camera else [key]}")

    objects = [{"name": o.name, "groups": [p.name for p in _parents(o)] + [c.name for c in o.users_collection if c != scene.collection]}
               for o in scene.objects if o.type in {"MESH", "CURVE", "SURFACE", "META", "FONT"} and o.name not in hidden_before]
    finish(objects=objects, parts=parts, floor=floor_report, blender=bpy.app.version_string, engine=engine, fps=round(fps, 2), frame_range=[first, last], subject=[o.name for o in subject],
           meshes=mesh_report, texel_density=density, roughness=roughness, lights=lights, camera=cam_report, motion=motion[:12], images=images, image_guide="; ".join(guide))


def main() -> int:
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("blend")
    ap.add_argument("--out", help="folder for the renders")
    ap.add_argument("--frames", type=lambda s: [int(x) for x in s.split(",")], help="for example 1,14,16")
    ap.add_argument("--subject", help="object to frame and check, including its children")
    ap.add_argument("--engine", default="auto", help="auto, CYCLES, BLENDER_EEVEE or BLENDER_WORKBENCH")
    ap.add_argument("--inside", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.inside:
        inside(args)
        return 0
    try:
        report = analyse(args.blend, args.frames, args.subject, args.engine, args.out)
    except (SandboxUnavailable, ValueError) as err:
        print(f"NOT CHECKED: {err}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 1 if report["hard_fails"] else 0


if __name__ == "__main__":
    sys.exit(main())
