"""Anti-Slop Studio OS as a wrapper around any AI model.

    from anti_slop_os import Studio
    studio = Studio.claude()
    print(studio.run("Write a 30-second TikTok script about my landlord").text)
"""
from ._engine import CreatorMemoryStore, hook_judge, why_gate
from .studio import Result, Studio, StudioError
from .renderers import render_in_blender

WhyGateError = why_gate.WhyGateError
rank_opening_lines = hook_judge.rank

__all__ = ["Studio", "Result", "StudioError", "WhyGateError", "CreatorMemoryStore", "render_in_blender", "rank_opening_lines"]
__version__ = "3.2.0"
