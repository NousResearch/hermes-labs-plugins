"""output-ceiling: a per-call output-token ceiling and optional per-turn output budget for Hermes.

The implementation lives in ``guard.py``; it is imported when the plugin is enabled, never at
discovery time.
"""

from __future__ import annotations


def register(ctx) -> None:
    from .guard import register as _register

    _register(ctx)
