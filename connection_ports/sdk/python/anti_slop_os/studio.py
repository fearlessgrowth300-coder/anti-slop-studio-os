"""Ideas, planner, builder and critic around any model.

First three different ideas are pictured and a separate director picks one. Then Agent A plans, Agent B builds, the eyes look at the result, and Agent C judges. Each is a separate call that sees only what it
needs. The critic starts cold: it never gets the plan's reasons, the builder's notes or earlier verdicts. Use run() for the built-in loop, or graph() for the same three agents as a LangGraph graph.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ._engine import CreatorMemoryStore, direction_gate, interceptor, loopback, rejection_loop, retention_doctor, shot_surgery, surgical_patch, why_gate

Ask = Callable[[str, str, list], str]
MAX_PLANS = 4
ORDER = ("viral_script", "marketing_persuasion", "blender_3d", "video_editing", "motion_graphics", "full_stack_product")
TEXTS = {"viral_script", "marketing_persuasion"}
RENDERED = {"blender_3d", "video_editing", "motion_graphics"}

THINKER = ("You are the one with the ideas in a creative studio. You think in pictures and seconds, and you never fall in love with the first idea. "
           "Answer with one JSON object that fits the directions form, and nothing else.")
PLANNER = ("You are the planner in a creative studio. You decide what gets made and why. You never make it yourself. "
           "Answer with one JSON object that fits the blueprint form, and nothing else.")
BUILDER = ("You are the builder in a creative studio. A blueprint has been approved. Follow it action by action, obey the vault, and use nothing "
           "from the ban-list. Answer with the finished work only: no introduction, no explanation, no closing remarks.")
OUTPUTS = {
    "marketing_persuasion": "Write the finished copy, with exactly one paragraph for each 'paragraph' action in the blueprint, in that order, and an empty line between "
                            "paragraphs. Start an email with a 'Subject:' line, which counts as a paragraph. Never invent proof. Mark anything unsourced as [CHECK].",
    "full_stack_product": "Write one complete HTML file with its CSS and JavaScript inside. Give each section the selector it has in the blueprint, and add no other sections. "
                          "Handle loading, empty and error states. Answer with the code only.",
    "motion_graphics": "Write the full motion plan: for each graphic its entrance time, start and end position, curve, stagger, hold time and sound. "
                       "Cut only at the seconds of the 'cut' actions in the blueprint.",
    "viral_script": "Write the full script as it will be spoken, with exactly one paragraph for each 'paragraph' action in the blueprint, in that order, and an "
                    "empty line between paragraphs. Put stage directions in [square brackets] inside the paragraph they belong to.",
    "blender_3d": "Write one complete Blender Python (bpy) script that builds the whole scene from an empty file, with camera, lights, materials and "
                  "keyframes. Give every object the object_name it has in the blueprint, and create no other objects. Don't save or render, because the "
                  "studio does that. Answer with the code only.",
    "video_editing": "Write the full edit as a cut list: for each shot the source, in and out times, the sound, and any text on screen. "
                     "Cut only at the seconds of the 'cut' actions in the blueprint.",
}


class StudioError(RuntimeError):
    """The studio could not finish. The message says which step stopped it."""


@dataclass
class Result:
    text: str                                       # the final answer, script, code or cut list
    passed: bool = True                             # False: still flawed after every re-do, see problems
    used_studio: bool = False                       # False: an ordinary message that got an ordinary answer
    path: str | None = None                         # the rendered file, when there is one
    problems: list[str] = field(default_factory=list)
    redos: int = 0
    score: float | None = None                      # the critic's overall score, None if a measured problem stopped it first
    scores: dict[str, float] = field(default_factory=dict)
    assumptions: list[str] = field(default_factory=list)
    direction: dict | None = None                   # the idea that was chosen, why, and the ones that lost
    blueprint: dict | None = None
    parts: dict[str, "Result"] = field(default_factory=dict)   # one entry per topic, when a job has several


def _json_from(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON object was found")
    data = json.loads(text[start:end + 1])
    if not isinstance(data, dict):
        raise ValueError("the JSON is not an object")
    return data


def _clean(text: str) -> str:
    """Take the work out of a code fence, if the model added one."""
    whole = re.fullmatch(r"\s*```[\w-]*\n(.*?)\n?```\s*", text, re.S)
    return (whole.group(1) if whole else text).strip()


class Studio:
    """Wrap a model so creative requests go through all five layers.

    ask:        function(system, prompt, image_paths) -> text. Any model works. It must not remember earlier calls: send each one as a
                new conversation, or the critic isn't cold. The ready-made models below do this.
    critic:     the same kind of function for the rival AI. Defaults to ask. A different model judges more independently.
    eyes:       the same kind of function for looking at pictures of 3D and video work. Needs a model that can see. Defaults to ask.
    render:     function(draft_text, blueprint) -> path of a .blend or video file. Needed for 3D and video work.
    pass_score: the overall score from 1 to 10 that a draft needs. 9.0 unless you change it.
    memory:     a CreatorMemoryStore, to use and update the brand, past mistakes and winners on this computer. Off by default, so a server
                with many users never mixes them up. Give each user their own path.
    max_redos:  re-dos allowed for each piece of work before it is released with its problems listed.
    on_event:   function(name, details), called as work moves along.
    """

    def __init__(self, ask: Ask, *, critic: Ask | None = None, eyes: Ask | None = None, render: Callable[[str, dict], str] | None = None,
                 memory: CreatorMemoryStore | None = None, pass_score: float | None = None, max_redos: int = rejection_loop.MAX_REDOS, on_event: Callable[[str, dict], Any] | None = None):
        self.ask, self.critic, self.eyes, self.render = ask, critic or ask, eyes or ask, render
        self.max_redos, self.memory = max_redos, memory
        self.pass_score = rejection_loop.pass_score() if pass_score is None else pass_score
        self.on_event = on_event or (lambda name, details: None)

    # ------------------------------------------------------------ ready-made models

    @classmethod
    def claude(cls, model: str = "claude-opus-5-6", *, critic_model: str | None = None, api_key: str | None = None, **options) -> "Studio":
        key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise StudioError("Set ANTHROPIC_API_KEY, or pass api_key.")
        return cls._from_call(rejection_loop.call_anthropic, model, critic_model, key, options)

    @classmethod
    def openai(cls, model: str, *, critic_model: str | None = None, api_key: str | None = None,
               base_url: str = "https://api.openai.com/v1", **options) -> "Studio":
        key = api_key or os.environ.get("OPENAI_API_KEY")
        if not key:
            raise StudioError("Set OPENAI_API_KEY, or pass api_key.")
        return cls._from_call(rejection_loop.call_openai, model, critic_model, key, options, base_url)

    @classmethod
    def local(cls, model: str, *, critic_model: str | None = None, base_url: str = "http://localhost:11434/v1", **options) -> "Studio":
        """Ollama by default. LM Studio, llama.cpp and vLLM work with their own base_url."""
        return cls._from_call(rejection_loop.call_openai, model, critic_model, "local", options, base_url)

    @classmethod
    def _from_call(cls, call, model, critic_model, key, options, *base) -> "Studio":
        def using(name):
            return lambda system, prompt, images: call(system, prompt, images, name, key, *base)
        options.setdefault("critic", using(critic_model or model))
        return cls(using(model), **options)

    # ------------------------------------------------------------------- the loop

    def run(self, message: str, *, media: list[str] | None = None, topics: list[str] | None = None) -> Result:
        """Answer one message. topics forces a rulebook when detection would miss it."""
        state = self.open(message, media, topics)
        if state is None:
            return Result(text=self._call(self.ask, "", message, media or []))
        state.update(self.direct(state))
        state.update(self.plan(state))
        while True:
            state.update(self.build(state))
            state.update(self.judge(state))
            if self.next_step(state) == "done":
                return self.result(state)

    def graph(self):
        """The same agents as a compiled LangGraph graph. Call graph.invoke({"message": "..."}) and read ["result"]."""
        try:
            from langgraph.graph import END, START, StateGraph
        except ImportError:
            raise StudioError("LangGraph is not installed. Run: pip install langgraph") from None
        from typing import TypedDict

        class Flow(TypedDict, total=False):
            message: str
            media: list
            topics: list
            job: dict
            blueprint: dict
            index: int
            drafts: list
            attempts: list
            feedback: str
            patch: Any
            draft: dict
            parts: dict
            result: Any

        def read(state):
            opened = self.open(state["message"], state.get("media"), state.get("topics"))
            if opened is None:
                return {"result": Result(text=self._call(self.ask, "", state["message"], state.get("media") or []))}
            return opened

        flow = StateGraph(Flow)
        flow.add_node("read", read)
        flow.add_node("director", self.direct)
        flow.add_node("planner", self.plan)
        flow.add_node("builder", self.build)
        flow.add_node("critic", self.judge)
        flow.add_node("finish", lambda state: {"result": self.result(state)})
        flow.add_edge(START, "read")
        flow.add_conditional_edges("read", lambda s: "answered" if s.get("result") else "plan", {"answered": END, "plan": "director"})
        flow.add_edge("director", "planner")
        flow.add_edge("planner", "builder")
        flow.add_edge("builder", "critic")
        flow.add_conditional_edges("critic", self.next_step, {"build": "builder", "done": "finish"})
        flow.add_edge("finish", END)
        # Three pieces of work, each with every re-do, is the longest honest run.
        return flow.compile().with_config(recursion_limit=len(ORDER) * 2 * (self.max_redos + 1) + 10)

    # ------------------------------------------------------------- steps, as state updates

    def open(self, message: str, media: list[str] | None, topics: list[str] | None) -> dict | None:
        unknown = set(topics or []) - set(ORDER)
        if unknown:
            raise StudioError(f"Unknown topics: {', '.join(sorted(unknown))}. Use {', '.join(ORDER)}.")
        found = topics or interceptor.find_topics(message)
        if not found:
            return None
        media = [str(m) for m in media or []]
        for file in media:
            if not Path(file).is_file():
                raise StudioError(f"There is no file at {file}.")
        self._need_render(found)
        job = interceptor.new_job(message, media, list(found))
        self.on_event("job", {"topics": job["topics"]})
        return {"job": job, "index": 0, "drafts": [], "attempts": [], "feedback": "", "patch": None, "parts": {}}

    def direct(self, state: dict) -> dict:
        """The direction room: three different ideas, each pictured second by second. Someone else picks one."""
        job = state["job"]
        if not interceptor.needs_direction(job):
            return {"job": job}
        brief = interceptor.full_brief(job, submit="answer with it as one JSON object", then="A separate director chooses between them and never learns which one you prefer.", memory=self.memory, form="directions")
        brief += f"\n\n<USER_MESSAGE>\n{job['message']}\n</USER_MESSAGE>"
        problems, last, refused = [], "", ""
        rounds = tries = 0
        while tries < MAX_PLANS + direction_gate.MAX_ROUNDS - 1:
            tries += 1
            ask = brief + (f"\n\nThe director refused your last set: {refused} Bring three new ideas, not repairs." if refused else "")
            if problems:
                ask += f"\n\n<YOUR_LAST_ANSWER>\n{last}\n</YOUR_LAST_ANSWER>\nIt can't go to the director yet. Fix these and answer with the whole form:\n- " + "\n- ".join(problems)
            last = self._call(self.ask, THINKER, ask, [])
            try:
                data = _json_from(last)
            except ValueError as err:
                problems = [f"The answer was not valid JSON: {err}"]
                continue
            problems = direction_gate.check(data, job["topics"])
            if problems:
                self.on_event("directions", {"ready": False, "attempt": tries, "problems": problems})
                continue
            rounds += 1
            taste = self.memory.taste({n for n, t in interceptor.DOMAINS.items() if t in job["topics"]}) if self.memory else []
            packet, letters = direction_gate.packet([job["message"]], None, data, taste, job["topics"], f"{job['id']}:{rounds}")
            choice = self._choice(packet, letters, rounds >= direction_gate.MAX_ROUNDS)
            if choice["refused"]:
                refused = choice["missing"] or "none of them would hold anyone."
                self.on_event("directions", {"ready": True, "chosen": None, "missing": refused})
                continue
            pick = direction_gate.chosen(data, choice, {"by": "critic", "model": "yours", "call": f"round {rounds}"})
            self.on_event("directions", {"ready": True, "chosen": pick["direction"]["name"], "because": pick["because"], "instead_of": [o["name"] for o in pick["others"]]})
            return {"job": {**job, "direction": pick}}
        raise StudioError("No usable set of ideas came out. Last problems:\n- " + "\n- ".join(problems or [refused]))

    def _choice(self, packet: str, letters: dict, last: bool) -> dict:
        for _ in range(3):
            try:
                return direction_gate.read_choice(self._call(self.critic, direction_gate.DIRECTOR.read_text(encoding="utf-8"), packet, []), letters, last)
            except (ValueError, TypeError):
                continue
        raise StudioError("The director did not give a usable choice in 3 tries.")

    def retention(self, piece: str, curve=None, *, graph_image: str | None = None, graph_recording: str | None = None, video: str | None = None, transcript: str | None = None, seconds: float | None = None,
                  views: int | None = None, what_changed: str = "", folder: str | None = None) -> dict:
        """After publishing: find where viewers leave, look at those seconds, and name the cause and the fix. Send each new version under the same name.

        curve is a list of (second, percent), or the path of a YouTube Studio export. folder keeps the rounds, one folder per user.
        """
        def ask(system, prompt, images):
            return self._call(self.eyes, system, prompt, images), {"by": "eyes", "model": "yours"}
        try:
            result, pictures = retention_doctor.treat(piece, curve, graph_image, graph_recording, video, transcript, seconds, views, what_changed, ask=ask, log=retention_doctor.RetentionLog(folder) if folder else None, memory=self.memory)
        except (ValueError, RuntimeError) as err:
            raise StudioError(str(err)) from None
        return {**result, "pictures": pictures, "text": retention_doctor.spoken(result)}

    def new_shots(self, video: str, *, piece: str | None = None, moments: list[dict] | None = None, original_prompt: str = "", out: str = "repair", folder: str | None = None) -> dict:
        """Start picture, end picture and prompt for each weak moment, and one prompt for the whole video. piece takes the moments that retention() found."""
        def ask(system, prompt, images):
            return self._call(self.eyes, system, prompt, images), {}
        try:
            chosen = moments or shot_surgery.moments_of(piece or "", retention_doctor.RetentionLog(folder) if folder else None)
            result, pictures = shot_surgery.prepare(video, chosen, out, original_prompt, ask)
        except (ValueError, RuntimeError) as err:
            raise StudioError(str(err)) from None
        return {**result, "pictures": pictures, "text": shot_surgery.kit_text(result)}

    @staticmethod
    def put_in(video: str, edits: list[dict], *, sound: str = "keep", out: str | None = None) -> dict:
        """Put new shots into the original, or cut stretches out (an edit without a clip). The original voice runs on unless sound='new'."""
        try:
            result, pictures = shot_surgery.join(video, edits, out, sound)
        except (ValueError, RuntimeError) as err:
            raise StudioError(str(err)) from None
        return {**result, "pictures": pictures, "text": shot_surgery.join_text(result)}

    def plan(self, state: dict) -> dict:
        """Agent A. Its blueprint has to pass the same gate as in the MCP server."""
        job = state["job"]
        prompt = interceptor.full_brief(job, submit="answer with it as one JSON object",
                                        then="Your blueprint is checked automatically. List anything you had to guess in subtext.assumptions.", memory=self.memory)
        prompt += f"\n\n<USER_MESSAGE>\n{job['message']}\n</USER_MESSAGE>"
        images = [m for m in job["media"] if interceptor.media_kind(m) == "image" and Path(m).suffix.lower() in {".png", ".jpg", ".jpeg"}]
        problems: list[str] = []
        last = ""
        for attempt in range(1, MAX_PLANS + 1):
            ask = prompt
            if problems:
                ask += f"\n\n<YOUR_LAST_BLUEPRINT>\n{last}\n</YOUR_LAST_BLUEPRINT>\nIt was not approved. Fix these and answer with the whole blueprint:\n- " + "\n- ".join(problems)
            last = self._call(self.ask, PLANNER, ask, images)
            try:
                blueprint = _json_from(last)
            except ValueError as err:
                problems = [f"The answer was not valid JSON: {err}"]
            else:
                try:
                    why_gate.enforce(blueprint, job)
                except why_gate.WhyGateError as err:
                    problems = err.problems
                else:
                    off_course = direction_gate.strays(blueprint, job["direction"]) if job.get("direction") else None
                    problems = [off_course] if off_course else []
                if not problems:
                    self._need_render(blueprint["topics"])
                    self.on_event("blueprint", {"approved": True, "attempt": attempt})
                    return {"blueprint": blueprint}
            self.on_event("blueprint", {"approved": False, "attempt": attempt, "problems": problems})
        raise StudioError(f"The planner could not write an acceptable blueprint in {MAX_PLANS} tries. Last problems:\n- " + "\n- ".join(problems))

    def build(self, state: dict) -> dict:
        """Agent B. Sees the blueprint, the rulebook and the critic's last notes."""
        topic, blueprint = self._topic(state), state["blueprint"]
        related = [t for t in blueprint["topics"] if t == topic or t in self._partners(topic, blueprint["topics"])]
        vault = "\n\n".join(interceptor.vault_text(t) for t in related)
        parts = [f"<USER_MESSAGE>\n{state['job']['message']}\n</USER_MESSAGE>", f"<BLUEPRINT>\n{json.dumps(blueprint, ensure_ascii=False)}\n</BLUEPRINT>",
                 f"<VETERAN_VAULT>\n{vault}\n</VETERAN_VAULT>"]
        for name, part in state["parts"].items():
            parts.append(f"<FINISHED topic=\"{name}\">\n{part.text}\n</FINISHED>")
        if state["feedback"]:
            parts.append(f"<YOUR_LAST_DRAFT>\n{state['drafts'][-1]['text']}\n</YOUR_LAST_DRAFT>\n<REJECTED_BECAUSE>\n{state['feedback']}\n</REJECTED_BECAUSE>\n"
                         "Fix the cause of each problem, keep what worked, and answer with the whole new version.")
            if state["patch"]:
                parts.append(f"SURGICAL PATCH: only the actions with step_id {state['patch']['flagged']} may change. Copy everything else exactly as it was.")
        parts.append(OUTPUTS[topic])
        draft = {"text": _clean(self._call(self.ask, BUILDER, "\n\n".join(parts), [])), "path": None, "error": None}
        if topic in TEXTS and state["patch"]:
            old = state["patch"]["parts"]
            new = {f"paragraph:{i}": p for i, p in enumerate(self._paragraphs(topic, draft["text"]), 1)}
            if len(old) == len(new):  # put the locked paragraphs back word for word, whatever the model did to them
                draft["text"] = "\n\n".join(surgical_patch.splice_paragraphs(old, new, state["patch"]["actions"], state["patch"]["flagged"]).values())
        if topic == "full_stack_product":
            file = Path(tempfile.mkdtemp(prefix="studio_page_")) / "index.html"
            file.write_text(draft["text"], encoding="utf-8")
            draft["path"] = str(file)
        if topic in RENDERED:
            try:
                draft["path"] = str(self.render(draft["text"], blueprint))
            except StudioError:
                raise
            except Exception as err:  # a crash in the made thing is a reason to redo it
                draft["error"] = f"It could not be rendered: {str(err)[-1500:]}"
        self.on_event("draft", {"topic": topic, "number": len(state["drafts"]) + 1, "path": draft["path"]})
        return {"draft": draft, "drafts": [*state["drafts"], draft]}

    def judge(self, state: dict) -> dict:
        """The sandbox measures and compares with the plan. Then the eyes look. Then Agent C judges, cold."""
        topic, draft, job, blueprint = self._topic(state), state["draft"], state["job"], state["blueprint"]
        report = self._measure(topic, draft, job, blueprint)
        patch = state["patch"]
        if patch and report.get("parts"):
            report["hard_fails"] += [f"SURGICAL LOCK: {p}" for p in surgical_patch.broken_locks(patch["parts"], report["parts"], patch["actions"], patch["flagged"])]
        measured = bool(report["hard_fails"])
        verdict = rejection_loop.measured_rejection(report)
        if verdict is None and report["images"]:
            seen = self._look(report)
            self.on_event("look", {"topic": topic, "problems": [f"{f['where']}: {f['evidence']}" for f in seen]})
            verdict = rejection_loop.rejection(seen) if seen else None
        if verdict is None:
            packet = rejection_loop.cold_packet([job["message"]], blueprint, report, draft["text"] if topic in TEXTS else None)
            verdict = self._verdict(packet, report["images"])
        attempts = [*state["attempts"]]
        outcome = rejection_loop.decide(attempts, verdict, self.max_redos)
        problems = [f"{f.get('where', '')}: {f['problem']}" + (f". {f['evidence']}" if f.get("evidence") and f["evidence"] != "measured by the sandbox" else "")
                    + (f" Fix: {f['fix']}" if f.get("fix") else "") for f in verdict["failures"]]
        self.on_event("verdict", {"topic": topic, "action": outcome["action"], "score": verdict.get("score"), "scores": verdict["scores"], "problems": problems})
        if not measured and not verdict["passed"]:
            if self.memory:
                name = next(n for n, t in interceptor.DOMAINS.items() if t == topic)
                for f in [f for f in verdict["failures"] if str(f.get("severity", "major")).lower() != "minor"][:3]:
                    self.memory.log_critic_rejection(name, f"{f['problem']}. {f.get('evidence', '')}")
            flagged = surgical_patch.flagged_steps(verdict["failures"], blueprint["actions"])
            patch = {"flagged": flagged, "parts": report.get("parts", {}), "actions": blueprint["actions"]} if flagged else None
        if outcome["action"] == "redo":
            keep = f"\nKeep this: {verdict['strongest_moment']}" if verdict["strongest_moment"] else ""
            return {"attempts": attempts, "feedback": "\n".join(problems) + keep, "patch": patch}

        best = outcome.get("best_attempt", len(attempts)) - 1
        chosen, judged = state["drafts"][best], attempts[best]
        part = Result(text=chosen["text"], path=chosen["path"], passed=outcome["action"] == "pass", used_studio=True, redos=outcome["redo"],
                      score=judged.get("score"), scores=judged["scores"], problems=[f"{f.get('where', '')}: {f['problem']}" for f in judged["failures"]], blueprint=blueprint)
        return {"parts": {**state["parts"], topic: part}, "index": state["index"] + 1, "drafts": [], "attempts": [], "feedback": "", "patch": None}

    def next_step(self, state: dict) -> str:
        return "build" if state["index"] < len(self._topics(state)) else "done"

    def result(self, state: dict) -> Result:
        parts = state["parts"]
        last = list(parts.values())[-1]
        whole = Result(text=last.text if len(parts) == 1 else "\n\n".join(f"## {name}\n\n{part.text}" for name, part in parts.items()),
                       path=next((p.path for p in reversed(list(parts.values())) if p.path), None), passed=all(p.passed for p in parts.values()),
                       used_studio=True, problems=[x for p in parts.values() for x in p.problems], redos=sum(p.redos for p in parts.values()),
                       score=min((p.score for p in parts.values() if p.score is not None), default=None), scores=last.scores, assumptions=state["blueprint"]["subtext"].get("assumptions", []), blueprint=state["blueprint"], direction=state["job"].get("direction"),
                       parts=parts if len(parts) > 1 else {})
        self.on_event("done", {"passed": whole.passed, "redos": whole.redos})
        return whole

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _topics(state: dict) -> list[str]:
        """The pieces of work to deliver. One piece can serve two topics: an ad script is one text, and a video ad is one video."""
        topics = set(state["blueprint"]["topics"])
        if topics & {"viral_script", "video_editing", "motion_graphics", "full_stack_product"}:
            topics.discard("marketing_persuasion")
        if "video_editing" in topics:
            topics.discard("motion_graphics")
        return [t for t in ORDER if t in topics]

    @staticmethod
    def _partners(topic: str, topics: list[str]) -> set[str]:
        """Topics that are delivered together with this one."""
        partners = {"video_editing": {"motion_graphics", "marketing_persuasion"}, "motion_graphics": {"marketing_persuasion"}, "viral_script": {"marketing_persuasion"},
                    "full_stack_product": {"marketing_persuasion"}}
        return partners.get(topic, set())

    @staticmethod
    def _paragraphs(topic: str, text: str) -> list[str]:
        from layer4_sandboxes import copy_read_check, script_read_aloud
        return script_read_aloud.strip_directions(text) if topic == "viral_script" else copy_read_check.split_paragraphs(text)

    def _topic(self, state: dict) -> str:
        return self._topics(state)[state["index"]]

    def _need_render(self, topics) -> None:
        if self.render is None and set(topics) & RENDERED:
            raise StudioError("This message needs 3D, video or motion work, so the studio has to see a real file. Pass render=, a function that turns the "
                              "draft into a .blend or video file. For Blender you can use anti_slop_os.render_in_blender.")

    @staticmethod
    def _call(ask: Ask, system: str, prompt: str, images: list) -> str:
        try:
            answer = ask(system, prompt, images)
        except rejection_loop.CriticError as err:
            raise StudioError(str(err)) from None
        if not isinstance(answer, str) or not answer.strip():
            raise StudioError("The model returned an empty answer.")
        return answer

    def _measure(self, topic: str, draft: dict, job: dict, blueprint: dict) -> dict:
        if draft["error"]:
            return {"kind": topic, "hard_fails": [draft["error"]], "warnings": [], "images": []}
        path = Path(draft["path"]) if draft["path"] else None
        try:
            return interceptor.run_sandbox({**job, "blueprint": blueprint}, path, None if path else draft["text"], None, None, self.memory)[0]
        except RuntimeError as err:  # ffmpeg or Blender is missing, so nothing can be verified
            raise StudioError(str(err)) from None
        except (ValueError, OSError) as err:
            return {"kind": topic, "hard_fails": [str(err)], "warnings": [], "images": []}

    def _look(self, report: dict) -> list[dict]:
        prompt, extra = loopback.build_prompt(report), ""
        for _ in range(3):
            answer = self._call(self.eyes, loopback.SYSTEM, prompt + extra, report["images"])
            try:
                return loopback.failures(answer, loopback.kind_of(report), report.get("departures", ()))
            except loopback.LoopbackError as err:
                extra = f"\n\nAnswer all questions. An earlier answer was refused: {err}"
        raise StudioError("The vision model did not answer the questions in 3 tries. Pass eyes= with a model that can see images.")

    def _verdict(self, packet: str, images: list[str]) -> dict:
        persona = rejection_loop.persona(self.pass_score)
        for _ in range(3):  # each try is the same cold question, never a continued chat
            try:
                return rejection_loop.parse_verdict(self._call(self.critic, persona, packet, images), self.pass_score)
            except rejection_loop.CriticError:
                continue
        raise StudioError("The critic did not give a usable verdict in 3 tries.")
