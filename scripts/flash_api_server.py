"""Authenticated loopback-only ACE Music V1 Flash server on the pinned MLX runtime.

Run with Flash's own interpreter (`.runtime/ace-music-flash/.venv/bin/python`);
`scripts/start_flash_api.sh` does this. It speaks the part of ACE's task API that
`local_music_engine.flash.FlashClient` uses: `/health`, `/release_task`, `/query_result`
and `/v1/audio`, behind the same private bearer key as the ACE server. Only generation
JSON and opaque, completed audio identifiers cross this boundary.

The models run as Flash's own resident worker processes (`acemusic.pipeline.Pipeline`),
not through its Rust service, with the recipe the comparison was made with: 16-bit
weights, the AB3 sampler with 15 steps, no guidance, no ABC score, fixed streaming windows.

1. Plan. Flash's language model writes a plan (caption, BPM, key, metre, length, language)
before the music tokens. A tempo, key, metre and length the request gives are forced into
it; the caption is not (pinning it was worse in the BGM test). An instrumental is pinned to
the language `zxx`: left open, the plan sometimes wrote `unknown`.

2. Text length. Flash cuts its prompt (caption and lyrics with their headings) at 4096
characters without a word, so a request that does not fit is refused instead.

3. Output. Flash's decoder writes float PCM around +/-1. Isolated corrupt samples (above 32
or not finite) shorter than 100 ms per channel are bridged by linear interpolation, as
Flash's own player does (ACE-Music-V1-Flash#177: an 86 ms burst of 1e34 values silenced a
whole song); longer ones fail the take. The song is then written as 16-bit 48 kHz stereo
WAV with its peak at -1 dBFS, like ACE's files: the app's tempo measurement reads 16-bit,
and the app makes its own mastered listening copy. Flash's own -16 LUFS master is not used.

4. Idle shutdown. A server a generation run started (`MUSIC_ENGINE_ACE_STOP_WHEN_IDLE=1`,
see `local_music_engine/ace_runtime.py`) stops itself, and its model processes, once
nothing holds the machine's work lane. A server started by hand keeps running.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import math
import os
import queue
import re
import signal
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse
import uuid
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RUNTIME_ROOT = PROJECT_ROOT / ".runtime" / "flash-server"
MODEL_ROOT = PROJECT_ROOT / ".runtime" / "models" / "ace-music-v1-flash"
ENGINE = "ace-music-flash"
MODEL_ID = "ace-music-v1-flash"
MODEL_REVISION = "24af681c6be59f85cca8213a898de2e0b854ea04"
UPSTREAM_VERSION = "v0.3.2"
UPSTREAM_COMMIT = "9ceb015365da1b90dbeaab9e64f8e75ca6db1e83"
SERVICE = "ACE Music Flash API"
# The evaluated recipe (docs/DECISIONS.md): 16 DiT forward passes, no guidance.
RECIPE = {"bits": 16, "sampler": "ab3", "steps": 15, "cfgScale": 1, "fixedWindow": True, "streaming": True, "score": False}
MAX_DURATION = 600
MAX_BODY_BYTES = 262_144
MAX_PROMPT_CHARACTERS = 4096
KEEP_SECONDS = 24 * 3600
SAMPLE_RATE = 48_000
PEAK = 10 ** (-1 / 20)
# Flash's player leaves anything up to 32 alone and bridges isolated gaps up to 100 ms.
MAX_PCM = 32.0
MAX_GAP_SAMPLES = SAMPLE_RATE // 10
CAPABILITIES = {"text2music": True, "cover": False, "repaint": False, "referenceAudio": False}
_KEY = re.compile(r"^\s*([A-Ga-g])\s*([#♯b♭]?)\s*(major|minor|maj|min|m)?\s*$", re.I)


def flash_key(value: Any) -> str | None:
    """A key as Flash's plan spells it: ``E♭ minor``, ``F# major``. Unparsed text passes through."""

    if value in (None, ""):
        return None
    text = " ".join(str(value).split())
    match = _KEY.match(text)
    if not match:
        return text
    accidental = {"b": "♭", "♭": "♭", "#": "#", "♯": "#"}.get(match[2], "")
    mode = (match[3] or "").casefold()
    scale = "minor" if mode in {"minor", "min", "m"} else "major" if mode in {"major", "maj"} else ""
    return f"{match[1].upper()}{accidental} {scale}".strip()


def reported_key(requested: Any, planned: Any) -> Any:
    """The plan's key in the request's own spelling when they name the same key, else ASCII."""

    if planned in (None, ""):
        return planned
    if requested not in (None, "") and flash_key(requested) == flash_key(planned):
        return requested
    return str(planned).replace("♭", "b").replace("♯", "#")


def prompt_characters(prompt: str, lyrics: str) -> int:
    """Length of the prompt Flash builds (``lm.contract.prepare_user_prompt``) before its cut."""

    normalized = lyrics.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    normalized = "\n".join(line.strip() for line in normalized.splitlines())
    return len(f"# Caption\n{prompt.lstrip(chr(0xFEFF)).strip()}\n\n# Lyric\n{normalized}\n")


def validate_request(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Generation request must be a JSON object")
    allowed = {"prompt", "lyrics", "audio_duration", "seed", "model", "batch_size", "task_type",
               "bpm", "key_scale", "time_signature", "plan_language", "inference_steps"}
    unknown = set(payload) - allowed
    if unknown:
        raise ValueError("Unsupported Flash request fields: " + ", ".join(sorted(unknown)))
    if payload.get("task_type", "text2music") != "text2music":
        raise ValueError("Flash supports text2music only")
    if payload.get("model", MODEL_ID) != MODEL_ID:
        raise ValueError("The requested model differs from this server's pinned Flash checkpoint")
    prompt, lyrics = payload.get("prompt"), payload.get("lyrics")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("A music description is required")
    if not isinstance(lyrics, str) or not lyrics.strip():
        raise ValueError("Lyrics are required; use [Instrumental] for instrumental music")
    if prompt_characters(prompt, lyrics) > MAX_PROMPT_CHARACTERS:
        raise ValueError(f"The style and lyrics must fit {MAX_PROMPT_CHARACTERS} characters together; "
                         "Flash would cut the lyrics")
    duration = payload.get("audio_duration")
    if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not math.isfinite(duration) or not 1 <= duration <= MAX_DURATION:
        raise ValueError(f"audio_duration must be between 1 and {MAX_DURATION} seconds")
    seed = payload.get("seed")
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**32:
        raise ValueError("seed must be an integer between 0 and 4294967295")
    if payload.get("batch_size", 1) != 1 or isinstance(payload.get("batch_size", 1), bool):
        raise ValueError("Flash processes exactly one song per request")
    steps = payload.get("inference_steps", RECIPE["steps"])
    if steps != RECIPE["steps"] or isinstance(steps, bool):
        raise ValueError(f"Flash runs its evaluated {RECIPE['steps']}-step recipe only")
    bpm = payload.get("bpm")
    if bpm is not None and (isinstance(bpm, bool) or not isinstance(bpm, (int, float)) or not math.isfinite(bpm) or not 30 <= bpm <= 300):
        raise ValueError("bpm must be between 30 and 300")
    request = {"prompt": prompt, "lyrics": lyrics, "audio_duration": float(duration), "seed": seed,
               "model": MODEL_ID, "task_type": "text2music", "bpm": bpm}
    for name in ("key_scale", "time_signature"):
        value = payload.get(name)
        if value is not None and (not isinstance(value, str) or len(value) > 40 or re.search(r"[\r\n<>|]", value)):
            raise ValueError(f"{name} must be one short line")
        request[name] = value.strip() or None if isinstance(value, str) else None
    language = payload.get("plan_language")
    if language is not None and (not isinstance(language, str) or not re.fullmatch(r"[a-z]{2,3}", language)):
        raise ValueError("plan_language must be a code such as zxx")
    request["plan_language"] = language
    return request


def flash_options(request: dict[str, Any]) -> dict[str, Any]:
    """The values given to ``acemusic.options.validate_options``."""

    values = {"caption": request["prompt"], "lyrics": request["lyrics"], "seed": request["seed"],
              "duration": request["audio_duration"], "bpm": request["bpm"],
              "keyscale": flash_key(request["key_scale"]), "timesignature": request["time_signature"],
              "abc": RECIPE["score"], "music": True, "sampler": RECIPE["sampler"], "steps": RECIPE["steps"],
              "cfg_scale": RECIPE["cfgScale"], "fixed_window": RECIPE["fixedWindow"], "streaming": RECIPE["streaming"]}
    if request["plan_language"]:
        values["language"] = request["plan_language"]
    return values


def bridge_corrupt_samples(audio: Any) -> tuple[Any, list[dict[str, Any]]]:
    """Bridge isolated corrupt runs per channel; a run longer than 100 ms fails the take."""

    import numpy as np

    invalid = ~(np.abs(audio) <= MAX_PCM)  # also NaN and infinities
    if not invalid.any():
        return audio, []
    repaired = np.array(audio, dtype=np.float32, copy=True)
    spans = []
    for channel in range(audio.shape[1]):
        edges = np.flatnonzero(np.diff(invalid[:, channel], prepend=False, append=False)).reshape(-1, 2)
        for first, stop in edges:
            if stop - first > MAX_GAP_SAMPLES or (first == 0 and stop == len(audio)):
                raise RuntimeError(f"Flash decoded corrupt audio at {first / SAMPLE_RATE:.3f}-{stop / SAMPLE_RATE:.3f} s "
                                   f"(channel {channel + 1}), longer than 100 ms")
            before = repaired[first - 1, channel] if first else 0.0
            after = repaired[stop, channel] if stop < len(audio) else 0.0
            repaired[first:stop, channel] = np.interp(np.arange(first, stop), [first - 1, stop], [before, after])
            spans.append({"channel": channel + 1, "startSeconds": round(first / SAMPLE_RATE, 4),
                          "endSeconds": round(stop / SAMPLE_RATE, 4)})
    return repaired, spans


def write_wav16(audio: Any, destination: Path) -> float:
    """Write 16-bit stereo PCM with its peak at -1 dBFS and return the raw peak."""

    import numpy as np

    if audio.ndim != 2 or audio.shape[1] != 2 or not len(audio):
        raise RuntimeError("Flash produced no stereo audio")
    peak = float(np.abs(audio).max())
    if not math.isfinite(peak) or peak <= 0:
        raise RuntimeError("Flash produced silent audio")
    scaled = np.clip(audio * (PEAK / peak), -1.0, 1.0)
    with wave.open(str(destination), "wb") as handle:
        handle.setparams((2, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
        handle.writeframes(np.rint(scaled * 32767).astype("<i2").tobytes())
    return peak


def audio_identity(path: Path) -> dict[str, Any]:
    with wave.open(str(path), "rb") as handle:
        frames, sample_rate, channels = handle.getnframes(), handle.getframerate(), handle.getnchannels()
        if frames <= 0 or sample_rate != SAMPLE_RATE or channels != 2:
            raise RuntimeError("Flash produced an invalid stereo 48 kHz WAV")
    with path.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    return {"bytes": path.stat().st_size, "sha256": digest, "durationSeconds": frames / sample_rate,
            "sampleRate": sample_rate, "channels": channels}


def atomic_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def progress_of(events: list[dict[str, Any]]) -> tuple[str, float]:
    """Stage text and fraction from the song's latest progress event."""

    for event in reversed(events):
        if event.get("event") != "generation_progress":
            continue
        stage, current, total = event.get("stage"), event.get("current") or 0, event.get("total") or 0
        ratio = min(1.0, current / total) if total else 0.0
        if stage == "dit":
            return "rendering audio", 0.9
        return "writing music", 0.05 + 0.85 * ratio
    return "planning", 0.02


class MlxFlash:
    """Flash's resident model processes; each ``generate`` renders one song."""

    real_inference = True

    def __init__(self, model_root: Path, work_root: Path):
        from acemusic.backend import add_model_arguments, worker_commands
        from acemusic.pipeline import Pipeline

        parser = argparse.ArgumentParser(add_help=False)
        add_model_arguments(parser)
        args = parser.parse_args(["--models", str(model_root), "--bits", str(RECIPE["bits"]),
                                  "--backend", "mlx", "--lm-backend", "mlx"])
        self.work_root = work_root
        self.pipeline = Pipeline(worker_commands(args), work_root / "logs", quiet=True)
        try:
            for worker in dict.fromkeys(self.pipeline.workers.values()):
                worker.wait_ready()
        except BaseException:
            self.pipeline.close()
            raise

    def close(self) -> None:
        self.pipeline.close()

    def generate(self, request: dict[str, Any], destination: Path, observe: Callable[[Any], None]) -> dict[str, Any]:
        import numpy as np
        from acemusic.audio_output import committed_pcm
        from acemusic.lm.contract import prepare_user_prompt
        from acemusic.options import validate_options
        from acemusic.session import Session

        options = validate_options(flash_options(request))
        prepare_user_prompt(options["caption"], options["lyrics"], strict=True)
        sessions = self.work_root / "sessions"
        sessions.mkdir(parents=True, exist_ok=True)
        session = Session(sessions, options)
        observe(session)
        try:
            self.pipeline.run(session)
            if session.status != "complete":
                error = next((event.get("message") for event in reversed(session.events) if event["event"] == "error"), "")
                raise RuntimeError(f"Flash song {session.status}: {error}".rstrip(": "))
            audio = np.array(committed_pcm(session.pcm), dtype=np.float32)
            audio, repairs = bridge_corrupt_samples(audio)
            peak = write_wav16(audio, destination)
            plan = next((event.get("metadata") or {} for event in reversed(session.events) if event["event"] == "metadata"), {})
        finally:
            observe(None)
            # The song's working files (tokens, latents, float PCM) are not kept.
            for path in sorted(session.directory.rglob("*"), reverse=True):
                path.unlink() if path.is_file() or path.is_symlink() else path.rmdir()
            session.directory.rmdir()
        metas = {"bpm": plan.get("bpm"), "keyscale": reported_key(request["key_scale"], plan.get("keyscale")),
                 "timesignature": plan.get("timesignature"), "duration": plan.get("duration"),
                 "language": plan.get("language"), "planCaption": plan.get("caption"),
                 "rawPeak": round(peak, 4)}
        if repairs:
            metas["pcmRepairs"] = repairs
        return metas


class FlashState:
    def __init__(self, runtime_root: Path, model_root: Path, engine_factory: Callable[[Path, Path], Any] = MlxFlash):
        self.runtime_root = runtime_root
        self.output_root = runtime_root / "outputs"
        self.output_root.mkdir(parents=True, exist_ok=True)
        self.registry_path = runtime_root / "tasks.json"
        self.model_root = model_root
        self.engine_factory = engine_factory
        self.lock = threading.RLock()
        self.pending: queue.Queue[str | None] = queue.Queue(maxsize=4)
        self.ready = False
        self.real_inference = False
        self.loading_error: str | None = None
        self.load_seconds: float | None = None
        self.engine: Any = None
        self.live: dict[str, Any] = {}
        self.tasks: dict[str, dict[str, Any]] = {}
        if self.registry_path.is_file():
            loaded = json.loads(self.registry_path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("Flash task registry is invalid")
            # A run downloads its song as soon as it is done, and the server lives only for runs:
            # older records and their audio are kept for a day, for a run that crashed.
            cutoff = time.time() - KEEP_SECONDS
            for task_id, task in list(loaded.items()):
                if not isinstance(task, dict) or float(task.get("createdAt") or 0) < cutoff:
                    loaded.pop(task_id)
                    (self.output_root / f"{task_id}.wav").unlink(missing_ok=True)
            self.tasks = loaded
            for task in self.tasks.values():
                if task.get("status") == 0:
                    task.update(status=2, stage="interrupted by server restart", error="Generation was interrupted by a server restart")
            self._save()
        self.worker = threading.Thread(target=self._run, name="flash-generation", daemon=True)

    def _save(self) -> None:
        atomic_json(self.registry_path, self.tasks)

    def start(self) -> None:
        self.worker.start()

    def close(self) -> None:
        with self.lock:
            engine, self.engine = self.engine, None
        if engine is not None:
            engine.close()

    def health(self) -> dict[str, Any]:
        with self.lock:
            return {"status": "error" if self.loading_error else "ok", "service": SERVICE, "engine": ENGINE,
                    "models_initialized": self.ready, "llm_initialized": self.ready,
                    "loaded_model": MODEL_ID, "loaded_lm_model": None, "model_revision": MODEL_REVISION,
                    "runtime_version": UPSTREAM_VERSION, "runtime_commit": UPSTREAM_COMMIT, "recipe": dict(RECIPE),
                    "capabilities": dict(CAPABILITIES), "max_duration_seconds": MAX_DURATION,
                    "realInference": self.ready and self.real_inference, "inference_backend": "mlx",
                    "loadSeconds": self.load_seconds,
                    "stage": "failed" if self.loading_error else "ready" if self.ready else "loading model",
                    "error": self.loading_error}

    def submit(self, payload: Any) -> str:
        request = validate_request(payload)
        with self.lock:
            if not self.ready:
                raise RuntimeError(self.loading_error or "Flash is still loading its models")
            if self.pending.full():
                raise RuntimeError("Flash generation queue is full")
            task_id = uuid.uuid4().hex
            self.tasks[task_id] = {"taskId": task_id, "status": 0, "stage": "queued", "progress": 0.0,
                                   "request": request, "createdAt": time.time()}
            self._save()
            self.pending.put_nowait(task_id)
            return task_id

    def query(self, task_ids: Any) -> list[dict[str, Any]]:
        if not isinstance(task_ids, list) or not 1 <= len(task_ids) <= 16 or any(
                not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{32}", value) for value in task_ids):
            raise ValueError("task_id_list must contain 1 to 16 opaque task IDs")
        rows = []
        with self.lock:
            for task_id in task_ids:
                if task_id not in self.tasks:
                    raise KeyError("Unknown Flash task")
                task = self.tasks[task_id]
                stage, progress = task["stage"], task["progress"]
                session = self.live.get(task_id)
                if session is not None:
                    stage, progress = progress_of(list(session.events))
                result: dict[str, Any] = {"progress": progress, "stage": stage, "seed_value": task["request"]["seed"],
                                          "dit_model": MODEL_ID, "lm_model": None, "metas": task.get("metas", {}),
                                          "generation_info": task.get("generationInfo", ""),
                                          "engine": ENGINE, "model": MODEL_ID, "realInference": self.real_inference}
                if task.get("error"):
                    result["error"] = task["error"]
                if task["status"] == 1:
                    result["file"] = "/v1/audio?artifact_id=" + task_id
                    result["actual_duration"] = task["artifact"]["durationSeconds"]
                rows.append({"task_id": task_id, "status": task["status"], "result": json.dumps([result], ensure_ascii=False),
                             "progress_text": stage})
        return rows

    def artifact(self, artifact_id: str) -> Path:
        with self.lock:
            task = self.tasks.get(artifact_id)
            if not task or task.get("status") != 1:
                raise KeyError("Unknown completed Flash artifact")
            path = self.output_root / f"{artifact_id}.wav"
            identity = task.get("artifact", {})
        if not path.is_file() or path.is_symlink() or path.stat().st_size != identity.get("bytes"):
            raise KeyError("Flash artifact is missing or changed")
        with path.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        if digest != identity.get("sha256"):
            raise KeyError("Flash artifact is missing or changed")
        return path

    def _run(self) -> None:
        started = time.monotonic()
        try:
            engine = self.engine_factory(self.model_root, self.runtime_root)
            with self.lock:
                self.engine = engine
                self.real_inference = getattr(engine, "real_inference", False) is True
                self.load_seconds = round(time.monotonic() - started, 1)
                self.ready = True
            print(f"Flash models loaded in {self.load_seconds} s; generation worker is ready", flush=True)
        except Exception as error:
            with self.lock:
                self.loading_error = f"{type(error).__name__}: {error}"
            traceback.print_exc()
            return
        while True:
            task_id = self.pending.get()
            if task_id is None:
                return
            with self.lock:
                task = self.tasks[task_id]
                request = dict(task["request"])
                task.update(stage="starting generation", startedAt=time.time())
                self._save()
            temporary = self.output_root / f".{task_id}.partial.wav"
            destination = self.output_root / f"{task_id}.wav"

            def observe(session: Any, task_id: str = task_id) -> None:
                with self.lock:
                    if session is None:
                        self.live.pop(task_id, None)
                    else:
                        self.live[task_id] = session

            try:
                metas = engine.generate(request, temporary, observe)
                identity = audio_identity(temporary)
                os.link(temporary, destination)
                temporary.unlink()
                with self.lock:
                    task.update(status=1, stage="completed", progress=1.0, completedAt=time.time(), artifact=identity,
                                metas={"engine": ENGINE, "model": MODEL_ID, "modelRevision": MODEL_REVISION,
                                       "runtimeVersion": UPSTREAM_VERSION, "runtimeCommit": UPSTREAM_COMMIT,
                                       "recipe": dict(RECIPE), "requestedDurationSeconds": request["audio_duration"],
                                       "seconds": identity["durationSeconds"], "sampleRate": identity["sampleRate"],
                                       "seed": request["seed"], **metas},
                                generationInfo="ACE Music V1 Flash, native MLX; the plan's caption is the model's own")
                    self._save()
            except Exception as error:
                temporary.unlink(missing_ok=True)
                with self.lock:
                    task.update(status=2, stage="generation failed", completedAt=time.time(),
                                error=f"{type(error).__name__}: {error}")
                    self._save()
                traceback.print_exc()
            finally:
                self.pending.task_done()


class FlashHttpServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], state: FlashState, api_key: str):
        super().__init__(address, FlashHandler)
        self.state = state
        self.authorization = f"Bearer {api_key}"


class FlashHandler(BaseHTTPRequestHandler):
    server: FlashHttpServer

    def setup(self) -> None:
        super().setup()
        self.connection.settimeout(30)

    def log_message(self, format: str, *args: Any) -> None:
        # Lyrics and credentials never reach the access log.
        pass

    def _json(self, status: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _authorize(self) -> bool:
        supplied = self.headers.get_all("Authorization", [])
        if len(supplied) != 1 or not supplied[0].isascii() or not hmac.compare_digest(supplied[0], self.server.authorization):
            self._json(401, {"error": "Flash API authentication required"})
            return False
        if self.headers.get_all("Origin"):
            self._json(403, {"error": "Browser access is disabled"})
            return False
        return True

    def _body(self) -> Any:
        if self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding"):
            raise ValueError("Only a bounded application/json request is supported")
        length = self.headers.get("Content-Length")
        if length is None or not length.isdecimal() or not 1 <= int(length) <= MAX_BODY_BYTES:
            raise ValueError("Invalid or oversized request body")
        return json.loads(self.rfile.read(int(length)),
                          parse_constant=lambda value: (_ for _ in ()).throw(ValueError("Non-finite JSON numbers are unsupported")))

    def do_GET(self) -> None:
        if not self._authorize():
            return
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path == "/health" and not parsed.query:
            self._json(200, {"data": self.server.state.health()})
            return
        if parsed.path != "/v1/audio":
            self._json(404, {"error": "API route is unavailable"})
            return
        query = urllib.parse.parse_qs(parsed.query)
        ids = query.get("artifact_id", [])
        if set(query) != {"artifact_id"} or len(ids) != 1 or not re.fullmatch(r"[0-9a-f]{32}", ids[0]):
            self._json(400, {"error": "An opaque artifact_id is required"})
            return
        try:
            path = self.server.state.artifact(ids[0])
        except KeyError as error:
            self._json(404, {"error": str(error)})
            return
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(path.stat().st_size))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        with path.open("rb") as handle:
            while block := handle.read(1024 * 1024):
                self.wfile.write(block)

    def do_POST(self) -> None:
        if not self._authorize():
            return
        if self.path not in {"/release_task", "/query_result"}:
            self._json(404, {"error": "API route is unavailable"})
            return
        try:
            payload = self._body()
            if self.path == "/release_task":
                self._json(200, {"data": {"task_id": self.server.state.submit(payload)}})
            else:
                if not isinstance(payload, dict) or set(payload) != {"task_id_list"}:
                    raise ValueError("query_result requires only task_id_list")
                self._json(200, {"data": self.server.state.query(payload["task_id_list"])})
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as error:
            self._json(400, {"error": str(error)})
        except KeyError as error:
            self._json(404, {"error": str(error)})
        except RuntimeError as error:
            self._json(503, {"error": str(error)})


def main() -> None:
    # The server shares only the engine's stdlib auth and lane code, not its venv.
    sys.path.insert(0, str(PROJECT_ROOT / "src"))
    from local_music_engine.ace_auth import ensure_api_key
    from local_music_engine.ace_runtime import IDLE_ENV, stop_when_idle

    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--host", default="127.0.0.1", choices=["127.0.0.1", "localhost", "::1"])
    parser.add_argument("--port", default=18003, type=int)
    options = parser.parse_args()
    if not 1 <= options.port <= 65535:
        parser.error("port must be between 1 and 65535")
    state = FlashState(RUNTIME_ROOT, MODEL_ROOT)
    server = FlashHttpServer((options.host, options.port), state, ensure_api_key())

    def stop(signum: int, frame: Any) -> None:
        raise KeyboardInterrupt

    # The idle watcher stops this process with SIGTERM; the model processes go with it.
    signal.signal(signal.SIGTERM, stop)
    if os.environ.get(IDLE_ENV) == "1":
        stop_when_idle()
    state.start()
    print(f"Flash API listening on http://{options.host}:{options.port}; loading models", flush=True)
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        state.close()
        print("Flash API stopped", flush=True)


if __name__ == "__main__":
    main()
