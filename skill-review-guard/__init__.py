"""Opt selected review models out of automatic skill maintenance."""
import logging


def register(ctx):
    def guard(*, model="", **_):
        excluded = ctx.get_config("excluded_models", [])
        if not isinstance(excluded, list):
            logging.getLogger(__name__).warning("excluded_models must be a list of model IDs")
            return None
        # Compare whole IDs, never substrings. A bare name also covers routed IDs.
        full = (model or "").strip().casefold()
        names = {full, full.rsplit("/", 1)[-1]} - {""}
        if any(isinstance(item, str) and item.strip().casefold() in names for item in excluded):
            return {"action": "skip_skills"}
        return None

    ctx.register_hook("pre_background_review", guard)
