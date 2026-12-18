"""ACE Music V1 Flash: the engine new songs and new versions are made with.

``scripts/flash_api_server.py`` runs the pinned Flash release on MLX behind the same task
API and private key as the ACE server, and a generation run starts it on demand
(:mod:`.ace_runtime`). Flash renders whole songs only; range edits and covers of a Flash
version run on ACE-Step XL turbo (:mod:`.engines`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .ace_adapter import AceServerError, AceStepClient

ENGINE = "ace-music-flash"
MODEL = "ace-music-v1-flash"
BASE_URL = "http://127.0.0.1:18003"
SERVICE = "ACE Music Flash API"
MAX_DURATION_SECONDS = 600
CAPABILITIES = {"text2music": True, "cover": False, "repaint": False, "referenceAudio": False}
# The evaluated recipe runs 15 AB3 steps; the server refuses any other count.
INFERENCE_STEPS = 15
# Flash cuts its prompt ("# Caption ... # Lyric ...") at this many characters.
MAX_PROMPT_CHARACTERS = 4096
# An instrumental's plan language; left open, the plan sometimes writes "unknown".
INSTRUMENTAL_LANGUAGE = "zxx"
SOURCE_FIELDS = {"source_audio", "reference_audio", "reference_audio_path", "ref_audio", "src_audio", "coverSource",
                 "repainting_start", "repainting_end", "audio_cover_strength"}


def prompt_characters(prompt: str, lyrics: str) -> int:
    """Length of the prompt Flash builds from a caption and lyrics, before its cut."""

    normalized = lyrics.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    normalized = "\n".join(line.strip() for line in normalized.splitlines())
    return len(f"# Caption\n{prompt.lstrip(chr(0xFEFF)).strip()}\n\n# Lyric\n{normalized}\n")


def require_prompt_fits(prompt: str, lyrics: str) -> None:
    if prompt_characters(prompt, lyrics) > MAX_PROMPT_CHARACTERS:
        raise ValueError(f"the style and lyrics must fit {MAX_PROMPT_CHARACTERS} characters together for Flash; "
                         "shorten the lyrics or the style")


class FlashClient(AceStepClient):
    api_label = "Flash"

    def __init__(self, base_url: str = BASE_URL, **options: Any):
        super().__init__(base_url, **options)

    def health(self) -> dict[str, Any]:
        response = self._json("GET", "/health")
        data = response.get("data")
        if not isinstance(data, dict) or data.get("status") not in ("ok", "error") or data.get("engine") != ENGINE:
            raise AceServerError(f"not a Flash API response: {response!r}")
        return data

    def submit(self, request: dict[str, Any], source_audio: Path | None = None) -> str:
        if source_audio is not None or request.get("task_type") != "text2music" or SOURCE_FIELDS.intersection(request):
            raise ValueError("Flash makes whole songs only; range edits and covers run on ACE-Step")
        return super().submit(request)

    def create_sample(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        raise ValueError("Flash has no lyric-draft endpoint; use the local draft rules or the assistant")
