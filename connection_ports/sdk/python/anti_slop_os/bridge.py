"""Lets the Node SDK use this engine. JSON lines on stdin and stdout, one request per process.

Node sends {"message", "media", "topics", "max_redos", "pass_score", "memory", "render"}, or {"retention": {...}}. This side then sends "ask", "render" and "event" lines, waits
for a {"id", "value"} or {"id", "error"} reply to the first two, and finishes with "result" or "error".
"""
from __future__ import annotations

import json
import sys
from dataclasses import asdict

from anti_slop_os import CreatorMemoryStore
from anti_slop_os.studio import Studio, StudioError


def main() -> int:
    sys.stdin.reconfigure(encoding="utf-8")
    channel = open(sys.stdout.fileno(), "w", encoding="utf-8", closefd=False)
    sys.stdout = sys.stderr  # a stray print must not break the channel
    count = 0

    def send(kind: str, **fields) -> None:
        channel.write(json.dumps({"type": kind, **fields}, ensure_ascii=False) + "\n")
        channel.flush()

    def request(kind: str, **fields):
        nonlocal count
        count += 1
        send(kind, id=count, **fields)
        line = sys.stdin.readline()
        if not line:
            raise SystemExit(1)
        reply = json.loads(line)
        if reply.get("error"):
            raise (StudioError if kind == "ask" else RuntimeError)(reply["error"])
        return reply["value"]

    def asker(role: str):
        return lambda system, prompt, images: request("ask", role=role, system=system, prompt=prompt, images=images)

    job = json.loads(sys.stdin.readline())
    try:
        studio = Studio(asker("maker"), critic=asker("critic"), eyes=asker("eyes"), max_redos=job.get("max_redos", 5), pass_score=job.get("pass_score"),
                        memory=CreatorMemoryStore(None if job["memory"] is True else job["memory"]) if job.get("memory") else None,
                        render=(lambda draft, blueprint: request("render", draft=draft, blueprint=blueprint)) if job.get("render") else None,
                        on_event=lambda name, details: send("event", name=name, details=details))
        if job.get("retention"):
            send("result", value=studio.retention(**job["retention"]))
            return 0
        send("result", value=asdict(studio.run(job["message"], media=job.get("media"), topics=job.get("topics"))))
        return 0
    except StudioError as err:
        send("error", message=str(err))
        return 1


if __name__ == "__main__":
    sys.exit(main())
