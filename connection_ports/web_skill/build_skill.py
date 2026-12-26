#!/usr/bin/env python3
"""Pack SKILL.md and the knowledge vault into one zip that can be uploaded.

    python connection_ports/web_skill/build_skill.py           rebuild the zip after changing a rulebook
    python connection_ports/web_skill/build_skill.py --check   exit with 1 if the zip is out of date
"""
import io
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
OUT = HERE / "anti-slop-studio-skill.zip"
PARTS = ["SKILL.md", "PROJECT_INSTRUCTIONS.md", "state_machine.json", "experience", "direction_room", "layer0_creator_memory", "feedback_loop", "layer1_psychology", "veteran_vaults", "layer3_blueprint_gate", "layer4_sandboxes",
         "layer5_ruthless_critic/director_persona.md"]


def build() -> bytes:
    files = []
    for part in PARTS:
        path = ROOT / part
        files += [path] if path.is_file() else [f for f in path.rglob("*") if f.is_file() and "__pycache__" not in f.parts]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for file in sorted(files, key=lambda f: f.relative_to(ROOT).as_posix()):
            info = zipfile.ZipInfo("anti-slop-studio-os/" + file.relative_to(ROOT).as_posix(), (2026, 1, 1, 0, 0, 0))  # fixed date: same input, same zip
            info.external_attr, info.create_system = 0o644 << 16, 3
            archive.writestr(info, file.read_bytes().replace(b"\r\n", b"\n"), zipfile.ZIP_STORED)
    return buffer.getvalue()


if __name__ == "__main__":
    data = build()
    if sys.argv[1:] == ["--check"]:
        fresh = OUT.exists() and OUT.read_bytes() == data
        print("The zip is up to date." if fresh else "The zip is out of date. Run this file without --check.")
        sys.exit(0 if fresh else 1)
    OUT.write_bytes(data)
    print(f"Wrote {OUT} ({len(data) // 1024} KB)")
