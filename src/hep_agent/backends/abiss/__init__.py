"""ABISS thin adapter backend (the ONLY package permitted to interact with ABISS internals)."""
from __future__ import annotations

from ..base import register_backend
from .backend import AbissBackend

register_backend("abiss", AbissBackend, default=True)

__all__ = ["AbissBackend"]
