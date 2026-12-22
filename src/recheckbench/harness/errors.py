"""Errors the harness reports to the command line."""

from __future__ import annotations

__all__ = ["HarnessError"]


class HarnessError(RuntimeError):
    """A run cannot start or cannot finish. The message says why."""
