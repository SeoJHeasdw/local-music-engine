"""Which engines exist, and which one a request gets when it names none.

ACE Music V1 Flash makes new songs and new versions: the app and the CLI default. Flash
has no range edit or cover, so those run on ACE-Step 1.5 XL turbo, also for a version
Flash made; songs made with XL before the switch keep XL for every edit. Music 3 stays
selectable by name; its model and runtime are not installed until
``scripts/bootstrap_music3.sh`` restores them.
"""

from __future__ import annotations

from .flash import (BASE_URL as FLASH_BASE_URL, CAPABILITIES as FLASH_CAPABILITIES, ENGINE as FLASH_ENGINE,
                    MODEL as FLASH_MODEL)
from .music3 import BASE_URL as MUSIC3_BASE_URL, ENGINE as MUSIC3_ENGINE, MODEL as MUSIC3_MODEL

ACE_ENGINE = "ace-step"
ACE_BASE_URL = "http://127.0.0.1:18001"
# scripts/start_ace_api.sh loads this DiT unless told otherwise; a request for any
# other one is refused rather than silently served by the loaded checkpoint.
ACE_DIT_MODEL = "acestep-v15-xl-turbo"
ACE_CAPABILITIES = {"text2music": True, "cover": True, "repaint": True, "referenceAudio": False}

ENGINES = (FLASH_ENGINE, ACE_ENGINE, MUSIC3_ENGINE)
DEFAULT_ENGINE = FLASH_ENGINE
# Range edits and covers, whichever engine made the version.
EDIT_ENGINE = ACE_ENGINE
# Longest song the CLI and the app request, whichever engine runs.
MAX_DURATION_SECONDS = 300

_ENDPOINTS = {FLASH_ENGINE: (FLASH_BASE_URL, FLASH_MODEL), ACE_ENGINE: (ACE_BASE_URL, ACE_DIT_MODEL),
              MUSIC3_ENGINE: (MUSIC3_BASE_URL, MUSIC3_MODEL)}


def engine_endpoint(engine: str, base_url: str | None = None, model: str | None = None) -> tuple[str, str]:
    """The server address and model a request uses when the caller names neither."""

    if engine not in ENGINES:
        raise ValueError("unknown music engine")
    default_url, default_model = _ENDPOINTS[engine]
    return base_url or default_url, model or default_model


def engine_of(payload: dict) -> str:
    """The engine a frozen request was made for. ACE requests predate the field."""

    return payload.get("engine") or ACE_ENGINE


def edit_model(original: dict) -> str:
    """The ACE DiT that edits a version: its own ACE model, else XL (a Flash or Music 3 version)."""

    model = original.get("model")
    return model if isinstance(model, str) and model.startswith("acestep-") else ACE_DIT_MODEL
