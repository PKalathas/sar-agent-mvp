"""
Photo Analysis Agent Package

A modular photo analysis agent for search and rescue operations.
Uses YOLOv8 for object detection and computer vision for color analysis.
"""

from importlib import import_module

# Load exports on demand so `python -m agents.photo_analysis.main` can start
# without importing the entry point twice or requiring optional helpers.
_EXPORT_MODULES = {
    "main": "main",
    "ImageAnalyzer": "image_analyzer",
    "ColorAnalyzer": "color_analyzer",
    "SARAssessor": "sar_assessor",
    "OutputFormatter": "output_formatter",
    "RedisClient": "redis_client",
    "FaceRecognizer": "face_recognition",
}


def __getattr__(name):
    if name not in _EXPORT_MODULES:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(f".{_EXPORT_MODULES[name]}", __name__), name)
    globals()[name] = value
    return value

__version__ = "1.0.0"
__author__ = "SAR Agent Team"

__all__ = [
    "main",
    "ImageAnalyzer", 
    "ColorAnalyzer",
    "SARAssessor",
    "OutputFormatter",
    "RedisClient",
    "FaceRecognizer"
]
