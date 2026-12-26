"""Anti-Slop Studio OS as a wrapper around any AI model.

    from anti_slop_os import Studio
    studio = Studio.claude()
    print(studio.run("Write a 30-second TikTok script about my landlord").text)
"""
from .studio import Result, Studio, StudioError
from .renderers import render_in_blender

__all__ = ["Studio", "Result", "StudioError", "render_in_blender"]
__version__ = "1.0.0"
