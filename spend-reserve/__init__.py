"""spend-reserve (Labs): an opt-in local spend allowance with reserves for named scheduled jobs.

The implementation lives in ``reserve.py``; it is imported when the plugin is enabled, never at
discovery time.
"""

from __future__ import annotations


def register(ctx) -> None:
    from .reserve import register as _register

    _register(ctx)
