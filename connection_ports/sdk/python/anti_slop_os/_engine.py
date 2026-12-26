"""Finds the five layers, either inside the installed package or in the repo around it."""
import sys
from pathlib import Path

_here = Path(__file__).resolve().parent
ROOT = _here / "_studio" if (_here / "_studio").is_dir() else _here.parents[3]
for folder in (ROOT, ROOT / "mcp_server"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import interceptor  # noqa: E402
import tool_locks  # noqa: E402
from direction_room import direction_gate  # noqa: E402
from experience import hook_judge, library  # noqa: E402
from feedback_loop import retention_doctor, shot_surgery  # noqa: E402
from layer0_creator_memory.memory_store import CreatorMemoryStore  # noqa: E402
from layer3_blueprint_gate import surgical_patch, why_gate  # noqa: E402
from layer4_sandboxes import blender_render_check, loopback  # noqa: E402
from layer5_ruthless_critic import rejection_loop  # noqa: E402

__all__ = ["ROOT", "direction_gate", "hook_judge", "library", "retention_doctor", "shot_surgery", "CreatorMemoryStore", "surgical_patch", "interceptor", "tool_locks", "why_gate", "loopback", "blender_render_check", "rejection_loop"]
