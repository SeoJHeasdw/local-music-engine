"""The music engines run only while there is work.

Generation, cover, repaint and resume hold the machine's work lane (:mod:`.lane`) for
their whole run, and the app starts them through the CLI. When nothing answers at the
engine's address (Flash for new songs, ACE for edits), the run's first request starts that
server and waits for its models.
That server watches the lane and stops itself once nothing has held it for a moment,
so an idle engine holds no model memory and a crashed run cannot leave it behind.
A server someone started by hand is used as it is and never stopped here.

``ace-start.lock`` orders starting and stopping for both engines: a run never reuses a
server that is shutting down, and two runs never load two servers at once.
"""

from __future__ import annotations

import fcntl
import os
import signal
import subprocess
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from .ace_adapter import AceServerError, AceStepClient, AceUnavailable
from .flash import FlashClient
from .lane import LANE_ENV, lane_held, lane_path

ROOT = Path(__file__).resolve().parents[2]
START_SCRIPT = ROOT / "scripts" / "start_ace_api.sh"
LOG_PATH = ROOT / ".runtime" / "logs" / "ace-server.log"
FLASH_START_SCRIPT = ROOT / "scripts" / "start_flash_api.sh"
FLASH_LOG_PATH = ROOT / ".runtime" / "logs" / "flash-server.log"
IDLE_ENV = "MUSIC_ENGINE_ACE_STOP_WHEN_IDLE"
# The first start after bootstrap may still download weights; the log says what it is doing.
START_TIMEOUT_S = 3600.0
IDLE_POLL_S = 1.0
IDLE_POLLS = 2
# Model loading does not answer SIGTERM until it finishes; past this the server exits hard.
STOP_GRACE_S = 20.0


def start_lock_path() -> Path:
    return lane_path().with_name("ace-start.lock")


@contextmanager
def start_lock():
    path = start_lock_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _probe(client: AceStepClient) -> dict[str, Any] | None:
    try:
        return client.health()
    except AceUnavailable:
        return None


def _log_tail(lines: int = 4, *, mentioning: str | None = None, path: Path | None = None) -> str:
    """The log's last lines, or its last lines that mention ``mentioning``."""

    log = path or LOG_PATH
    try:
        with log.open("rb") as handle:
            handle.seek(max(0, log.stat().st_size - (4096 if mentioning is None else 65536)))
            text = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    kept = [line.strip() for line in text.splitlines() if line.strip() and (mentioning is None or mentioning in line)]
    return " | ".join(kept[-lines:])


def _spawn(script: Path, log_path: Path, env: dict[str, str], label: str) -> subprocess.Popen:
    """Start an engine server in its own session; it stops itself when the work lane is free."""

    log_path.parent.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, **env, IDLE_ENV: "1", LANE_ENV: str(lane_path()), "PYTHONUNBUFFERED": "1"}
    with log_path.open("ab") as log:
        stamp = datetime.now().astimezone().isoformat(timespec="seconds")
        log.write(f"\n--- {stamp} 생성 작업이 엔진을 켬 ({label}) ---\n".encode())
        log.flush()
        # A new session keeps a terminal's Ctrl-C on this run from reaching the shared server.
        return subprocess.Popen(["/bin/bash", str(script)], cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT, start_new_session=True)


def _address(base_url: str, engine: str) -> tuple[str, str]:
    address = urlsplit(base_url)
    if address.path not in ("", "/"):
        raise ValueError(f"cannot start {engine} for an address with a path")
    return address.hostname or "127.0.0.1", str(address.port or 80)


def spawn_server(base_url: str, *, model: str, lm_model: str) -> subprocess.Popen:
    """Start ACE in its own session; it stops itself when the work lane is free."""

    host, port = _address(base_url, "ACE")
    return _spawn(START_SCRIPT, LOG_PATH, {"MUSIC_ENGINE_ACE_HOST": host, "MUSIC_ENGINE_ACE_PORT": port,
                                           "MUSIC_ENGINE_ACE_DIT_MODEL": model, "MUSIC_ENGINE_ACE_LM_MODEL": lm_model},
                  f"port {port}, {model}")


def spawn_flash(base_url: str) -> subprocess.Popen:
    """Start Flash in its own session; it stops itself, and its model processes, when the lane is free."""

    host, port = _address(base_url, "Flash")
    return _spawn(FLASH_START_SCRIPT, FLASH_LOG_PATH, {"MUSIC_ENGINE_FLASH_HOST": host, "MUSIC_ENGINE_FLASH_PORT": port},
                  f"port {port}, ace-music-v1-flash")


def _wait_until_loaded(client: AceStepClient, process: subprocess.Popen | None, *, label: str, log: Path,
                       timeout: float, poll: float, loaded: Callable[[dict[str, Any]], str | None] = lambda _h: None) -> None:
    deadline = time.monotonic() + timeout
    while True:
        health = _probe(client)
        if health is not None:
            if health.get("stage") == "failed" or health.get("status") == "error":
                raise AceServerError(f"{label} failed to load its models: {_log_tail(path=log)}")
            if health.get("models_initialized"):
                problem = loaded(health) if process is not None else None
                if problem:
                    raise AceServerError(problem)
                return
        elif process is not None and process.poll() is not None:
            raise AceServerError(f"{label} did not start (exit {process.returncode}): {_log_tail(path=log)}")
        if time.monotonic() >= deadline:
            raise AceServerError(f"{label} did not finish loading within {timeout:.0f}s: {_log_tail(path=log)}")
        time.sleep(poll)


def ensure_ace(base_url: str, *, model: str, lm_model: str, timeout: float = START_TIMEOUT_S, poll: float = 1.0,
               spawn: Callable[..., subprocess.Popen] = spawn_server) -> None:
    """Make ACE answer at ``base_url`` with its models loaded, starting it when nothing answers.

    A server started here must have loaded ``lm_model``: ACE only warns when its LM fails
    to load at start, and the run would learn it only when a request fails. A server that
    was already running is checked per request (``workflow._require_loaded_models``),
    since edits need no LM and a cover request may have unloaded it.
    Call it while holding the work lane, or the new server stops itself at once.
    """

    def lm_loaded(health: dict[str, Any]) -> str | None:
        loaded_lm = health.get("loaded_lm_model")
        if loaded_lm == lm_model:
            return None
        return (f"ACE engine failed to load the LM {lm_model} (loaded: {loaded_lm or 'none'}): "
                f"{_log_tail(mentioning='LM') or _log_tail()}")

    client = AceStepClient(base_url, request_timeout_seconds=6.0)
    with start_lock():
        process = None if _probe(client) is not None else spawn(base_url, model=model, lm_model=lm_model)
        _wait_until_loaded(client, process, label="ACE engine", log=LOG_PATH, timeout=timeout, poll=poll, loaded=lm_loaded)


def ensure_flash(base_url: str, *, timeout: float = START_TIMEOUT_S, poll: float = 1.0,
                 spawn: Callable[[str], subprocess.Popen] = spawn_flash) -> None:
    """Make Flash answer at ``base_url`` with its models loaded, starting it when nothing answers.

    Both engines start under the same lock, so a run never loads one while the other loads.
    Call it while holding the work lane, or the new server stops itself at once.
    """

    client = FlashClient(base_url, request_timeout_seconds=6.0)
    with start_lock():
        process = None if _probe(client) is not None else spawn(base_url)
        _wait_until_loaded(client, process, label="Flash engine", log=FLASH_LOG_PATH, timeout=timeout, poll=poll)


class ManagedAceClient(AceStepClient):
    """ACE client whose first request brings the engine up for this run."""

    def __init__(self, base_url: str, *, model: str, lm_model: str, **kwargs: Any):
        super().__init__(base_url, **kwargs)
        self._engine_models = (model, lm_model)
        self._engine_ready = False

    def _request(self, *args: Any, **kwargs: Any) -> bytes:
        if not self._engine_ready:
            ensure_ace(self.base_url, model=self._engine_models[0], lm_model=self._engine_models[1])
            self._engine_ready = True
        return super()._request(*args, **kwargs)


class ManagedFlashClient(FlashClient):
    """Flash client whose first request brings the engine up for this run."""

    def __init__(self, base_url: str, **kwargs: Any):
        super().__init__(base_url, **kwargs)
        self._engine_ready = False

    def _request(self, *args: Any, **kwargs: Any) -> bytes:
        if not self._engine_ready:
            ensure_flash(self.base_url)
            self._engine_ready = True
        return super()._request(*args, **kwargs)


def managed_client_factory(*, model: str, lm_model: str) -> Callable[[str], ManagedAceClient]:
    return lambda base_url: ManagedAceClient(base_url, model=model, lm_model=lm_model)


def managed_flash_factory() -> Callable[[str], ManagedFlashClient]:
    return lambda base_url: ManagedFlashClient(base_url)


def stop_when_idle(*, poll: float = IDLE_POLL_S, idle_polls: int = IDLE_POLLS,
                   stop: Callable[[], None] | None = None) -> threading.Thread:
    """Inside a server a run started: stop it once nothing has held the work lane for ``idle_polls`` looks."""

    lane = lane_path()

    def stop_self() -> None:
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(STOP_GRACE_S)
        os._exit(1)

    def watch() -> None:
        free = 0
        while True:
            time.sleep(poll)
            free = 0 if lane_held(lane) else free + 1
            if free < idle_polls:
                continue
            # Under the start lock no run can be reusing this server or starting another.
            with start_lock():
                if lane_held(lane):
                    free = 0
                    continue
                (stop or stop_self)()
                return

    thread = threading.Thread(target=watch, name="ace-stop-when-idle", daemon=True)
    thread.start()
    return thread
