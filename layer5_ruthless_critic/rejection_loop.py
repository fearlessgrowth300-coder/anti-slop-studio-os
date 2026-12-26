#!/usr/bin/env python3
"""Layer 5, LAW 3: a critic with zero memory.

The critic is always a fresh, separate call. It has never seen the chat, the blueprint's reasons, earlier drafts or the
maker's notes, so it has nothing to defend. It gets the request, who is watching, the measurements and the draft.

A draft gets up to MAX_REDOS automatic re-dos. If it still fails after that, it is released together with its unsolved
problems. It is never quietly passed.

The critic is the first of these that is available, or the one named in STUDIO_CRITIC:
    anthropic  a Claude API call. Needs ANTHROPIC_API_KEY
    openai     any OpenAI-compatible API. Needs OPENAI_API_KEY and STUDIO_CRITIC_MODEL
    claude     a new Claude Code process with no tools, settings, history or memory. Uses your Claude login
    command    runs STUDIO_CRITIC_CMD, sends the packet on stdin, reads JSON back
    host       the connected AI reviews its own work. This breaks the law, so it only happens if you ask for it

With none of them, a draft can't be approved at all. Settings are read from the environment, then from
~/.anti-slop-studio/critic.env. Every choice sends the draft to that provider and uses your credit or plan.

    python layer5_ruthless_critic/rejection_loop.py --check     show which critic will be used
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path

MAX_REDOS = 5
PASS_SCORE = 9.0     # the overall score a draft needs. Change it with STUDIO_PASS_SCORE
FLOOR = 7            # and no single part may be below this
SCORES = ("hook", "pacing", "craft", "originality", "truth")
PERSONA = Path(__file__).with_name("director_persona.md")
BACKENDS = ("anthropic", "openai", "claude", "codex", "command", "host")
NO_CRITIC = ("No separate critic is set up, and the maker isn't allowed to review its own work. Tell the user to do one of these: install Claude Code "
             "or OpenAI Codex and sign in, or put ANTHROPIC_API_KEY (or OPENAI_API_KEY and STUDIO_CRITIC_MODEL) in ~/.anti-slop-studio/critic.env.")


class CriticError(RuntimeError):
    pass


# ---------------------------------------------------------------- which critic

def setting(name: str, default: str | None = None) -> str | None:
    """The environment first, then critic.env, because desktop apps don't pass your shell's variables on."""
    if os.environ.get(name):
        return os.environ[name]
    file = Path(os.environ.get("STUDIO_CRITIC_FILE") or Path.home() / ".anti-slop-studio" / "critic.env")
    try:
        lines = file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return default
    for line in lines:
        key, found, value = line.partition("=")
        if found and key.strip() == name and value.strip():
            return value.strip().strip("\"'")
    return default


def _claude_program() -> str | None:
    home = Path.home()
    places = [shutil.which("claude"), home / ".local/bin/claude", home / ".claude/local/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude"]
    return next((str(p) for p in places if p and Path(p).exists()), None)


def _codex_program() -> str | None:
    home = Path.home()
    places = [shutil.which("codex"), home / ".local/bin/codex", "/opt/homebrew/bin/codex", "/usr/local/bin/codex"]
    return next((str(p) for p in places if p and Path(p).exists()), None)


def backend() -> str | None:
    """The critic that will be used, or None when there isn't one."""
    chosen = (setting("STUDIO_CRITIC") or "").strip().lower()
    if chosen:
        if chosen not in BACKENDS:
            raise CriticError(f"Unknown STUDIO_CRITIC '{chosen}'. Use {', '.join(BACKENDS)}.")
        return chosen
    if setting("ANTHROPIC_API_KEY"):
        return "anthropic"
    if setting("OPENAI_API_KEY") and setting("STUDIO_CRITIC_MODEL"):
        return "openai"
    return "claude" if _claude_program() else "codex" if _codex_program() else None


# ------------------------------------------------------------- what the critic sees

SHOWN_MEASUREMENTS = ("kind", "seconds", "words", "words_per_minute", "drop_offs", "warnings", "width", "height", "fps", "cuts", "shot_lengths", "freezes",
                      "audio", "frame_range", "lights", "camera", "motion", "places", "we_words", "you_words", "asks", "claims_to_confirm", "title", "fonts", "text_sizes_px",
                      "first_screen_buttons", "layout_shift")


def cold_packet(messages: list[str], blueprint: dict, report: dict, draft_text: str | None) -> str:
    """Build the only text the critic gets. It is a list of what may go in, so nothing new can leak by accident.

    Left out on purpose: every human_reason, the plan, the builder's notes, the number of re-dos and earlier verdicts.
    """
    viewer = {k: blueprint["viewer"][k] for k in ("who", "where", "before")}
    measured = {k: report[k] for k in SHOWN_MEASUREMENTS if k in report}
    parts = ["<REQUEST>\n" + "\n".join(messages) + "\n</REQUEST>",
             f"<VIEWER>\n{json.dumps(viewer, ensure_ascii=False, indent=1)}\n</VIEWER>",
             f"<SANDBOX_REPORT>\n{json.dumps(measured, ensure_ascii=False, indent=1)}\n</SANDBOX_REPORT>"]
    if draft_text is not None:
        numbered = "\n".join(f"[P{line['paragraph']} {line['start']}s] {line['text']}" for line in report.get("lines", []))
        if not numbered:
            numbered = "\n\n".join(f"[P{i}] {p}" for i, p in enumerate(report.get("paragraphs", []), 1))
        parts.append(f"<DRAFT>\n{numbered or draft_text}\n</DRAFT>")
    else:
        parts.append("<DRAFT>\nSee the attached images. " + report.get("image_guide", "") + (f"\n\nThe words on the page:\n{report['visible_text'][:8000]}" if report.get("visible_text") else "") + "\n</DRAFT>")
    return "\n\n".join(parts)


# -------------------------------------------------------------------- model calls

def _post(url: str, headers: dict, body: dict) -> dict:
    request = urllib.request.Request(url, json.dumps(body).encode(), {"content-type": "application/json", **headers})
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            return json.load(response)
    except urllib.error.HTTPError as err:
        raise CriticError(f"The model API answered {err.code}: {err.read().decode(errors='replace')[:300]}") from None
    except (urllib.error.URLError, TimeoutError, ValueError) as err:
        raise CriticError(f"Could not reach the model API: {err}") from None


def _images(paths: list[str]) -> list[tuple[str, str]]:
    return [("image/png" if p.endswith(".png") else "image/jpeg", base64.b64encode(Path(p).read_bytes()).decode()) for p in paths]


def _need(name: str) -> str:
    value = setting(name)
    if not value:
        raise CriticError(f"{name} is not set.")
    return value


def call_anthropic(system: str, prompt: str, images: list[str], model: str, key: str, base: str = "https://api.anthropic.com") -> str:
    content = [{"type": "image", "source": {"type": "base64", "media_type": kind, "data": data}} for kind, data in _images(images)]
    body = {"model": model, "max_tokens": 16000, "messages": [{"role": "user", "content": content + [{"type": "text", "text": prompt}]}]}
    if system:
        body["system"] = system
    answer = _post(f"{base}/v1/messages", {"x-api-key": key, "anthropic-version": "2023-06-01"}, body)
    if answer.get("stop_reason") == "max_tokens":
        raise CriticError("The model's answer was cut off because it was too long.")
    return "".join(block.get("text", "") for block in answer.get("content", []))


def call_openai(system: str, prompt: str, images: list[str], model: str, key: str, base: str = "https://api.openai.com/v1") -> str:
    """Works with OpenAI and with anything that copies its chat API, such as Ollama, LM Studio, vLLM or OpenRouter."""
    content: str | list = prompt
    if images:
        content = [{"type": "text", "text": prompt}]
        content += [{"type": "image_url", "image_url": {"url": f"data:{kind};base64,{data}"}} for kind, data in _images(images)]
    messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": content}]
    answer = _post(f"{base.rstrip('/')}/chat/completions", {"authorization": f"Bearer {key}"}, {"model": model, "messages": messages})
    try:
        return answer["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        raise CriticError("The model API returned no answer.") from None


def _call_claude_code(system: str, prompt: str, images: list[str], model: str | None) -> str:
    """Start a new Claude Code process that knows nothing: no tools, no settings, no MCP servers, no history, an empty folder."""
    program = _claude_program()
    if not program:
        raise CriticError("Claude Code was not found.")
    content = [{"type": "image", "source": {"type": "base64", "media_type": kind, "data": data}} for kind, data in _images(images)]
    message = {"type": "user", "message": {"role": "user", "content": [*content, {"type": "text", "text": prompt}]}}
    command = [program, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--system-prompt", system, "--tools", "",
               "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence", "--disable-slash-commands"]
    if model:
        command += ["--model", model]
    clean = {k: v for k, v in os.environ.items() if k not in {"CLAUDECODE", "CLAUDE_PROJECT_DIR", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID"}}
    clean.update(STUDIO_OFF="1", CLAUDE_CODE_DISABLE_AUTO_MEMORY="1", CLAUDE_CODE_DISABLE_CLAUDE_MDS="1")
    with tempfile.TemporaryDirectory(prefix="studio_critic_") as empty:
        try:
            done = subprocess.run(command, input=json.dumps(message) + "\n", capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=600, cwd=empty, env=clean)
        except (OSError, subprocess.TimeoutExpired) as err:
            raise CriticError(f"Claude Code did not answer: {err}") from None
    for line in reversed(done.stdout.splitlines()):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            if event.get("is_error"):
                raise CriticError(f"Claude Code answered with an error: {str(event.get('result'))[:300]}")
            return str(event.get("result") or "")
    raise CriticError(f"Claude Code stopped without an answer: {done.stderr.strip()[-300:]}")


def _call_codex(system: str, prompt: str, images: list[str], model: str | None) -> str:
    """Start a new Codex process that knows nothing: no saved session, no user settings, no MCP servers, an empty folder, and no way to change files.

    Codex still reads a personal ~/.codex/AGENTS.md, and has no switch for that. The message tells it to leave those lines aside.
    """
    program = _codex_program()
    if not program:
        raise CriticError("Codex was not found.")
    with tempfile.TemporaryDirectory(prefix="studio_critic_") as empty:
        answer = Path(empty) / "answer.txt"
        command = [program, "exec", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--skip-git-repo-check", "--sandbox", "read-only", "--color", "never", "--cd", empty,
                   "-c", 'web_search="disabled"']
        for image in images:
            command += ["--image", str(Path(image).resolve())]
        if model:
            command += ["--model", model]
        command += ["--output-last-message", str(answer), "-"]
        try:
            done = subprocess.run(command, input=f"{system}\n\nEverything you need is in this message and its pictures. Don't run commands or open files. If other standing instructions from this computer reached you, they aren't for this review. Only answer.\n\n{prompt}", capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=600, cwd=empty, env={**os.environ, "STUDIO_OFF": "1"})
        except (OSError, subprocess.TimeoutExpired) as err:
            raise CriticError(f"Codex did not answer: {err}") from None
        text = answer.read_text(encoding="utf-8").strip() if answer.exists() else ""
        if done.returncode or not text:
            raise CriticError(f"Codex stopped without an answer. Is it signed in (codex login) and up to date? {done.stderr.strip()[-300:]}")
        return text


def _call_command(system: str, prompt: str, images: list[str]) -> str:
    text = system + "\n\n" + prompt
    if images:
        text += "\n\nImage files to open and look at:\n" + "\n".join(images)
    try:
        done = subprocess.run(shlex.split(_need("STUDIO_CRITIC_CMD"), posix=os.name != "nt"), input=text, capture_output=True, text=True, timeout=600,
                              env={**os.environ, "STUDIO_OFF": "1"})
    except (OSError, subprocess.TimeoutExpired) as err:
        raise CriticError(f"The critic command failed: {err}") from None
    if done.returncode:
        raise CriticError(f"The critic command exited with {done.returncode}: {done.stderr.strip()[:300]}")
    return done.stdout


def ask_fresh(system: str, prompt: str, images: list[str]) -> tuple[str, dict]:
    """One separate call with no history. Returns the answer and a receipt that shows who answered what."""
    name = backend()
    if name is None:
        raise CriticError(NO_CRITIC)
    if name == "host":
        raise CriticError("STUDIO_CRITIC is set to host, so there is no separate call to make.")
    model = setting("STUDIO_CRITIC_MODEL")
    if name == "anthropic":
        model = model or "claude-opus-5-6"
        answer = call_anthropic(system, prompt, images, model, _need("ANTHROPIC_API_KEY"))
    elif name == "openai":
        answer = call_openai(system, prompt, images, _need("STUDIO_CRITIC_MODEL"), _need("OPENAI_API_KEY"), setting("OPENAI_BASE_URL", "https://api.openai.com/v1"))
    elif name == "claude":
        answer = _call_claude_code(system, prompt, images, model)
    elif name == "codex":
        answer = _call_codex(system, prompt, images, model)
    else:
        answer = _call_command(system, prompt, images)
    return answer, {"by": name, "model": model or "default", "call": uuid.uuid4().hex[:8], "saw": hashlib.sha256(prompt.encode()).hexdigest()[:12]}


def look(report: dict) -> tuple[list[dict], dict]:
    """LAW 2 with a separate vision call. Returns the problems it saw. One retry if a question was skipped."""
    from layer4_sandboxes import loopback
    prompt, extra = loopback.build_prompt(report), ""
    for attempt in (1, 2):
        answer, receipt = ask_fresh(loopback.SYSTEM, prompt + extra, report["images"])
        try:
            return loopback.failures(answer, loopback.kind_of(report), report.get("departures", ())), receipt
        except loopback.LoopbackError as err:
            if attempt == 2:
                raise CriticError(f"The vision model did not answer properly: {err}") from None
            extra = f"\n\nAnswer all questions. An earlier answer was refused: {err}"
    raise AssertionError


def judge_cold(packet: str, images: list[str]) -> dict:
    """LAW 3. A new call for every verdict, and also for a retry after an unusable answer."""
    for attempt in (1, 2):
        answer, receipt = ask_fresh(persona(), packet, images)
        try:
            return {**parse_verdict(answer), "receipt": receipt}
        except CriticError:
            if attempt == 2:
                raise
    raise AssertionError


def pass_score() -> float:
    try:
        return min(10.0, max(1.0, float(setting("STUDIO_PASS_SCORE") or PASS_SCORE)))
    except ValueError:
        raise CriticError("STUDIO_PASS_SCORE must be a number from 1 to 10.") from None


def persona(needed: float | None = None) -> str:
    """The critic's instructions, with the pass mark that is really in use."""
    mark = pass_score() if needed is None else needed
    return PERSONA.read_text(encoding="utf-8").replace("9.0", f"{mark:.1f}").replace("score it below 9,", f"score it below {mark:g},")


def parse_verdict(raw: str | dict, needed: float | None = None) -> dict:
    """Read the critic's JSON and re-decide pass or reject from its own evidence."""
    needed = pass_score() if needed is None else needed
    if isinstance(raw, str):
        found = re.search(r"\{.*\}", raw, re.S)
        if not found:
            raise CriticError("The critic did not return JSON.")
        try:
            raw = json.loads(found.group(0))
        except json.JSONDecodeError as err:
            raise CriticError(f"The critic returned broken JSON: {err}") from None
    scores = raw.get("scores") or {}
    missing = [s for s in SCORES if not isinstance(scores.get(s), (int, float)) or not 1 <= scores[s] <= 10]
    if missing:
        raise CriticError(f"The critic must score {', '.join(missing)} from 1 to 10.")
    overall = raw.get("score")
    if not isinstance(overall, (int, float)) or not 1 <= overall <= 10:
        raise CriticError("The critic must give an overall score from 1 to 10.")
    if overall > max(scores[s] for s in SCORES):
        raise CriticError("The overall score can't be higher than every part of the work.")
    failures = [f for f in raw.get("failures") or [] if isinstance(f, dict) and f.get("problem")]
    for f in failures:
        if len(str(f.get("evidence", "")).strip()) < 5:
            raise CriticError(f"A failure has no evidence: {f['problem'][:80]}")
    serious = [f for f in failures if str(f.get("severity", "major")).lower() != "minor"]
    low = [s for s in SCORES if scores[s] < FLOOR]
    rejected = bool(serious or low or overall < needed or raw.get("verdict") == "reject")
    if rejected and not failures:
        raise CriticError("The critic rejected the draft without naming a failure.")
    return {"passed": not rejected, "score": overall, "needed": needed, "scores": {s: scores[s] for s in SCORES}, "failures": failures,
            "strongest_moment": raw.get("strongest_moment", ""), "cannot_judge": raw.get("cannot_judge") or []}


def measured_rejection(report: dict) -> dict | None:
    """Failures the sandbox can prove don't need an opinion."""
    if not report["hard_fails"]:
        return None
    return rejection([{"severity": "major", "where": report["kind"], "problem": p, "evidence": "measured by the sandbox", "fix": ""}
                      for p in report["hard_fails"]])


def rejection(failures: list[dict]) -> dict:
    return {"passed": False, "scores": {}, "strongest_moment": "", "cannot_judge": [], "failures": failures}


def decide(attempts: list[dict], verdict: dict, max_redos: int = MAX_REDOS) -> dict:
    """Record the attempt and choose what happens next: pass, redo or release."""
    attempts.append(verdict)
    rejections = sum(not a["passed"] for a in attempts)
    if verdict["passed"]:
        return {"action": "pass", "redo": rejections}
    if rejections > max_redos:
        best = min(range(len(attempts)), key=lambda i: (len(attempts[i]["failures"]), -sum(attempts[i]["scores"].values())))
        return {"action": "release", "redo": max_redos, "best_attempt": best + 1}
    return {"action": "redo", "redo": rejections, "left": max_redos - rejections}


if __name__ == "__main__":
    if sys.argv[1:] != ["--check"]:
        sys.exit(__doc__)
    try:
        name = backend()
    except CriticError as err:
        sys.exit(str(err))
    if name is None:
        sys.exit(NO_CRITIC)
    print("The app reviews its own work (STUDIO_CRITIC=host)." if name == "host" else f"Separate critic: {name}, model {setting('STUDIO_CRITIC_MODEL') or 'default'}.")
