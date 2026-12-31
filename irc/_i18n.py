"""The QUIT reasons other people in the channel see, in every language Hermes core shipped them in.

Core carried these texts in its bundled ``locales/*.yaml`` until IRC left core; the plugin keeps the same text and
the same language choice (``HERMES_LANGUAGE`` from the profile's secrets, else ``display.language`` from its
config.yaml, else English) without importing core's private i18n module.
"""

from __future__ import annotations

import logging

from gateway.platforms._shared import get_scoped_secret

logger = logging.getLogger(__name__)

_MESSAGES: dict[str, dict[str, str]] = {
    'en': {
        'quit_message': "Hermes Agent shutting down",
        'standalone_quit': "delivered",
    },
    'af': {
        'quit_message': "Hermes Agent skakel af",
        'standalone_quit': "afgelewer",
    },
    'ar': {
        'quit_message': "جارٍ إيقاف تشغيل Hermes Agent",
        'standalone_quit': "تم التسليم",
    },
    'de': {
        'quit_message': "Hermes Agent wird heruntergefahren",
        'standalone_quit': "zugestellt",
    },
    'es': {
        'quit_message': "Hermes Agent se está apagando",
        'standalone_quit': "entregado",
    },
    'fr': {
        'quit_message': "Hermes Agent s'arrête",
        'standalone_quit': "livré",
    },
    'ga': {
        'quit_message': "Hermes Agent ag múchadh",
        'standalone_quit': "seachadta",
    },
    'hu': {
        'quit_message': "Hermes Agent leáll",
        'standalone_quit': "kézbesítve",
    },
    'it': {
        'quit_message': "Hermes Agent in arresto",
        'standalone_quit': "consegnato",
    },
    'ja': {
        'quit_message': "Hermes Agent をシャットダウンしています",
        'standalone_quit': "配信済み",
    },
    'ko': {
        'quit_message': "Hermes Agent를 종료하는 중",
        'standalone_quit': "전송됨",
    },
    'pt': {
        'quit_message': "Hermes Agent encerrando",
        'standalone_quit': "entregue",
    },
    'ru': {
        'quit_message': "Hermes Agent завершает работу",
        'standalone_quit': "доставлено",
    },
    'tr': {
        'quit_message': "Hermes Agent kapatılıyor",
        'standalone_quit': "teslim edildi",
    },
    'uk': {
        'quit_message': "Hermes Agent завершує роботу",
        'standalone_quit': "доставлено",
    },
    'zh': {
        'quit_message': "Hermes Agent 正在关闭",
        'standalone_quit': "已送达",
    },
    'zh-hant': {
        'quit_message': "Hermes Agent 正在關閉",
        'standalone_quit': "已傳送",
    },
}

# Spellings core's language picker accepted for these packs (``agent.i18n._LANGUAGE_ALIASES``).
_ALIASES = {
    "chinese": "zh", "mandarin": "zh", "zh-cn": "zh", "zh-hans": "zh", "zh-sg": "zh",
    "traditional-chinese": "zh-hant", "traditional_chinese": "zh-hant",
    "zh-tw": "zh-hant", "zh-hk": "zh-hant", "zh-mo": "zh-hant",
}


def _language_setting() -> str:
    if value := get_scoped_secret("HERMES_LANGUAGE"):
        return str(value)
    try:
        from hermes_cli.config import load_config_readonly
        return str((load_config_readonly().get("display") or {}).get("language") or "")
    except Exception:  # an unreadable config.yaml must never break a reply; core's t() degrades the same way
        logger.debug("Could not read display.language", exc_info=True)
        return ""


def language() -> str:
    """The active profile's language id among the ones this module carries, else ``en``."""
    key = _language_setting().strip().lower().replace("_", "-")
    key = _ALIASES.get(key, key)
    if key in _MESSAGES:
        return key
    base = key.split("-", 1)[0]
    return base if base in _MESSAGES else "en"


def t(key: str) -> str:
    """``key`` in the active profile's language."""
    return _MESSAGES[language()][key]
