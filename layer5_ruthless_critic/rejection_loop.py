#!/usr/bin/env python3
"""Layer 5: a rival AI judges each draft, and weak drafts go back to be redone.

A draft gets up to MAX_REDOS automatic re-dos. If it still fails after that, it
is released together with its unsolved problems. It is never quietly passed.

The critic is chosen with STUDIO_CRITIC:
    host       (default) the connected AI hands the packet to a fresh sub-agent
    anthropic  a separate Claude call. Needs ANTHROPIC_API_KEY
    openai     any OpenAI-compatible API. Needs OPENAI_API_KEY and STUDIO_CRITIC_MODEL
    command    runs STUDIO_CRITIC_CMD, sends the packet on stdin, reads JSON back

anthropic and openai send the draft to that provider and use your API credit.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shlex
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

MAX_REDOS = 5
PASS_SCORE = 7
SCORES = ("hook", "pacing", "craft", "originality", "truth")
PERSONA = Path(__file__).with_name("director_persona.md")


class CriticError(RuntimeError):
    pass


def backend() -> str:
    return os.environ.get("STUDIO_CRITIC", "host").strip().lower()


def build_packet(message: str, blueprint: dict, report: dict, draft_text: str | None) -> str:
    """Everything the critic may see. The maker's own excuses are left out on purpose."""
    shown = {k: v for k, v in report.items() if k not in {"images", "lines"}}
    parts = [
        f"<REQUEST>\n{message}\n</REQUEST>",
        f"<BLUEPRINT>\n{json.dumps(blueprint, ensure_ascii=False, indent=1)}\n</BLUEPRINT>",
        f"<SANDBOX_REPORT>\n{json.dumps(shown, ensure_ascii=False, indent=1)}\n</SANDBOX_REPORT>",
    ]
    if draft_text is not None:
        timed = "\n".join(f"[{line['start']}s] {line['text']}" for line in report.get("lines", []))
        parts.append(f"<DRAFT>\n{timed or draft_text}\n</DRAFT>")
    else:
        parts.append("<DRAFT>\nSee the attached images. " + report.get("image_guide", "") + "\n</DRAFT>")
    return "\n\n".join(parts)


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
    value = os.environ.get(name)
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


def _ask_anthropic(packet: str, images: list[str]) -> str:
    return call_anthropic(PERSONA.read_text(encoding="utf-8"), packet, images,
                          os.environ.get("STUDIO_CRITIC_MODEL", "claude-opus-5-6"), _need("ANTHROPIC_API_KEY"))


def _ask_openai(packet: str, images: list[str]) -> str:
    return call_openai(PERSONA.read_text(encoding="utf-8"), packet, images, _need("STUDIO_CRITIC_MODEL"), _need("OPENAI_API_KEY"),
                       os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"))


def _ask_command(packet: str, images: list[str]) -> str:
    prompt = PERSONA.read_text(encoding="utf-8") + "\n\n" + packet
    if images:
        prompt += "\n\nImage files to open and look at:\n" + "\n".join(images)
    # STUDIO_OFF stops the critic's own session from being locked by our hooks.
    try:
        done = subprocess.run(shlex.split(_need("STUDIO_CRITIC_CMD"), posix=os.name != "nt"), input=prompt, capture_output=True,
                              text=True, timeout=600, env={**os.environ, "STUDIO_OFF": "1"})
    except (OSError, subprocess.TimeoutExpired) as err:
        raise CriticError(f"The critic command failed: {err}") from None
    if done.returncode:
        raise CriticError(f"The critic command exited with {done.returncode}: {done.stderr.strip()[:300]}")
    return done.stdout


def parse_verdict(raw: str | dict) -> dict:
    """Read the critic's JSON and re-decide pass or reject from its own evidence."""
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
    failures = [f for f in raw.get("failures") or [] if isinstance(f, dict) and f.get("problem")]
    for f in failures:
        if len(str(f.get("evidence", "")).strip()) < 5:
            raise CriticError(f"A failure has no evidence: {f['problem'][:80]}")
    serious = [f for f in failures if str(f.get("severity", "major")).lower() != "minor"]
    low = [s for s in SCORES if scores[s] < PASS_SCORE]
    rejected = bool(serious or low or raw.get("verdict") != "pass")
    if rejected and not failures:
        raise CriticError("The critic rejected the draft without naming a failure.")
    return {"passed": not rejected, "scores": {s: scores[s] for s in SCORES}, "failures": failures,
            "strongest_moment": raw.get("strongest_moment", ""), "cannot_judge": raw.get("cannot_judge") or []}


def ask_critic(packet: str, images: list[str]) -> dict | None:
    """Return a verdict, or None when the connected AI has to run the critic itself."""
    name = backend()
    if name == "host":
        return None
    asks = {"anthropic": _ask_anthropic, "openai": _ask_openai, "command": _ask_command}
    if name not in asks:
        raise CriticError(f"Unknown STUDIO_CRITIC '{name}'. Use host, anthropic, openai or command.")
    return parse_verdict(asks[name](packet, images))


def measured_rejection(report: dict) -> dict | None:
    """Failures the sandbox can prove don't need an opinion."""
    if not report["hard_fails"]:
        return None
    return {"passed": False, "scores": {}, "strongest_moment": "", "cannot_judge": [],
            "failures": [{"severity": "major", "where": report["kind"], "problem": p, "evidence": "measured by the sandbox", "fix": ""}
                         for p in report["hard_fails"]]}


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
