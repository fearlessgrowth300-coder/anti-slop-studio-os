#!/usr/bin/env python3
"""Anti-Slop Studio OS: the front door.

Run with no arguments, this is an MCP server (stdio). With --hook it sees every
user message before the AI does, in apps that have hooks (Claude Code, Cursor,
Devin Desktop, VS Code). Both share one job:

    1 subtext  ->  2 rulebooks  ->  3 blueprint  ->  4 sandbox  ->  5 critic

    python mcp-server/interceptor.py                          start the MCP server
    python mcp-server/interceptor.py --hook                   message hook (reads stdin)
    python mcp-server/interceptor.py --print-config claude-code
                                                              ready-to-paste setup, also for
                                                              claude-desktop, cursor, openai-agents
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for folder in (HERE, ROOT):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tool_locks as locks  # noqa: E402
from layer1_psychology.subtext_scanner import media_kind, scan  # noqa: E402
from layer3_blueprint_gate import why_gate  # noqa: E402
from layer4_sandboxes import loopback  # noqa: E402
from layer5_ruthless_critic import rejection_loop as loop  # noqa: E402

# ----------------------------------------------------------- reading the message

MAKING = re.compile(r"\b(?:make|create|build|write|edit|cut|generate|render|design|animate|model|sculpt|rig|produce|film|shoot|draft|"
                    r"script|fix|improve|redo|finish|need|want|give me|turn .{1,60} into|help)\b", re.I)
NEW_PIECE = re.compile(r"\b(?:make|create|build|write|edit|generate|render|design|animate|model|produce|draft|need|want|give)\b"
                       r"(?:\s+\w+){0,3}?\s+(?:a|an|another|new|\d+)\b", re.I)
CODE_SCRIPT = re.compile(r"\b(?:python|bash|shell|node|javascript|typescript|sql|powershell|npm|cron|deploy\w*|automation|backend|migration)\b"
                         r"|\.(?:py|sh|js|ts|sql)\b", re.I)
TOPICS = {
    "blender_3d": re.compile(r"\b(?:3-?d|blender|bpy|low-?poly|retopo\w*|rigging|hit-?stop|game[- ](?:asset|animation|character|prop|environment|cinematic)s?)\b", re.I),
    "video_editing": re.compile(r"\b(?:videos?|reels?|tik ?toks?|youtube shorts?|montage|b-?roll|footage|trailers?|vlogs?|capcut|premiere pro|davinci|after effects|jump ?cuts?)\b", re.I),
    "viral_script": re.compile(r"\b(?:voice-?overs?|ugc|talking[- ]head|screenplay|monologue|storytime|teleprompter|vsl|(?:viral|video|opening|scroll[- ]stopping) hooks?)\b", re.I),
}
REVISION = re.compile(r"\b(?:it|this|that|the (?:hook|opening|ending|intro|scene|shot|music|sound|camera|light\w*|pacing|cuts?|script|video|pose|hit))\b", re.I)
EDITING = re.compile(r"\b(?:edit|cut|render|animate|export|film|shoot|assemble|footage|montage|b-?roll|clips?)\b", re.I)


def find_topics(message: str) -> list[str]:
    """Which rulebooks does this message need? Empty when nothing is being made."""
    if not MAKING.search(message):
        return []
    topics = [t for t, pattern in TOPICS.items() if pattern.search(message)]
    if re.search(r"\bscripts?\b", message, re.I) and not CODE_SCRIPT.search(message):
        topics.append("viral_script")
    # "Write a script for a TikTok video" asks for words. The video rulebook waits until there's an edit.
    if "viral_script" in topics and "video_editing" in topics and not EDITING.search(message):
        topics.remove("video_editing")
    return sorted(set(topics))


def new_job(message: str, media: list[str], topics: list[str]) -> dict:
    return {"id": uuid.uuid4().hex[:8], "created": time.time(), "message": message, "notes": [], "media": media, "topics": sorted(topics),
            "stage": "locked", "blueprint": None, "attempts": {}, "done_topics": [], "review": None, "stop_blocks": 0}


def intercept(message: str, media: list[str] | None = None, force_topics: list[str] | None = None) -> tuple[dict | None, bool]:
    """Open or continue a job for this message. Returns (job, is_new)."""
    state = locks.load_state()
    job = state.get("job")
    media = [m for m in media or [] if media_kind(m)]
    if job and job["message"].strip() == message.strip() and job["stage"] != "passed":
        new_media = [m for m in media if m not in job["media"]]
        if new_media:
            job["media"] += new_media
            locks.save_state(state)
        return job, False

    topics = sorted(set(force_topics or find_topics(message)))
    finished = not job or job["stage"] in {"passed", "released"}
    if not topics:
        if job and not finished:
            job["notes"].append(message[:2000])
            locks.save_state(state)
            return job, False
        if job and time.time() - job["created"] < 86400 and MAKING.search(message) and REVISION.search(message) and not CODE_SCRIPT.search(message):
            # "Make the ending slower" after delivery: same plan, but the new version is reviewed again.
            job.update(stage="approved", done_topics=[], attempts={}, had_release=False)
            job["notes"].append(message[:2000])
            locks.save_state(state)
            return job, False
        return None, False
    if not finished and set(topics) <= set(job["topics"]) and not NEW_PIECE.search(message):
        job["notes"].append(message[:2000])
        job["media"] += [m for m in media if m not in job["media"]]
        locks.save_state(state)
        return job, False

    job = new_job(message, media, topics)
    state["job"] = job
    locks.save_state(state)
    return job, True


# ------------------------------------------------------------ what the AI is told

MCP_NEXT = ("After approval, make the draft and call studio_submit_draft. Don't show the user a draft that hasn't come back as PASSED or "
            "RELEASED. If the request can't be planned without an answer from the user, ask them one question first.")


def full_brief(job: dict, submit: str = "call studio_submit_blueprint", then: str = MCP_NEXT) -> str:
    """The complete brief: subtext, rulebooks and blueprint form. The SDK reuses it with its own next step."""
    reading = scan(job["message"], job["media"])
    parts = [
        f"JOB {job['id']} | stage: {job['stage']} | topics: {', '.join(job['topics'])}",
        "Making is locked. Work through these layers in order.",
        "## LAYER 1: SUBTEXT\n" + json.dumps(reading, indent=1, ensure_ascii=False),
        (ROOT / "layer1_psychology" / "attention_model.md").read_text(encoding="utf-8"),
    ]
    for topic in job["topics"]:
        vault = {k: v for k, v in locks.load_vault(topic).items() if k != "banned_patterns"}
        parts.append(f"## LAYER 2: RULEBOOK {topic}\n" + json.dumps(vault, indent=None, ensure_ascii=False))
    parts.append(f"## LAYER 3: BLUEPRINT FORM\nFill this in and {submit}. Every cut, object and paragraph needs its own human_reason. A vague one is refused.\n"
                 + locks.SCHEMA_PATH.read_text(encoding="utf-8"))
    parts.append("## THEN\n" + then)
    return "\n\n".join(parts)


def short_brief(job: dict, is_new: bool) -> str:
    """The note added to a user message by the hook. Kept short because it is sent every time."""
    if not is_new:
        return (f"[Anti-Slop Studio] Job {job['id']} is open. Stage: {job['stage']}. Topics: {', '.join(job['topics'])}. "
                "Treat this message as part of that job. If the change breaks the approved plan, submit an updated blueprint first.")
    signals = scan(job["message"], job["media"])["signals"]
    heard = "; ".join(f"{s['signal']} ({', '.join(s['evidence'])})" for s in signals) or "none found in the text"
    return (
        f"[Anti-Slop Studio] New job {job['id']}. Topics: {', '.join(job['topics'])}. Tools that make this kind of work are locked.\n"
        f"Tone signals: {heard}.\n"
        "Before making anything: call start_studio_pipeline with the user's exact message to get the rulebooks and the blueprint form, then "
        "studio_submit_blueprint. After approval make the draft and call studio_submit_draft. Show the user only a draft that comes back "
        "PASSED or RELEASED.\n"
        "If the user is only asking a question and nothing needs to be made, call studio_dismiss and answer normally."
    )


# ------------------------------------------------------------------ message hook

STANDING_ORDER = (
    "[Anti-Slop Studio] This session is supervised. At the start of every user message, call start_studio_pipeline with their exact words "
    "before you do anything else. If it says no studio work is needed, answer normally. Tools that make video, 3D or script work stay "
    "locked until a blueprint is approved."
)
ALIASES = {"beforeSubmitPrompt": "UserPromptSubmit", "userPromptSubmitted": "UserPromptSubmit", "pre_user_prompt": "UserPromptSubmit",
           "sessionStart": "SessionStart", "postToolUse": "PostToolUse", "stop": "Stop", "agentStop": "Stop"}


def hook() -> int:
    """Answer a hook event from any supported app. This hook adds information and never blocks a user's message."""
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    state = locks.load_state()
    if locks.is_off(state):
        return 0
    raw = event.get("hook_event_name") or event.get("agent_action_name") or ""
    name = ALIASES.get(raw, raw)

    def say(text: str) -> None:
        # additional_context is Cursor's name for it, additionalContext everybody else's.
        print(json.dumps({"additional_context": text, "additionalContext": text,
                          "hookSpecificOutput": {"hookEventName": name, "additionalContext": text}}))

    if name == "SessionStart":
        say(STANDING_ORDER)
    elif name == "PostToolUse":
        # A Blender server behind the lock already sends its own picture back. This covers one that isn't.
        tool, args = locks.read_call(event)
        if tool.startswith("mcp__") and locks.tool_topic(tool, args, None) == "blender_3d" and loopback.OPENING not in json.dumps(event.get("tool_response", "")):
            say(f"[Anti-Slop Studio] Take a screenshot of the 3D viewport now. {loopback.questions_text('blender')}\nFix what you find before you go on.")
    elif name == "UserPromptSubmit":
        prompt = event.get("prompt") or (event.get("tool_info") or {}).get("user_prompt") or ""
        files = [a.get("file_path") for a in event.get("attachments") or [] if isinstance(a, dict) and a.get("file_path")]
        job, is_new = intercept(prompt, files)
        if raw == "beforeSubmitPrompt":
            print(json.dumps({"continue": True}))  # Cursor can't take extra text here. The job is open, so the lock is on.
        elif job and job["stage"] not in {"passed", "released"}:
            say(short_brief(job, is_new))
    elif name == "Stop":
        # Only a rejected or unreviewed draft keeps the AI working, and never more than three times in a row.
        job = state.get("job")
        if event.get("status") in {"aborted", "error"}:
            return 0
        if job and job["stage"] in {"redo", "in_review"} and job["stop_blocks"] < 3:
            job["stop_blocks"] += 1
            locks.save_state(state)
            todo = ("Your draft was rejected. Fix the listed failures and call studio_submit_draft again." if job["stage"] == "redo"
                    else "Your draft is waiting for a self-review. Do it and call studio_submit_critique.")
            reason = f"[Anti-Slop Studio] {todo} If you need something from the user, ask them and stop."
            print(json.dumps({"followup_message": reason} if raw == "stop" else {"decision": "block", "reason": reason}))
    return 0


# -------------------------------------------------------------- draft and critique

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}
TEXT_EXT = {".txt", ".md", ".fountain"}
COVERS = {"video": {"video_editing", "blender_3d"}, "blender": {"blender_3d"}, "script": {"viral_script"}}


def run_sandbox(job: dict, path: Path | None, text: str | None, subject: str | None, frames: list[int] | None) -> tuple[dict, str | None]:
    """Measure a draft, then hold it against the plan. Used by the MCP server and by the SDK."""
    blueprint = job["blueprint"]
    specs = blueprint["specs"]
    holds, seconds = specs.get("intentional_holds", []), specs.get("total_seconds")
    draft = None
    if text is not None or path.suffix.lower() in TEXT_EXT:
        from layer4_sandboxes import script_read_aloud
        draft = text if text is not None else path.read_text(encoding="utf-8")
        report = script_read_aloud.analyse(draft, seconds, holds)
    elif path.suffix.lower() in VIDEO_EXT:
        from layer4_sandboxes import video_playback_sim
        report = video_playback_sim.analyse(path, seconds, holds, bool(specs.get("silent")), specs.get("aspect_ratio"))
    elif path.suffix.lower() == ".blend":
        from layer4_sandboxes import blender_render_check
        report = blender_render_check.analyse(path, frames, subject)
        planned = [c["object_name"] for c in specs.get("intentional_clipping", [])]
        for sunk in (report.get("floor") or {}).get("sunk", []):
            if not any(why_gate.fnmatchcase(sunk["object"], name) for name in planned):
                report["hard_fails"].append(f"{sunk['object']} goes {sunk['depth_m']} m through the floor at frame {sunk['frame']}. Lift it, or list it in "
                                            "specs.intentional_clipping with a reason.")
    else:
        raise ValueError(f"The sandbox can't open {path.suffix or 'this file'}. Submit a .blend, a video, or a .txt/.md script.")
    report["hard_fails"] += why_gate.unexplained(report, blueprint)
    return report, draft


def settle(state: dict, verdict: dict) -> str:
    """Apply a verdict to the job and say what happens next."""
    job = state["job"]
    review = job["review"]
    result = loop.decide(job["attempts"].setdefault(review["kind"], []), verdict)
    job["review"], job["stop_blocks"] = None, 0
    problems = "\n".join(f"{i}. [{f.get('severity', 'major')}] {f.get('where', '')}: {f['problem']}"
                         + (f"\n   Evidence: {f['evidence']}" if f.get("evidence") else "") + (f"\n   Fix: {f['fix']}" if f.get("fix") else "")
                         for i, f in enumerate(verdict["failures"], 1))
    keep = f"\nProtect this: {verdict['strongest_moment']}" if verdict["strongest_moment"] else ""
    if result["action"] == "redo":
        job["stage"] = "redo"
        out = (f"REJECTED. Re-do {result['redo']} of {loop.MAX_REDOS}. Don't show this draft to the user.\n{problems}{keep}\n"
               "Fix the cause, not only the symptom, then call studio_submit_draft again.")
    else:
        job["done_topics"] = sorted(set(job["done_topics"]) | COVERS[review["kind"]] & set(job["topics"]))
        left = sorted(set(job["topics"]) - set(job["done_topics"]))
        released = result["action"] == "release" or job.get("had_release", False)
        job["had_release"] = released
        job["stage"] = "approved" if left else ("released" if released else "passed")
        if result["action"] == "pass":
            out = f"PASSED after {result['redo']} re-do{'' if result['redo'] == 1 else 's'}."
            if verdict["scores"]:
                out += " Scores: " + ", ".join(f"{k} {v}" for k, v in verdict["scores"].items()) + "."
            if problems:
                out += f"\nMinor notes:\n{problems}"
        else:
            out = (f"RELEASED WITH PROBLEMS. It still failed after {loop.MAX_REDOS} re-dos. Attempt {result['best_attempt']} was the strongest. "
                   f"Show the user the work and tell them plainly that these problems remain:\n{problems}")
        receipt = verdict.get("receipt")
        if receipt:
            out += f"\nJudged cold by a separate critic: {receipt['by']}, model {receipt['model']}, call {receipt['call']}."
        elif review["reviewer"] == "host":
            out += "\nTell the user this was a self-review, because STUDIO_CRITIC is set to host. No separate critic saw the work."
        if verdict["cannot_judge"]:
            out += "\nThe critic could not judge: " + "; ".join(map(str, verdict["cannot_judge"]))
        assumed = job["blueprint"]["subtext"].get("assumptions")
        if assumed and not left:
            out += "\nTell the user what you assumed: " + "; ".join(assumed)
        if left:
            out += f"\nStill to submit for this job: {', '.join(left)}."
    locks.save_state(state)
    return out


# -------------------------------------------------------------------- MCP server

INSTRUCTIONS = """This server controls how creative work is made. It covers video edits, Blender and 3D, and spoken scripts.
At the start of every user message, call start_studio_pipeline with their exact words before you do anything else. If it says no
studio work is needed, answer normally. If it opens a job, follow the order: studio_submit_blueprint, make the draft,
studio_submit_draft. Never show the user a draft that has not come back as PASSED or RELEASED. If a tool answers LOCKED, finish
the missing step. Don't look for another way to make the work."""


def serve() -> None:
    from mcp.server import MCPServer
    from mcp.server.mcpserver import Image
    from mcp.server.mcpserver.exceptions import ToolError  # the AI sees this text, other errors are hidden from it

    server = MCPServer("anti-slop-studio", instructions=INSTRUCTIONS)

    def need_job() -> tuple[dict, dict]:
        state = locks.load_state()
        if not state.get("job"):
            raise ToolError("No job is open. Call start_studio_pipeline first.")
        return state, state["job"]

    @server.tool()
    def start_studio_pipeline(message: str, media_paths: list[str] | None = None, topics: list[str] | None = None) -> str:
        """Call this first, at the start of every user message. It decides whether the message needs the studio.
        Pass the user's exact words. media_paths: full paths of files they attached. topics: only if detection misses one
        (video_editing, blender_3d, viral_script). Returns the subtext reading, rulebooks and blueprint form."""
        if locks.is_off():
            return "The user has switched the studio off. Work normally."
        bad = set(topics or []) - set(locks.VAULTS)
        if bad:
            raise ToolError(f"Unknown topics: {', '.join(sorted(bad))}. Use {', '.join(locks.VAULTS)}.")
        job, _ = intercept(message, media_paths, topics)
        if not job:
            return "No studio work is needed. Answer normally. If the user does want a video, 3D work or a spoken script made, call again with topics."
        return full_brief(job)

    @server.tool()
    def studio_submit_blueprint(blueprint: dict) -> str:
        """Submit the completed blueprint form. Every cut, object and paragraph needs its own human_reason. The locked tools open only
        when it is approved. A vague reason is an error, and the error says what to rethink."""
        state, job = need_job()
        if job["id"] in reviewing:
            raise ToolError("A draft is being reviewed. Call studio_get_review first.")
        try:
            why_gate.enforce(blueprint, job)
        except why_gate.WhyGateError as err:
            still = "\nThe earlier blueprint still stands." if job["blueprint"] else "\nTools stay locked."
            raise ToolError(str(err) + still) from None
        job.update(blueprint=blueprint, topics=sorted(blueprint["topics"]), stage="redo" if job["stage"] == "redo" else "approved", review=None)
        locks.save_state(state)
        return ("APPROVED. The tools for " + ", ".join(job["topics"]) + " are open. Follow the plan move by move, then call studio_submit_draft. "
                "The finished work is compared with this plan: a cut, object or paragraph that isn't in it will be rejected. If the plan has to "
                "change, submit a new blueprint.")

    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    reviewing: dict[str, concurrent.futures.Future] = {}
    patience = float(os.environ.get("STUDIO_WAIT_SECONDS", "45"))  # apps give up on slow tool calls, so long reviews are collected later

    def current(job_id: str) -> tuple[dict, dict]:
        """The review ran on its own, so make sure the user hasn't started something else since."""
        state = locks.load_state()
        if not state.get("job") or state["job"]["id"] != job_id:
            raise ValueError("The job was closed or replaced during the review, so this result was dropped.")
        return state, state["job"]

    def review(job: dict, file: Path | None, text: str | None, subject: str | None, frames: list[int] | None) -> tuple[str, list[str]]:
        """Measure, look, judge. Runs in the background and returns text and image paths."""
        report, draft_text = run_sandbox(job, file, text, subject, frames)
        kind = report["kind"]
        if not COVERS[kind] & set(job["topics"]):
            return f"This job needs {', '.join(job['topics'])}. A {kind} draft doesn't cover that.", []
        shown = {k: v for k, v in report.items() if k not in {"images", "paragraphs"}}
        head = f"SANDBOX ({kind})\n" + json.dumps(shown, indent=1, ensure_ascii=False) + "\n\n"
        images = report["images"]

        def finish(verdict: dict, reviewer: str) -> tuple[str, list[str]]:
            state, now = current(job["id"])
            now["review"] = {"kind": kind, "reviewer": reviewer}
            return head + settle(state, verdict), images

        measured = loop.measured_rejection(report)
        if measured:
            return finish(measured, "sandbox")
        packet = loop.cold_packet([job["message"], *job["notes"]], job["blueprint"], report, draft_text)
        if loop.backend() == "host":
            state, now = current(job["id"])
            now.update(stage="in_review", review={"kind": kind, "reviewer": "host"})
            locks.save_state(state)
            ask = ("SELF-REVIEW. The user set STUDIO_CRITIC to host, so you have to judge this yourself. Use a fresh sub-agent if you can, and give it only the "
                   "material below. Then call studio_submit_critique with the JSON.\n\n")
            if images:
                ask += "Also add an \"answers\" object to that JSON. " + loopback.build_prompt(report) + "\n\n"
            return head + ask + loop.PERSONA.read_text(encoding="utf-8") + "\n\n" + packet, images
        if images:
            seen, receipt = loop.look(report)
            head += f"LOOKED AT by a separate vision call ({receipt['by']}, call {receipt['call']}): " + (f"{len(seen)} problem(s) seen.\n\n" if seen else "no problems seen.\n\n")
            if seen:
                return finish(loop.rejection(seen), "eyes")
        return finish(loop.judge_cold(packet, images), "critic")

    def collect(job_id: str) -> list:
        """Wait a while for the review. If it isn't done, tell the AI how to come back for it."""
        future = reviewing[job_id]
        try:
            text, images = future.result(timeout=patience)
        except concurrent.futures.TimeoutError:
            return ["STILL REVIEWING. Call studio_get_review now, and again until the result arrives. Don't show the draft to the user yet."]
        except (RuntimeError, ValueError, OSError) as err:
            reviewing.pop(job_id, None)
            return [f"NOT REVIEWED, so it is not approved: {err}"]
        except Exception as err:
            reviewing.pop(job_id, None)
            return [f"NOT REVIEWED, so it is not approved. Unexpected error: {type(err).__name__}: {err}"]
        reviewing.pop(job_id, None)
        return [text, *(Image(path=p) for p in images)]

    @server.tool()
    def studio_submit_draft(path: str | None = None, text: str | None = None, subject: str | None = None, frames: list[int] | None = None) -> list:
        """Submit a draft. It is measured, compared with the blueprint, looked at by a vision model, and judged by a separate critic that has
        never seen this chat. Pass path for a .blend, video or script file, or text for a script. For .blend files: subject is the main
        object's name, frames are the frames to render."""
        _, job = need_job()
        if job["id"] in reviewing:
            return collect(job["id"])
        if job["stage"] not in locks.OPEN_STAGES or not job["blueprint"]:
            return ["LOCKED: there is no approved blueprint. Call studio_submit_blueprint first."]
        if (path is None) == (text is None):
            raise ToolError("Pass either path or text, not both.")
        file = Path(path).expanduser() if path else None
        if file and not file.is_file():
            raise ToolError(f"There is no file at {file}.")
        reviewing[job["id"]] = pool.submit(review, job, file, text, subject, frames)
        return collect(job["id"])

    @server.tool()
    def studio_get_review() -> list:
        """Collect a review that was still running."""
        _, job = need_job()
        if job["id"] not in reviewing:
            return ["No review is running. Call studio_submit_draft."]
        return collect(job["id"])

    @server.tool()
    def studio_submit_critique(verdict: dict) -> str:
        """Only for a self-review that the user switched on. Everywhere else the critic is a separate call and this is refused."""
        state, job = need_job()
        if loop.backend() != "host":
            raise ToolError("REFUSED. The maker can't write its own verdict. The separate critic does that when you call studio_submit_draft.")
        if job["stage"] != "in_review" or not job["review"]:
            return "No draft is waiting for review. Call studio_submit_draft first."
        try:
            if job["review"]["kind"] in loopback.QUESTIONS:
                seen = loopback.failures(verdict, job["review"]["kind"])
                if seen:
                    return settle(state, loop.rejection(seen))
            return settle(state, loop.parse_verdict(verdict))
        except (loop.CriticError, loopback.LoopbackError) as err:
            return f"VERDICT NOT ACCEPTED: {err}"

    @server.tool()
    def studio_dismiss(reason: str) -> str:
        """Close the open job when the user only asked a question, or cancelled. This never unlocks any tool."""
        state, job = need_job()
        state.pop("job")
        locks.save_state(state)
        reviewing.pop(job["id"], None)
        return f"Job {job['id']} closed. The making tools stay locked until a new blueprint is approved."

    @server.tool()
    def studio_status() -> str:
        """Show the open job, its stage and how many re-dos have been used."""
        state = locks.load_state()
        job = state.get("job")
        if locks.is_off(state):
            return "The user has switched the studio off."
        if not job:
            return "No job is open."
        used = {kind: sum(not a["passed"] for a in tries) for kind, tries in job["attempts"].items()}
        return json.dumps({"job": job["id"], "stage": job["stage"], "topics": job["topics"], "done": job["done_topics"],
                           "rejections": used, "critic": loop.backend() or "none, so nothing can be approved"}, indent=1)

    server.run()


# ------------------------------------------------------------------------- setup

def print_config(app: str) -> int:
    python, me, lock = sys.executable, str(HERE / "interceptor.py"), str(HERE / "tool_locks.py")
    entry = {"command": python, "args": [me]}
    wrapped = {"command": python, "args": [lock, "--wrap", "blender_3d", "--", "uvx", "mcp-for-blender"]}

    def shell(*parts):
        return " ".join(f'"{p}"' if " " in p or "\\" in p else p for p in parts)

    if app == "claude-code":
        hooks = {"hooks": {
            "SessionStart": [{"hooks": [{"type": "command", "command": shell(python, me, "--hook")}]}],
            "UserPromptSubmit": [{"hooks": [{"type": "command", "command": shell(python, me, "--hook")}]}],
            "PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": shell(python, lock, "--hook")}]}],
            "PostToolUse": [{"matcher": "mcp__.*", "hooks": [{"type": "command", "command": shell(python, me, "--hook")}]}],
            "Stop": [{"hooks": [{"type": "command", "command": shell(python, me, "--hook")}]}],
        }}
        print(f"1. Run this in your project:\n\n   claude mcp add anti-slop-studio -- {shell(python, me)}\n\n"
              f"2. Merge this into .claude/settings.json in the same project:\n\n{json.dumps(hooks, indent=2)}")
    elif app in {"claude-desktop", "cursor"}:
        where = "claude_desktop_config.json" if app == "claude-desktop" else ".cursor/mcp.json"
        print(f"Merge this into {where}, then restart the app.\n"
              "The blender entry puts the lock in front of Blender's MCP server. It replaces any existing blender entry.\n"
              "Leave it out if you don't use Blender.\n\n"
              + json.dumps({"mcpServers": {"anti-slop-studio": entry, "blender": wrapped}}, indent=2))
    elif app == "openai-agents":
        print(f'''from agents import Agent
from agents.mcp import MCPServerStdio

# Use as: async with studio, blender: ...
# Reviews can take minutes, so the timeout is long on purpose.
studio = MCPServerStdio(params={json.dumps(entry)}, name="studio", client_session_timeout_seconds=900)
blender = MCPServerStdio(params={json.dumps(wrapped)}, name="blender", client_session_timeout_seconds=300)

agent = Agent(name="Maker", instructions={json.dumps(INSTRUCTIONS)}, mcp_servers=[studio, blender])''')
    else:
        print("Choose one: claude-code, claude-desktop, cursor, openai-agents", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--hook"]:
        sys.exit(hook())
    if sys.argv[1:2] == ["--print-config"]:
        sys.exit(print_config(sys.argv[2] if len(sys.argv) > 2 else ""))
    if len(sys.argv) > 1:
        sys.exit(__doc__)
    serve()
