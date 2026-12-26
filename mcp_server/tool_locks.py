#!/usr/bin/env python3
"""Keeps Blender, video and script tools locked until a blueprint is approved.

It can block in two places:

    --hook                   Hook that runs before each tool call. Blocks any matching tool in the session.
                             Understands Claude Code, Cursor, VS Code (Copilot) and Devin Desktop (Windsurf).
    --wrap TOPIC -- COMMAND  Sits in front of another MCP server (for example mcp-for-blender) in any
                             MCP app. Locked calls never reach that server. With blender_3d it also takes a
                             viewport picture after every change and sends it back to the AI.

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
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from layer3_blueprint_gate.why_gate import VAULTS  # noqa: E402

OPEN_STAGES = {"approved", "tested", "in_review", "redo", "passed", "released"}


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


# -------------------------------------------------------------- which tool is this?

READ_ONLY = re.compile(r"^(?:get|list|search|look|find|inspect|read|describe|status|check|estimate|show|explore|quote|balance|jump)(?:_|-|$)", re.I)
TOOL_TOPICS = {
    "blender_3d": re.compile(r"blender|bpy|(?:^|_)3d(?:_|$)|rig_model|(?:^|_)mesh", re.I),
    "video_editing": re.compile(r"video|animation|motion_control|remotion|timeline|editing_room|capcut|premiere|davinci|reframe", re.I),
    "viral_script": re.compile(r"voice_?over|teleprompter|screenplay|(?:video|project|ugc|ad)_script", re.I),
}
# Sending mail and publishing sites are everyday jobs, so these are locked only while a job about them is open.
JOB_TOOL_TOPICS = {
    "marketing_persuasion": re.compile(r"send_(?:e?mail|message|campaign|newsletter)|(?:create|schedule|publish)_(?:e?mail|draft|ad|ads|campaign|post)|^ads?_|_ads?_(?:write|create|generate)", re.I),
    "full_stack_product": re.compile(r"(?:create|generate|deploy|publish)_(?:\w+_)?(?:web_?site|site|web_?page|page|app)\b|^deploy", re.I),
    "motion_graphics": re.compile(r"motion|lottie|after_?effects|animation|video|remotion|timeline", re.I),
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


OWN_TOOLS = {"start_studio_pipeline", "start_new_studio_session", "check_tool_unlock_status", "get_review_result", "gate_1_human_psychology",
             "log_post_publish_feedback", "save_creator_brand", "choose_direction", "look_up_experience", "test_opening_lines", "record_taste", "retention_doctor", "prepare_new_shots", "put_new_shots_in", "gate_2_load_veteran_vault", "gate_3_lock_blueprint", "gate_4_sensory_sandbox", "gate_5_ruthless_critic"}


def tool_topic(tool: str, args: dict, job: dict | None) -> str | None:
    """Return the topic a tool call produces work for, or None when it isn't ours to lock."""
    parts = tool.split("__")
    server, short = ("__".join(parts[1:-1]), parts[-1]) if tool.startswith("mcp__") and len(parts) > 2 else ("", tool)
    if short in OWN_TOOLS:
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
        kind = path.suffix.lower()
        if job and kind in {".txt", ".md", ".fountain", ".srt", ".vtt", ".docx"}:
            return next((t for t in ("viral_script", "marketing_persuasion") if t in job["topics"]), None)
        if job and kind in {".html", ".css", ".scss", ".jsx", ".tsx", ".vue", ".svelte", ".astro"} and "full_stack_product" in job["topics"]:
            return "full_stack_product"
        return None
    if READ_ONLY.match(short):
        return None
    for topic, pattern in JOB_TOOL_TOPICS.items():
        if job and topic in job["topics"] and pattern.search(short):
            return topic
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
                       "then go through gates 1, 2 and 3.")
    if topic == "video_editing" and topic not in job["topics"] and "motion_graphics" in job["topics"]:
        topic = "motion_graphics"  # the same tools make both
    if topic not in job["topics"]:
        return False, (f"LOCKED: the open job covers {', '.join(job['topics'])}, not {topic}. Load its vault with gate_2_load_veteran_vault, then "
                       f"lock a new blueprint that includes {topic}.")
    if job["stage"] not in OPEN_STAGES:
        return False, (f"LOCKED at gate {job.get('gate', 0)} of 5: job {job['id']} has no approved blueprint. Finish gates 1, 2 and 3. "
                       "Do not look for another way to make this.")
    if job.get("relock"):
        return False, ("LOCKED: real viewers left during this version, so its plan has to change first. Change the flagged steps and lock the "
                       "blueprint again with gate_3_lock_blueprint.")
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


class Eyes:
    """LAW 2, live. After each making call that worked, ask the same server for a viewport picture and attach it to the answer.

    It sits between the two pipes: answers to making calls are held back until the picture arrives, or for WAIT seconds at most.
    """
    WAIT = 25
    # The screenshot tools of the known Blender servers, best first.
    TOOLS = (("look", {"mode": "viewport", "shading": "material"}), ("get_viewport_screenshot", {"max_size": 768}),
             ("get_screenshot_of_area_as_image", {"area_ui_type": "VIEW_3D"}), ("get_screenshot_of_window_as_image", {}))

    def __init__(self, to_child, to_client):
        self.to_child, self.to_client = to_child, to_client
        self.guard = threading.RLock()
        self.calls: dict[str, dict | None] = {}     # making calls on their way: id -> _meta
        self.waiting: dict[str, dict] = {}          # our own requests: id -> the held answer
        self.tools: set[str] | None = None
        self.count = 0

    def watch(self, message: dict) -> None:
        with self.guard:
            self.calls[json.dumps(message["id"])] = (message.get("params") or {}).get("_meta")

    def answer(self, message: dict) -> bool:
        """Handle a message from the server. Returns True if it was taken and must not be forwarded."""
        result = message.get("result")
        key = json.dumps(message.get("id"))
        with self.guard:
            if isinstance(result, dict) and isinstance(result.get("tools"), list):
                self.tools = {str(t.get("name")) for t in result["tools"] if isinstance(t, dict)} | (self.tools or set())
            held = self.waiting.pop(key, None)
            if held is not None:
                if held["stage"] == "list":
                    self.look(held["message"], held["meta"])
                else:
                    self.release(held["message"], result if isinstance(result, dict) else {})
                return True
            if str(message.get("id", "")).startswith("studio-eyes-") and "method" not in message:
                return True  # a picture that came too late
            if "method" in message or key not in self.calls:
                return False
            meta = self.calls.pop(key)
            if not isinstance(result, dict) or result.get("isError") or not isinstance(result.get("content"), list):
                return False
            if self.tools is None:
                self.request("list", "tools/list", {}, message, meta)
            else:
                self.look(message, meta)
            return True

    def look(self, message: dict, meta: dict | None) -> None:
        for name, arguments in self.TOOLS:
            if name in (self.tools or ()):
                return self.request("picture", "tools/call", {"name": name, "arguments": arguments}, message, meta)
        self.release(message, {})

    def request(self, stage: str, method: str, params: dict, message: dict, meta: dict | None) -> None:
        self.count += 1
        key = f"studio-eyes-{self.count}"
        if meta:  # newer MCP versions carry the session details here
            params = {**params, "_meta": {k: v for k, v in meta.items() if k != "progressToken"}}
        self.waiting[json.dumps(key)] = {"stage": stage, "message": message, "meta": meta}
        timer = threading.Timer(self.WAIT, self.give_up, [json.dumps(key)])
        timer.daemon = True
        timer.start()
        self.to_child(json.dumps({"jsonrpc": "2.0", "id": key, "method": method, "params": params}).encode() + b"\n")

    def give_up(self, key: str) -> None:
        with self.guard:
            held = self.waiting.pop(key, None)
            if held:
                self.release(held["message"], {})

    def release(self, message: dict, picture: dict) -> None:
        from layer4_sandboxes import loopback
        images = [] if picture.get("isError") else [c for c in picture.get("content") or [] if isinstance(c, dict) and c.get("type") == "image"]
        note = loopback.questions_text("blender") + "\nFix what you find before you go on."
        if not images:
            note = "The studio could not take a picture this time. Take a screenshot of the 3D viewport yourself. " + note
        message["result"]["content"] = [*message["result"]["content"], {"type": "text", "text": note}, *images]
        self.to_client(json.dumps(message, ensure_ascii=False).encode() + b"\n")


def wrap(topic: str, command: list[str]) -> int:
    """Pass MCP messages through to another server, answer locked tool calls ourselves, and send pictures back after each change."""
    program = shutil.which(command[0]) or command[0]
    child = subprocess.Popen([program, *command[1:]], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    to_client, to_server = threading.Lock(), threading.Lock()

    def send(line: bytes) -> None:
        with to_client:
            sys.stdout.buffer.write(line)
            sys.stdout.buffer.flush()

    def forward(line: bytes) -> None:
        with to_server:
            try:
                child.stdin.write(line)
                child.stdin.flush()
            except (OSError, ValueError):
                pass  # the server is gone, and the watcher below ends this process

    eyes = Eyes(forward, send) if topic == "blender_3d" else None

    def pump() -> None:
        for line in child.stdout:
            if eyes:
                try:
                    message = json.loads(line)
                    if isinstance(message, dict) and eyes.answer(message):
                        continue
                except ValueError:
                    pass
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
            name = str(params.get("name", ""))
            allowed, reason = check(name, params.get("arguments") or {}, topic)
            if not allowed:
                if "id" in message:
                    send(json.dumps({"jsonrpc": "2.0", "id": message["id"],
                                     "result": {"resultType": "complete", "content": [{"type": "text", "text": reason}], "isError": True}}).encode() + b"\n")
                continue
            if eyes and "id" in message and not READ_ONLY.match(name) and not is_off():
                eyes.watch(message)
        forward(line)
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
