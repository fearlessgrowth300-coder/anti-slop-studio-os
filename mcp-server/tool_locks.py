#!/usr/bin/env python3
"""Keeps Blender, video and script tools locked until a blueprint is approved.

It can block in two places:

    --hook                   Hook that runs before each tool call. Blocks any matching tool in the session.
                             Understands Claude Code, Cursor, VS Code (Copilot) and Devin Desktop (Windsurf).
    --wrap TOPIC -- COMMAND  Sits in front of another MCP server (for example blender-mcp) in any
                             MCP app. Locked calls never reach that server.

And for you, the human:

    --status   show the current job
    --off      switch the studio off
    --on       switch it back on
    --reset    forget the current job
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from layer1_psychology.subtext_scanner import check_reading  # noqa: E402

SCHEMA_PATH = ROOT / "layer3_blueprint_gate" / "blueprint_schema.json"
VAULTS = {
    "video_editing": ROOT / "layer2_veteran_vaults" / "video_editing_pro.json",
    "blender_3d": ROOT / "layer2_veteran_vaults" / "blender_3d_game.json",
    "viral_script": ROOT / "layer2_veteran_vaults" / "viral_script_pro.json",
}
OPEN_STAGES = {"approved", "in_review", "redo", "passed", "released"}


# ------------------------------------------------------------------- shared state

def state_path() -> Path:
    """The state file shared by the MCP server, the hooks and the wrapper.

    Claude Code tells all three which project they belong to, so it gets one file per project. The other apps don't, and a
    hook and a server that disagree would leave the lock shut for good. They share one file unless STUDIO_PROJECT is set.
    """
    folder = Path(os.environ.get("STUDIO_STATE_DIR") or Path.home() / ".anti-slop-studio")
    other_app = any(os.environ.get(v) for v in ("CURSOR_PROJECT_DIR", "CURSOR_VERSION", "DEVIN_PROJECT_DIR"))
    project = os.environ.get("STUDIO_PROJECT") or ("" if other_app else os.environ.get("CLAUDE_PROJECT_DIR")) or "default"
    name = re.sub(r"[^A-Za-z0-9]+", "-", Path(project).name).strip("-") or "project"
    return folder / f"{name}-{hashlib.sha256(project.encode()).hexdigest()[:8]}.json"


def load_state() -> dict:
    try:
        state = json.loads(state_path().read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}  # no readable state means no approved blueprint, so everything stays locked


def save_state(state: dict) -> None:
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    temp.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, path)


def is_off(state: dict | None = None) -> bool:
    return os.environ.get("STUDIO_OFF") == "1" or bool((load_state() if state is None else state).get("off"))


def load_vault(topic: str) -> dict:
    return json.loads(VAULTS[topic].read_text(encoding="utf-8"))


# ----------------------------------------------------------------- blueprint gate

def review_blueprint(blueprint: dict, job: dict) -> list[str]:
    """Return every reason the blueprint can't be approved. An empty list opens the lock."""
    from jsonschema import Draft202012Validator

    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    gate = schema["x-gate"]
    errors = sorted(Draft202012Validator(schema).iter_errors(blueprint), key=lambda e: [str(p) for p in e.path])
    if errors:
        return [f"{'.'.join(map(str, e.path)) or 'blueprint'}: {e.message[:220]}" for e in errors[:15]]

    problems = []
    missing = set(job["topics"]) - set(blueprint["topics"])
    if missing:
        problems.append(f"topics must include {', '.join(sorted(missing))}.")

    sub = blueprint["subtext"]
    if SequenceMatcher(None, sub["literal_ask"].lower(), sub["real_ask"].lower()).ratio() > 0.8:
        problems.append("subtext.real_ask repeats literal_ask. Say what they want to happen underneath the request.")
    problems += check_reading(sub["channels"], job.get("media"))

    rules = {t: {r["id"] for r in load_vault(t)["rules"]} for t in blueprint["topics"]}
    known = set().union(*rules.values())
    cited: set[str] = set()
    whys: dict[str, int] = {}
    total = blueprint["specs"].get("total_seconds")
    for i, move in enumerate(blueprint["moves"]):
        name = f"moves.{i}"
        unknown = set(move["rule_refs"]) - known
        if unknown:
            problems.append(f"{name}.rule_refs: {', '.join(sorted(unknown))} is not a rule in the loaded rulebooks. Cite rules, not ban-list items.")
        cited |= set(move["rule_refs"])
        why = move["why"].lower().strip()
        filler = next((p for p in gate["empty_reasons"] if p in why), None)
        if filler:
            problems.append(f"{name}.why says \"{filler}\". That fits any move. Say what this one does here.")
        if SequenceMatcher(None, why, move["how"].lower()).ratio() > gate["why_how_overlap_max"]:
            problems.append(f"{name}: why and how say the same thing. The why is the reason, the how is the method.")
        if why in whys:
            problems.append(f"{name}.why is copied from moves.{whys[why]}. Each move needs its own reason.")
        whys.setdefault(why, i)
        if total and move["at_seconds"] > total:
            problems.append(f"{name}.at_seconds is after the end of the piece ({total}s).")
    for topic, ids in rules.items():
        if len(cited & ids) < gate["min_rules_cited_per_topic"]:
            problems.append(f"Use at least {gate['min_rules_cited_per_topic']} different {topic} rules across the moves (found {len(cited & ids)}).")

    if "viral_script" in blueprint["topics"]:
        hook = blueprint["attention"]["hook"].lower()
        for item in load_vault("viral_script")["banned_phrases"]:
            if item.get("severity") != "warn" and item["phrase"] in hook:
                problems.append(f"attention.hook uses \"{item['phrase']}\". Instead: {item['instead']}.")
    for i, hold in enumerate(blueprint["specs"].get("intentional_holds", [])):
        if hold["end"] <= hold["start"]:
            problems.append(f"specs.intentional_holds.{i}: end must be after start.")
        elif total and hold["end"] - hold["start"] > total / 2:
            problems.append(f"specs.intentional_holds.{i} covers more than half the piece. Holds are exceptions.")
    return problems


# -------------------------------------------------------------- which tool is this?

READ_ONLY = re.compile(r"^(?:get|list|search|look|find|inspect|read|describe|status|check|estimate|show|explore|quote|balance|jump)(?:_|-|$)", re.I)
TOOL_TOPICS = {
    "blender_3d": re.compile(r"blender|bpy|(?:^|_)3d(?:_|$)|rig_model|(?:^|_)mesh", re.I),
    "video_editing": re.compile(r"video|animation|motion_control|remotion|timeline|editing_room|capcut|premiere|davinci|reframe", re.I),
    "viral_script": re.compile(r"voice_?over|teleprompter|screenplay|(?:video|project|ugc|ad)_script", re.I),
}
SHELL_TOOLS = {"bash", "shell", "powershell", "terminal", "exec", "run_command", "run_terminal_cmd", "run_in_terminal", "device_bash"}
FILE_TOOLS = {"write", "edit", "multiedit", "create", "apply_patch", "write_code", "create_file"}


def _command_topic(command: str) -> str | None:
    """Look at each program a shell line starts, not at every word in it."""
    for part in re.split(r"&&|\|\||[;|\n&]|\$\(|`", command):
        part = re.sub(r"^\s*(?:(?:sudo|nohup|time|env|exec|do|then|else|xvfb-run(?: -a)?|xargs(?: -\S+)*)\s+|\w+=\S*\s+)*", "", part).strip()
        if "layer4_sandboxes" in part or re.search(r"(?:^|\s)--?(?:version|help)\b", part):
            continue
        program = re.match(r"\"([^\"]+)\"|'([^']+)'|(\S+)", part)
        if not program:
            continue
        name = re.split(r"[\\/]", next(g for g in program.groups() if g))[-1].lower().removesuffix(".exe")
        if name == "blender" or "import bpy" in part:
            return "blender_3d"
        if name == "ffmpeg" and not re.search(r"-f\s+null", part):
            return "video_editing"
        if name in {"manim", "remotion", "melt", "auto-editor"} or re.match(r"npx\s+(?:\S+\s+)?remotion\s+render", part):
            return "video_editing"
    return None


def tool_topic(tool: str, args: dict, job: dict | None) -> str | None:
    """Return the topic a tool call produces work for, or None when it isn't ours to lock."""
    parts = tool.split("__")
    server, short = ("__".join(parts[1:-1]), parts[-1]) if tool.startswith("mcp__") and len(parts) > 2 else ("", tool)
    if short.startswith("studio_") or short == "start_studio_pipeline":
        return None
    if short.lower() in SHELL_TOOLS:
        return _command_topic(str(args.get("command", "")))
    if short.lower() in FILE_TOOLS and not server:
        path = Path(str(args.get("file_path") or args.get("path") or args.get("filePath") or ""))
        if path.is_absolute() and ROOT in path.parents:
            return None  # editing the studio itself
        body = json.dumps(args)
        if path.suffix == ".py" and "import bpy" in body:
            return "blender_3d"
        if job and "viral_script" in job["topics"] and path.suffix.lower() in {".txt", ".md", ".fountain", ".srt", ".vtt", ".docx"}:
            return "viral_script"
        return None
    if READ_ONLY.match(short):
        return None
    for topic, pattern in TOOL_TOPICS.items():
        if pattern.search(short):
            return topic
    if server and TOOL_TOPICS["blender_3d"].search(server):
        return "blender_3d"
    return None


def check(tool: str, args: dict | None = None, topic: str | None = None) -> tuple[bool, str]:
    """The lock. Returns (allowed, reason)."""
    state = load_state()
    if is_off(state):
        return True, "studio is off"
    job = state.get("job")
    if topic:  # wrapped servers: everything that isn't read-only is locked
        topic = None if READ_ONLY.match(tool) else topic
    else:
        topic = tool_topic(tool, args or {}, job)
    if topic is None:
        return True, "not a locked tool"
    if not job:
        return False, (f"LOCKED: {tool} makes {topic} work and no job is open. Call start_studio_pipeline with the user's exact message, "
                       "then studio_submit_blueprint.")
    if topic not in job["topics"]:
        return False, (f"LOCKED: the open job covers {', '.join(job['topics'])}, not {topic}. Submit a new blueprint with {topic} "
                       "added to topics.")
    if job["stage"] not in OPEN_STAGES:
        return False, (f"LOCKED: job {job['id']} has no approved blueprint. Fill in the form from start_studio_pipeline and call "
                       "studio_submit_blueprint. Do not look for another way to make this.")
    return True, "blueprint approved"


# ------------------------------------------------------------------- enforcement

def read_call(event: dict) -> tuple[str, dict]:
    """Turn any app's hook event into (tool name, arguments). Tool names become mcp__server__tool, as in Claude Code."""
    info = event.get("tool_info")
    if isinstance(info, dict):  # Windsurf Cascade
        if "mcp_tool_name" in info:
            return f"mcp__{info.get('mcp_server_name', '')}__{info['mcp_tool_name']}", info.get("mcp_tool_arguments") or {}
        if "command_line" in info:
            return "run_command", {"command": info["command_line"]}
        return "write_code", info
    if event.get("hook_event_name") == "beforeShellExecution":  # Cursor
        return "Shell", {"command": event.get("command", "")}

    name = str(event.get("tool_name") or event.get("toolName") or "")
    args = event.get("tool_input", event.get("toolArgs")) or {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {"command": args}
    if not isinstance(args, dict):
        args = {"value": args}
    if event.get("mcp_server_name") and "__" not in name:  # Cursor beforeMCPExecution
        name = f"mcp__{event['mcp_server_name']}__{name}"
    elif name.startswith("MCP:"):  # Cursor preToolUse
        name = "mcp____" + name[4:].strip()
    elif name == "mcp_call_tool":  # Devin
        server = next((str(v) for k, v in args.items() if "server" in k), "")
        tool = next((str(v) for k, v in args.items() if "tool" in k and isinstance(v, str)), str(args.get("name", "")))
        name = f"mcp__{server}__{tool}"
    return name, args


def pre_tool_use_hook() -> int:
    """The app sends the tool call on stdin. Exit code 2 blocks it, and the AI reads the reason."""
    try:
        event = json.load(sys.stdin)
        name, args = read_call(event)
        if not name:
            raise ValueError("the app did not say which tool is being called")
        allowed, reason = check(name, args)
    except Exception as err:  # a broken lock must stay shut
        print(f"Studio lock error: {err}. Run 'python {Path(__file__)} --off' to switch the studio off.", file=sys.stderr)
        return 2
    if not allowed:
        # Each app reads its own fields. Exit code 2 with the reason on stderr is the part they all share.
        print(json.dumps({"permission": "deny", "agent_message": reason, "user_message": "Anti-Slop Studio: a blueprint is needed first.",
                          "permissionDecision": "deny", "permissionDecisionReason": reason, "decision": "block", "reason": reason,
                          "hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}))
        print(reason, file=sys.stderr)
        return 2
    return 0


def wrap(topic: str, command: list[str]) -> int:
    """Pass MCP messages through to another server and answer locked tool calls ourselves."""
    program = shutil.which(command[0]) or command[0]
    child = subprocess.Popen([program, *command[1:]], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    writing = threading.Lock()

    def send(line: bytes) -> None:
        with writing:
            sys.stdout.buffer.write(line)
            sys.stdout.buffer.flush()

    def pump() -> None:
        for line in child.stdout:
            send(line)

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    threading.Thread(target=lambda: (child.wait(), reader.join(2), os._exit(child.returncode or 0)), daemon=True).start()

    for line in sys.stdin.buffer:
        try:
            message = json.loads(line)
        except ValueError:
            message = None
        if isinstance(message, list):
            # Old batch format. Refuse it, so a locked call can't hide inside one.
            send(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Batches are not supported."}}).encode() + b"\n")
            continue
        if isinstance(message, dict) and message.get("method") == "tools/call":
            params = message.get("params") or {}
            allowed, reason = check(str(params.get("name", "")), params.get("arguments") or {}, topic)
            if not allowed:
                if "id" in message:
                    send(json.dumps({"jsonrpc": "2.0", "id": message["id"],
                                     "result": {"resultType": "complete", "content": [{"type": "text", "text": reason}], "isError": True}}).encode() + b"\n")
                continue
        try:
            child.stdin.write(line)
            child.stdin.flush()
        except (BrokenPipeError, OSError):
            break
    try:
        child.stdin.close()
        return child.wait(timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        child.kill()
        return 1


def main(argv: list[str]) -> int:
    if argv[:1] == ["--hook"]:
        return pre_tool_use_hook()
    if argv[:1] == ["--wrap"] and len(argv) > 3 and argv[1] in VAULTS and argv[2] == "--":
        return wrap(argv[1], argv[3:])
    if argv in (["--on"], ["--off"], ["--reset"]):
        state = load_state()
        if argv == ["--reset"]:
            state.pop("job", None)
        else:
            state["off"] = argv == ["--off"]
        save_state(state)
        print(f"Done. Studio is {'off' if state.get('off') else 'on'}. ({state_path()})")
        return 0
    if argv == ["--status"]:
        state = load_state()
        job = state.get("job")
        print(f"Studio: {'off' if is_off(state) else 'on'}\nState file: {state_path()}")
        if job:
            age = (time.time() - job["created"]) / 60
            print(f"Job {job['id']} ({age:.0f} min old): {job['stage']}, topics {', '.join(job['topics'])}\nRequest: {job['message'][:200]}")
        else:
            print("No open job. Blender and video tools are locked.")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
