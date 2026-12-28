"""raft: Raft gateway platform for Hermes Agent (Hermes Labs plugin).

Formerly built into hermes-agent core (``plugins/platforms/raft``). Everything a migrated install relies on is
unchanged: platform name ``raft``, ``RAFT_PROFILE`` and the ``platforms.raft`` config keys.

``register()`` does nothing on a core that still bundles Raft.
"""

from .register import register

__all__ = ["register"]
