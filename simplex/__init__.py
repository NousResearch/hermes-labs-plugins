"""simplex: SimpleX Chat gateway platform for Hermes Agent (Hermes Labs plugin).

Formerly built into hermes-agent core (``plugins/platforms/simplex``). Everything a migrated install relies on is
unchanged: platform name ``simplex``, the ``SIMPLEX_*`` env vars and the ``platforms.simplex`` config keys.

``register()`` does nothing on a core that still bundles SimpleX Chat.
"""

from .register import register

__all__ = ["register"]
