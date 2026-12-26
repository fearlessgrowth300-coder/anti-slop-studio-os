#!/usr/bin/env python3
"""The MCP server: the five gates as tools, built on the official Python MCP SDK.

    python mcp_server/server.py

It finds the vaults and layers by its own location, so it works from any folder.
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for folder in (HERE, HERE.parent):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tool_locks as locks  # noqa: E402
from interceptor import AntiSlopInterceptor, GateError, opening_brief  # noqa: E402

INSTRUCTIONS = """MANDATORY 5-GATE CREATIVE PIPELINE for video edits, motion graphics, scripts, Blender and 3D, web pages and apps, and
marketing (ads, emails, sales copy).
At the start of every user message, call start_studio_pipeline with their exact words before you do anything else. If it says no
studio work is needed, answer normally. If it opens a job, go through the gates in strict order: gate_1_human_psychology,
gate_2_load_veteran_vault, gate_3_lock_blueprint, make the draft, gate_4_sensory_sandbox, gate_5_ruthless_critic. Tools that make
the work stay locked until gate 3. Never show the user a draft that has not come back as PASSED or RELEASED. You can't score your
own work: gate 5 does that with a separate critic. After a rejection, change only the steps it names. If a tool answers LOCKED, finish the missing gate. Don't look for another way."""


def serve() -> None:
    try:
        from mcp.server import MCPServer
        from mcp.server.mcpserver import Image
        from mcp.server.mcpserver.exceptions import ToolError  # the AI sees this text, other errors are hidden from it
    except ImportError:
        sys.exit(f"This server needs version 2 of the mcp package. Run: {sys.executable} -m pip install -r \"{HERE / 'requirements.txt'}\"")

    server = MCPServer("anti-slop-studio-os", instructions=INSTRUCTIONS)
    studio = AntiSlopInterceptor()
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    running: dict[str, concurrent.futures.Future] = {}
    patience = float(os.environ.get("STUDIO_WAIT_SECONDS", "45"))  # apps give up on slow tool calls, so long checks are collected later

    def gate(step, *args):
        """Run a quick gate. A refusal becomes a real tool error, so the AI can't mistake it for progress."""
        try:
            return step(*args)
        except (GateError, ValueError, RuntimeError, OSError) as err:
            raise ToolError(str(err)) from None

    def busy(job_id: str) -> None:
        if job_id in running:
            raise ToolError("A check is still running. Call get_review_result first.")

    def collect(job_id: str) -> list:
        """Wait a while for a slow gate. If it isn't done, tell the AI how to come back for it."""
        try:
            text, images = running[job_id].result(timeout=patience)
        except concurrent.futures.TimeoutError:
            return ["STILL CHECKING. Call get_review_result now, and again until the result arrives. Don't show the draft to the user yet."]
        except (GateError, RuntimeError, ValueError, OSError) as err:
            running.pop(job_id, None)
            raise ToolError(f"NOT REVIEWED, so it is not approved: {err}") from None
        except Exception as err:
            running.pop(job_id, None)
            raise ToolError(f"NOT REVIEWED, so it is not approved. Unexpected error: {type(err).__name__}: {err}") from None
        running.pop(job_id, None)
        return [text, *(Image(path=p) for p in images)]

    def open_job() -> dict:
        job = locks.load_state().get("job")
        if not job:
            raise ToolError("No job is open. Call start_studio_pipeline with the user's exact message first.")
        return job

    @server.tool()
    def start_studio_pipeline(message: str, media_paths: list[str] | None = None, topics: list[str] | None = None) -> str:
        """Call this first, at the start of every user message. It decides whether the message needs the studio, and opens gate 0 with
        the user's creator memory: their brand, past mistakes and proven winners.
        Pass the user's exact words. media_paths: full paths of files they attached. topics: only if detection misses one
        (video, motion, script, blender, web, marketing)."""
        if locks.is_off():
            return "The user has switched the studio off. Work normally."
        job = gate(studio.start, message, media_paths, topics)
        if not job:
            return "No studio work is needed. Answer normally. If the user does want a video, 3D work or a spoken script made, call again with topics."
        return opening_brief(job)

    @server.tool()
    def start_new_studio_session() -> str:
        """Drop the open job and go back to gate 0. Use it when the user cancels, starts over, or only asked a question.
        This never unlocks any tool."""
        running.clear()
        studio.reset()
        return "SESSION RESET. Everything is locked at gate 0. For a creative request, call start_studio_pipeline."

    @server.tool()
    def gate_1_human_psychology(emotional_truth: str, hook_trigger: str, boredom_risks: list[str]) -> str:
        """GATE 1: map the person before touching any tool.
        emotional_truth: the unspoken subtext, sarcasm, desire or tension in this request.
        hook_trigger: the exact thing that stops a distracted person in the first 3 seconds.
        boredom_risks: at least two exact moments where a person would lose interest."""
        return gate(studio.gate_1_map_psychology, emotional_truth, hook_trigger, boredom_risks)

    @server.tool()
    def gate_2_load_veteran_vault(domain: str) -> str:
        """GATE 2: load the veteran rulebook and ban list. domain: video, motion, script, blender, web or marketing. Call it once for each topic of the job.
        The last one also returns the blueprint form."""
        return gate(studio.gate_2_load_veteran_vault, domain)

    @server.tool()
    def gate_3_lock_blueprint(blueprint: dict) -> str:
        """GATE 3: submit the completed blueprint form from gate 2. Every cut, object and paragraph needs its own human_reason, and every cut
        names the Murch priority it serves. A vague reason or a banned cliché is an error that says what to rethink. Tools unlock here."""
        busy(open_job()["id"])
        return gate(studio.gate_3_lock_blueprint, blueprint)

    @server.tool()
    def check_tool_unlock_status() -> str:
        """Show the current gate, whether the making tools are unlocked, how many re-dos were used, and which critic will judge."""
        return json.dumps(gate(studio.status), indent=1)

    @server.tool()
    def gate_4_sensory_sandbox(sensory_audit_notes: str, path: str | None = None, text: str | None = None, subject: str | None = None,
                               frames: list[int] | None = None) -> list:
        """GATE 4: hand in the draft itself. It is measured, compared with the blueprint, and its pictures are checked by a vision model.
        sensory_audit_notes: what you saw, heard or tripped over when you inspected it, and where. path: a .blend, a video, a text file, or a web page
        (.html file, folder with index.html, or an address such as http://localhost:3000). text: a script, ad or email. For .blend files: subject is the main object's name, frames are the frames to render."""
        job = open_job()
        if job["id"] not in running:
            job, file = gate(studio.check_gate_4, sensory_audit_notes, path, text)
            running[job["id"]] = pool.submit(studio.gate_4_sensory_sandbox, job, file, text, subject, frames)
        return collect(job["id"])

    @server.tool()
    def gate_5_ruthless_critic(self_review: dict | None = None) -> list:
        """GATE 5: have the draft from gate 4 judged by a separate critic that has never seen this chat or your reasons. It needs an overall 9.0.
        You can't pass a score. self_review is only for users who switched self-review on, and is refused otherwise."""
        job = open_job()
        if job["id"] not in running:
            if self_review is not None and gate(studio.status)["critic"] != "host":
                raise ToolError("REFUSED. The maker can't score its own work. Call gate_5_ruthless_critic without self_review, and the separate critic will.")
            job = gate(studio.check_gate_5)
            running[job["id"]] = pool.submit(studio.gate_5_ruthless_critic, job, self_review)
        return collect(job["id"])

    @server.tool()
    def get_review_result() -> list:
        """Collect gate 4 or gate 5 when it was still checking."""
        job = open_job()
        if job["id"] not in running:
            return ["Nothing is running. Call check_tool_unlock_status to see the next step."]
        return collect(job["id"])

    @server.tool()
    def log_post_publish_feedback(domain: str, hook_text_or_mechanic: str, three_sec_hold_rate_pct: float | None = None,
                                  avg_percentage_viewed: float | None = None, sharp_dropoff_timestamps: list[str] | None = None,
                                  top_audience_feedback: list[str] | None = None, other_metrics: dict[str, float] | None = None,
                                  worked: bool | None = None) -> str:
        """After publishing: save real results so the next job learns from them. Only pass numbers and comments the user gave you. Never estimate.
        domain: video, motion, script, blender, web or marketing. For work without a retention curve, pass other_metrics, such as
        {"click_rate_pct": 3.1}, and worked, which is the user's own judgement."""
        result = gate(lambda: studio.log_post_publish_feedback(
            domain=domain, hook_text_or_mechanic=hook_text_or_mechanic, three_sec_hold_rate_pct=three_sec_hold_rate_pct, avg_percentage_viewed=avg_percentage_viewed,
            sharp_dropoff_timestamps=sharp_dropoff_timestamps, top_audience_feedback=top_audience_feedback, other_metrics=other_metrics, worked=worked))
        return json.dumps(result, indent=1)

    @server.tool()
    def save_creator_brand(creator_name: str | None = None, tone_and_voice: str | None = None, banned_words: list[str] | None = None,
                           primary_colors: list[str] | None = None, typography: str | None = None, audio_mix_target_lufs: float | None = None) -> str:
        """Remember the user's brand for every later job. Only save what the user told you. Anything left out stays as it is. banned_words
        replaces the whole list. Colours look like #0F172A."""
        brand = gate(lambda: studio.save_creator_brand(creator_name=creator_name, tone_and_voice=tone_and_voice, banned_words=banned_words,
                                                       primary_colors=primary_colors, typography=typography, audio_mix_target_lufs=audio_mix_target_lufs))
        return "SAVED. Creator memory now holds:\n" + json.dumps(brand, indent=1, ensure_ascii=False)

    server.run()


if __name__ == "__main__":
    serve()
