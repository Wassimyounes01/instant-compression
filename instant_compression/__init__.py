"""Reversible log compression and background preparation for tool messages."""

from .instant import InstantCompressor, View, expand_text, fold_text

__all__ = ["InstantCompressor", "View", "expand_text", "fold_text"]
__version__ = "1.0.0"
