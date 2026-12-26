"""Ready-made render functions for Studio(render=...)."""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from ._engine import blender_render_check

RUNNER = '''
import bpy, sys, traceback
code, out = sys.argv[-2:]
bpy.ops.wm.read_factory_settings(use_empty=True)
try:
    exec(compile(open(code, encoding="utf-8").read(), "scene.py", "exec"), {"__name__": "__main__"})
except BaseException:
    traceback.print_exc()
    sys.exit(1)
bpy.ops.wm.save_as_mainfile(filepath=out)
'''


def render_in_blender(draft: str, blueprint: dict, timeout: int = 600) -> str:
    """Run the AI's Blender script and return the saved .blend file.

    This runs code written by an AI on your computer, with your permissions. Use a container or a spare account if you
    don't want to trust it.
    """
    folder = Path(tempfile.mkdtemp(prefix="studio_scene_"))
    runner, code, out = folder / "runner.py", folder / "scene.py", folder / "scene.blend"
    runner.write_text(RUNNER, encoding="utf-8")
    code.write_text(draft, encoding="utf-8")
    command = blender_render_check.find_blender(runner)
    if not command:
        from .studio import StudioError
        raise StudioError("Blender was not found. Install it, or set STUDIO_BLENDER to its full path.")
    done = subprocess.run([*command, str(code), str(out)], capture_output=True, text=True, errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
    if not out.exists():
        raise RuntimeError("The Blender script failed:\n" + "\n".join((done.stderr or done.stdout).strip().splitlines()[-8:]))
    return str(out)
