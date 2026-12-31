"""irc: IRC gateway platform for Hermes Agent (Hermes Labs plugin).

Formerly built into hermes-agent core (``plugins/platforms/irc``). Everything a migrated install relies on is
unchanged: platform name ``irc``, the ``IRC_*`` env vars and the ``platforms.irc`` config keys.

``register()`` does nothing on a core that still bundles IRC.
"""

from .register import register

__all__ = ["register"]
