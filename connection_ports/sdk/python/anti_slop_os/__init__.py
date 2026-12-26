"""Anti-Slop Studio OS as a wrapper around any AI model.

    from anti_slop_os import Studio
    studio = Studio.claude()
    print(studio.run("Write a 30-second TikTok script about my landlord").text)
"""
from ._engine import CreatorMemoryStore, why_gate
from .studio import Result, Studio, StudioError
from .renderers import render_in_blender

WhyGateError = why_gate.WhyGateError

__all__ = ["Studio", "Result", "StudioError", "WhyGateError", "CreatorMemoryStore", "render_in_blender"]
__version__ = "2.1.0"
