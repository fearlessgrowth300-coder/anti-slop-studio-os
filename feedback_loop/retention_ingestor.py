"""The feedback loop: real results after launch become memory for the next job.

A result is a win when it passes both marks below, or when the user says it worked. Everything else becomes a lesson.
The marks are studio defaults, not platform rules. One result is a clue, not proof, so the numbers are kept with each entry.
"""
from __future__ import annotations

from layer0_creator_memory.memory_store import CreatorMemoryStore, tidy

HOLD_WIN = 72.0       # percent of people still watching after 3 seconds
VIEWED_WIN = 55.0     # average percent of the piece that was watched


class RetentionIngestor:
    def __init__(self, memory_store: CreatorMemoryStore):
        self.memory = memory_store

    def ingest_post_publish_data(self, domain: str, hook_text_or_mechanic: str, three_sec_hold_rate_pct: float | None = None,
                                 avg_percentage_viewed: float | None = None, sharp_dropoff_timestamps: list[str] | None = None,
                                 top_audience_feedback: list[str] | None = None, other_metrics: dict[str, float] | None = None,
                                 worked: bool | None = None) -> dict:
        """Save one published result.

        Emails, ads, websites and games have no retention curve. For those, pass other_metrics (such as {"click_rate_pct": 3.1}) and
        worked, which is the user's own judgement.
        """
        hook = tidy(hook_text_or_mechanic, 160)
        if not hook:
            raise ValueError("Say which hook, subject line or mechanic this result belongs to.")
        if three_sec_hold_rate_pct is not None and not 0 <= three_sec_hold_rate_pct <= 100:
            raise ValueError("three_sec_hold_rate_pct should be between 0 and 100.")
        if avg_percentage_viewed is not None and not 0 <= avg_percentage_viewed <= 1000:  # loops push short videos past 100
            raise ValueError("avg_percentage_viewed should be a percentage, such as 48.")
        measured = three_sec_hold_rate_pct is not None and avg_percentage_viewed is not None
        if worked is None and not measured:
            raise ValueError("Pass both retention numbers, or say whether it worked.")
        won = worked if worked is not None else (three_sec_hold_rate_pct >= HOLD_WIN and avg_percentage_viewed >= VIEWED_WIN)

        numbers = {k: v for k, v in {"hold_rate": three_sec_hold_rate_pct, "retention": avg_percentage_viewed, **(other_metrics or {})}.items() if v is not None}
        drops = [tidy(t, 20) for t in sharp_dropoff_timestamps or []][:5]
        voices = [tidy(t, 120) for t in top_audience_feedback or []][:3]
        if won:
            self.memory.log_winner({"domain": domain, "hook_or_mechanic": hook, "numbers": numbers, "audience_signal": voices})
        else:
            parts = [f"'{hook}' did not hold people ({', '.join(f'{k} {v:g}' for k, v in numbers.items()) or 'no numbers'})"]
            if drops:
                parts.append(f"sharp drops at {', '.join(drops)}")
            if voices:
                parts.append(f"audience said: {' / '.join(voices)}")
            self.memory.log_critic_rejection(domain, ". ".join(parts), source="audience")
        return {"status": "PROMOTED_TO_WINNING_PATTERNS" if won else "LOGGED_TO_AVOID_LIST", "saved_to": str(self.memory.path), "numbers": numbers}
