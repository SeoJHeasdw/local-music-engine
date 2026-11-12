"""How a version ends: by itself, or cut off because its length ran out.

A song is generated to a requested length and does not always finish inside it. Of the 33
versions saved since the app's defaults settled, three were still playing at full level
when the file ended or within its last half second (a 90 s neoclassical piece at its last
sample, two 120 s game themes 0.35 and 0.55 s before it). Most songs leave more slowly: 22
of the other 30 took 0.35–3.85 s from playing to silent, four stopped faster after a pause
or while already dying away, and four stopped at full level well before the end of the file.

The measure reads the version in 50 ms windows against the song's own usual level (the
75th percentile, so a quiet intro does not lower it). A window is *playing* within 12 dB of
that level and *silent* 40 dB under it. The ending is

- ``cut_off`` when the music stops within the file's last second, goes from playing to
  silent (or to the end of the file) within 0.25 s and had been playing for at least 90% of
  the two seconds before. If silence follows, it must also have been at full level (within
  6 dB) in its last half second, so a tail that was already dying away is not a cut; a
  file that ends while the music plays is one at any level;
- ``abrupt_stop`` when the music stops like that more than a second before the end of the
  file and silence follows. This is recorded and left alone: a song that stops on purpose
  looks the same, and one saved version ends on a pause and a last hit that a fade would
  bury;
- ``natural`` otherwise.

What is done about a cut-off ending is in :mod:`.mastering`: the listening copy fades out
over the last seconds of music. The version is not changed.
"""

from __future__ import annotations

import wave
from pathlib import Path
from typing import Any

import numpy as np

from .music_structure import _decode

ENDING_VERSION = 2
WINDOW_SECONDS = 0.05
USUAL_PERCENTILE = 75
PLAYING_DB = -12.0        # within this of the usual level the music is still playing
SILENT_DB = -40.0         # this far under it the sound has stopped
ABRUPT_SECONDS = 0.25     # the shortest ending that left by itself took 0.35 s
SUSTAIN_SECONDS = 2.0     # the stretch before the stop that must have been music
SUSTAIN_SHARE = 0.9       # a pause before a last hit is not a song that was cut
FULL_SECONDS = 0.5
FULL_DB = -6.0            # an ending already on its way down is not cut either
FILE_END_SECONDS = 1.0    # the music ran up to the end of the requested length
FADE_SECONDS = 4.0
FADE_SHARE = 0.25         # of the music, so a short clip is not mostly fade
FADE_CURVE = "hsin"
_CHUNK_SECONDS = 10.0


def _levels(path: Path) -> tuple[int, int, np.ndarray]:
    """Sample rate, frame count and the level (dB) of each whole 50 ms window over all channels."""

    with wave.open(str(path), "rb") as audio:
        if audio.getcomptype() != "NONE":
            raise ValueError(f"compressed WAV is unsupported: {path.name}")
        rate, channels, width, frames = audio.getframerate(), audio.getnchannels(), audio.getsampwidth(), audio.getnframes()
        size = max(1, int(round(rate * WINDOW_SECONDS)))
        per_chunk = max(1, int(_CHUNK_SECONDS / WINDOW_SECONDS)) * size
        powers = []
        remaining = frames - frames % size
        while remaining > 0:
            count = min(per_chunk, remaining)
            samples = _decode(audio.readframes(count), width, channels)
            powers.append(np.mean(np.square(samples.reshape(-1, size * channels)), axis=1))
            remaining -= count
    power = np.concatenate(powers) if powers else np.zeros(0)
    return rate, frames, 10 * np.log10(np.maximum(power, 1e-12))


def measure_ending(path: Path | str) -> dict[str, Any]:
    """Where the music stops and how: ``state`` is ``natural``, ``cut_off``, ``abrupt_stop`` or ``unknown``."""

    rate, frames, level = _levels(Path(path))
    window = max(1, int(round(rate * WINDOW_SECONDS)))
    duration = frames / rate
    result: dict[str, Any] = {"version": ENDING_VERSION, "state": "unknown", "durationSeconds": round(duration, 6)}
    sustain = int(round(SUSTAIN_SECONDS / WINDOW_SECONDS))
    if len(level) <= sustain:
        return result
    usual = float(np.percentile(level, USUAL_PERCENTILE))
    playing = level >= usual + PLAYING_DB
    if usual <= -100 or not playing.any():
        return result
    last = int(len(level) - 1 - np.argmax(playing[::-1]))
    silent = np.flatnonzero(level[last + 1:] < usual + SILENT_DB)
    playing_end = (last + 1) * window
    # The file can end a fraction of a window after the last whole one; that sliver is not read.
    sound_end = (last + 1 + int(silent[0])) * window if len(silent) else frames
    decay = (sound_end - playing_end) / rate
    before = playing[max(0, last + 1 - sustain):last + 1]
    share = float(before.mean()) if len(before) == sustain else 0.0
    final = level[max(0, last + 1 - int(round(FULL_SECONDS / WINDOW_SECONDS))):last + 1]
    final_level = float(10 * np.log10(np.mean(10 ** (final / 10)))) - usual
    runs_out = not len(silent)   # the file ends before the sound does
    stopped_short = decay <= ABRUPT_SECONDS and share >= SUSTAIN_SHARE and (runs_out or final_level >= FULL_DB)
    at_file_end = duration - playing_end / rate <= FILE_END_SECONDS
    result.update(state=("cut_off" if at_file_end else "abrupt_stop") if stopped_short else "natural",
                  usualLevelDb=round(usual, 2), playingEndSeconds=round(playing_end / rate, 6),
                  soundEndSeconds=round(sound_end / rate, 6), decaySeconds=round(decay, 6),
                  playingShareBefore=round(share, 3), finalLevelDb=round(final_level, 2), runsIntoFileEnd=runs_out)
    return result


def fade_plan(ending: dict[str, Any], sample_rate: int) -> dict[str, Any] | None:
    """The fade-out that ends where a cut-off song stops playing, in frames of the version."""

    if ending.get("state") != "cut_off":
        return None
    end = int(round(ending["playingEndSeconds"] * sample_rate))
    count = int(round(min(FADE_SECONDS, FADE_SHARE * ending["playingEndSeconds"]) * sample_rate))
    if count <= 0 or count > end:
        return None
    start = end - count
    return {"startFrame": start, "frames": count, "startSeconds": round(start / sample_rate, 6),
            "endSeconds": round(end / sample_rate, 6), "seconds": round(count / sample_rate, 6), "curve": FADE_CURVE}
