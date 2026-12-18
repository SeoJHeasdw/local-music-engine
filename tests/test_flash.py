"""ACE Music Flash as the default engine: its request, its server's checks, and edits on ACE."""
from __future__ import annotations

import importlib.util
import json
import time
import wave
from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest

from local_music_engine import ace_runtime, cli
from local_music_engine.ace_adapter import AceServerError, AceUnavailable
from local_music_engine.auto_quality import compare_engine_metas, prepare_payload
from local_music_engine.engines import ACE_DIT_MODEL, DEFAULT_ENGINE, edit_model
from local_music_engine.flash import (BASE_URL, ENGINE, MAX_PROMPT_CHARACTERS, MODEL, FlashClient, prompt_characters)
from local_music_engine.storage import ProjectStore
from local_music_engine.views import project_status
from local_music_engine.workflow import (
    _api_payload, _frozen_generation_payload, generate_candidates, repaint_candidate, resume_latest_batch,
)
from test_workflow import FakeAceClient, make_project

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("flash_api_server", ROOT / "scripts" / "flash_api_server.py")
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class FakeFlashClient(FakeAceClient):
    payloads: list[dict] = []
    loaded_model = MODEL

    def health(self):
        return {"status": "ok", "service": "ACE Music Flash API", "engine": ENGINE, "models_initialized": True,
                "loaded_model": self.loaded_model, "loaded_lm_model": None, "realInference": False}

    def submit(self, request, source_audio=None):
        assert source_audio is None
        self.payloads.append(deepcopy(request))
        return super().submit(request)

    def wait(self, task_id, **kwargs):
        result = super().wait(task_id, **kwargs)
        request = self.payloads[-1]
        return {**result, "engine": ENGINE, "model": MODEL, "dit_model": MODEL, "lm_model": None,
                "metas": {"bpm": request.get("bpm"), "keyscale": request.get("key_scale"),
                          "timesignature": request.get("time_signature"), "language": request.get("plan_language")}}


@pytest.fixture(autouse=True)
def reset_fake():
    FakeFlashClient.payloads = []
    FakeFlashClient.submitted = []
    FakeFlashClient.fail_seeds = set()
    FakeFlashClient.loaded_model = MODEL
    FakeAceClient.fail_seeds = set()
    FakeAceClient.submitted = []


# ---- the request ----

def test_new_songs_default_to_flash_with_its_own_sampler_and_without_ace_planner_settings(tmp_path):
    assert DEFAULT_ENGINE == ENGINE
    make_project(tmp_path)
    result = generate_candidates(tmp_path, seeds=[7], client_factory=FakeFlashClient)
    saved = ProjectStore(tmp_path).load()
    request = saved["requests"][0]
    assert result["status"] == "succeeded"
    assert request["adapter"] == "ace-music-flash-mlx"
    assert request["parameters"]["engine"] == ENGINE and request["parameters"]["model"] == MODEL
    assert request["executionKind"] == "unverified-transport"
    assert saved["jobs"][0]["parameters"]["baseUrl"] == BASE_URL
    assert saved["jobs"][0]["parameters"]["lmModel"] is None
    sent = FakeFlashClient.payloads[0]
    assert set(sent) <= {"prompt", "lyrics", "audio_duration", "seed", "model", "batch_size", "inference_steps", "task_type",
                         "bpm", "key_scale", "time_signature", "plan_language"}
    assert sent["inference_steps"] == 15 and "plan_language" not in sent  # a sung song keeps Flash's language guess
    assert saved["candidates"][0]["humanReview"]["status"] == "unreviewed"


def test_an_instrumental_pins_the_plan_language_and_the_request_values_pass_through(tmp_path):
    store = ProjectStore.initialize(tmp_path, title="bed", lyrics="[Instrumental]", style_prompt="lo-fi piano bed",
                                    target_duration_seconds=60)
    project = store.load()
    project["inputs"].update(bpm=85, keyScale="Eb minor", timeSignature="4")
    frozen = _frozen_generation_payload(project, seed=1, model=MODEL, lm_model="unused", engine=ENGINE)
    assert frozen["plan_language"] == "zxx"
    sent = _api_payload(frozen)
    assert (sent["bpm"], sent["key_scale"], sent["time_signature"]) == (85, "Eb minor", "4")
    for field in ("thinking", "vocal_language", "lm_model_path", "use_cot_caption", "guidance_scale", "project_structure"):
        assert field not in sent


def test_style_and_lyrics_that_flash_would_cut_are_refused_before_anything_is_recorded(tmp_path):
    lyrics = "[Verse]\n" + "\n".join(f"line {index} of a long song" for index in range(200))
    store = ProjectStore.initialize(tmp_path, title="long", lyrics=lyrics, style_prompt="pop", target_duration_seconds=60)
    assert prompt_characters("pop", lyrics) > MAX_PROMPT_CHARACTERS
    before = store.load()
    with pytest.raises(ValueError, match="4096"):
        generate_candidates(tmp_path, seeds=[1], client_factory=FakeFlashClient)
    assert FakeFlashClient.payloads == []
    assert ProjectStore(tmp_path).load()["requests"] == before["requests"] == []


def test_the_outro_tag_is_added_only_when_flash_can_still_read_every_word(tmp_path):
    store = ProjectStore.initialize(tmp_path, title="t", lyrics="[Verse]\nshort words", style_prompt="pop", target_duration_seconds=30)
    frozen = _frozen_generation_payload(store.load(), seed=1, model=MODEL, lm_model="unused", engine=ENGINE)
    assert prepare_payload(frozen)["lyrics"].endswith("[Outro]")
    near = dict(frozen, lyrics="[Verse]\n" + "x" * (MAX_PROMPT_CHARACTERS - 40))
    assert prompt_characters(near["prompt"], near["lyrics"]) <= MAX_PROMPT_CHARACTERS
    prepared = prepare_payload(near)
    assert not prepared["lyrics"].endswith("[Outro]")
    assert prompt_characters(prepared["prompt"], prepared["lyrics"]) <= MAX_PROMPT_CHARACTERS


def test_flash_plan_values_are_compared_with_the_request():
    payload = {"bpm": 85, "key_scale": "Eb minor", "time_signature": "4/4"}
    matched = compare_engine_metas(payload, {"bpm": 85, "keyscale": "Eb minor", "timesignature": "4"})
    assert matched["status"] == "matched"
    assert compare_engine_metas(payload, {"bpm": 92, "keyscale": "Eb minor", "timesignature": "4"})["status"] == "needs_review"


def test_the_flash_client_refuses_edits_and_other_servers():
    client = FlashClient(BASE_URL, api_key="")
    with pytest.raises(ValueError, match="whole songs"):
        client.submit({"task_type": "repaint", "prompt": "p", "lyrics": "l"})
    with pytest.raises(ValueError, match="whole songs"):
        client.submit({"task_type": "text2music", "src_audio": "/x.wav"})
    client._json = lambda *_a, **_k: {"data": {"status": "ok", "engine": "ace-step"}}
    with pytest.raises(AceServerError, match="not a Flash API"):
        client.health()


def test_a_server_running_another_model_or_ace_is_refused_before_submission(tmp_path):
    make_project(tmp_path)
    FakeFlashClient.loaded_model = "ace-music-v2"
    with pytest.raises(AceServerError, match="Flash server is not ready"):
        generate_candidates(tmp_path, seeds=[1], client_factory=FakeFlashClient)
    assert FakeFlashClient.payloads == []
    with pytest.raises(AceServerError, match="Flash server is not ready"):
        generate_candidates(tmp_path, seeds=[2], client_factory=FakeAceClient)


# ---- edits and resumes ----

def test_a_flash_version_is_edited_by_ace_xl_and_unsung_line_repair_stays_off(tmp_path):
    make_project(tmp_path)
    made = generate_candidates(tmp_path, seeds=[3], client_factory=FakeFlashClient)
    assert edit_model(ProjectStore(tmp_path).load()["requests"][0]["parameters"]) == ACE_DIT_MODEL
    with pytest.raises(ValueError, match="only ACE"):
        cli.run(cli.build_parser().parse_args(["generate", str(tmp_path), "--seeds", "4", "--repair-attempts", "1"]))
    repaint_candidate(tmp_path, candidate_id=made["candidateIds"][0], start_seconds=1, end_seconds=3, seed=5,
                      client_factory=FakeAceClient)
    saved = ProjectStore(tmp_path).load()
    edit = saved["requests"][-1]["parameters"]
    assert edit["task_type"] == "repaint" and edit["model"] == ACE_DIT_MODEL and edit.get("engine") is None
    assert saved["requests"][-1]["adapter"] == "ace-step-rest"


def test_a_stopped_flash_batch_resumes_on_flash_and_an_old_ace_batch_on_ace(tmp_path):
    flash_song, ace_song = tmp_path / "flash", tmp_path / "ace"
    make_project(flash_song)
    make_project(ace_song)
    FakeFlashClient.fail_seeds = {2}
    generate_candidates(flash_song, seeds=[1, 2], client_factory=FakeFlashClient)
    FakeAceClient.fail_seeds = {2}
    generate_candidates(ace_song, seeds=[1, 2], client_factory=FakeAceClient, engine="ace-step")
    for song in (flash_song, ace_song):
        status = project_status(ProjectStore(song), ProjectStore(song).load())
        assert status["jobs"][0]["canResume"] is True
    assert project_status(ProjectStore(flash_song), ProjectStore(flash_song).load())["jobs"][0]["engine"] == ENGINE
    assert project_status(ProjectStore(ace_song), ProjectStore(ace_song).load())["jobs"][0]["engine"] == "ace-step"
    with pytest.raises(ValueError, match="belongs to Flash"):
        resume_latest_batch(flash_song, client_factory=FakeAceClient, engine="ace-step")
    FakeFlashClient.fail_seeds = set()
    FakeAceClient.fail_seeds = set()
    assert resume_latest_batch(flash_song, client_factory=FakeFlashClient)["status"] == "succeeded"
    assert resume_latest_batch(ace_song, client_factory=FakeAceClient)["status"] == "succeeded"


# ---- the run starts Flash and leaves it to stop itself ----

class FakeProcess:
    def __init__(self, code=None):
        self.returncode = code

    def poll(self):
        return self.returncode


def test_a_run_starts_flash_when_nothing_answers_and_waits_for_its_models(monkeypatch):
    answers = [AceUnavailable("off"), {"status": "ok", "engine": ENGINE, "models_initialized": False},
               {"status": "ok", "engine": ENGINE, "models_initialized": True}]
    seen = []

    def probe(_client):
        item = answers[min(len(seen), len(answers) - 1)]
        seen.append(item)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(ace_runtime.FlashClient, "health", probe)
    started = []
    ace_runtime.ensure_flash(BASE_URL, poll=0, spawn=lambda url: started.append(url) or FakeProcess())
    assert started == [BASE_URL]
    seen.clear()
    with pytest.raises(AceServerError, match="Flash engine did not start"):
        answers[:] = [AceUnavailable("off")]
        ace_runtime.ensure_flash(BASE_URL, poll=0, spawn=lambda url: FakeProcess(1))


def test_the_cli_brings_flash_up_for_new_songs_and_ace_for_edits(tmp_path, monkeypatch):
    seen = {}

    def capture(name):
        def call(*_args, client_factory=None, **_kwargs):
            seen[name] = type(client_factory(BASE_URL)).__name__
            return {}
        return call

    for name in ("generate_candidates", "repaint_candidate"):
        monkeypatch.setattr(cli, name, capture(name))
    make_project(tmp_path)
    cli.run(cli.build_parser().parse_args(["generate", str(tmp_path), "--seeds", "1"]))
    cli.run(cli.build_parser().parse_args(["repaint", str(tmp_path), "--start", "1", "--end", "2", "--seed", "3"]))
    assert seen == {"generate_candidates": "ManagedFlashClient", "repaint_candidate": "ManagedAceClient"}
    capabilities = cli.run(cli.build_parser().parse_args(["capabilities"]))
    assert capabilities["engine"] == ENGINE and capabilities["capabilities"]["repaint"] is False
    assert capabilities["editEngine"]["engine"] == "ace-step" and capabilities["editEngine"]["capabilities"]["repaint"] is True


# ---- the server's own checks (no model is loaded) ----

def test_the_server_counts_the_prompt_exactly_as_the_app_does():
    for prompt, lyrics in [("pop", "[Verse]\nhello"), ("﻿  lo-fi \n", "﻿ a \r\n b\r c  "), ("x" * 900, "y\n" * 1500)]:
        assert server.prompt_characters(prompt, lyrics) == prompt_characters(prompt, lyrics)


def test_the_server_spells_keys_as_flash_plans_them_and_reports_them_in_the_requests_spelling():
    assert server.flash_key("Eb minor") == "E♭ minor"
    assert server.flash_key("f#m") == "F# minor"
    assert server.flash_key("C") == "C"
    assert server.flash_key("Dorian on D") == "Dorian on D"
    assert server.reported_key("Eb minor", "E♭ minor") == "Eb minor"
    assert server.reported_key("C major", "A minor") == "A minor"
    assert server.reported_key(None, "B♭ major") == "Bb major"


def test_the_server_accepts_only_what_flash_renders_as_asked():
    base = {"prompt": "lo-fi", "lyrics": "[Instrumental]", "audio_duration": 30, "seed": 1, "model": MODEL,
            "task_type": "text2music", "inference_steps": 15, "plan_language": "zxx", "key_scale": "Eb minor"}
    request = server.validate_request(base)
    options = server.flash_options(request)
    assert options["language"] == "zxx" and options["keyscale"] == "E♭ minor" and options["steps"] == 15
    assert options["sampler"] == "ab3" and options["cfg_scale"] == 1 and options["abc"] is False
    for change, message in [({"thinking": True}, "Unsupported"), ({"task_type": "repaint"}, "text2music"),
                            ({"model": "acestep-v15-xl-turbo"}, "pinned"), ({"inference_steps": 8}, "15-step"),
                            ({"bpm": 400}, "bpm"), ({"plan_language": "Korean"}, "plan_language"),
                            ({"key_scale": "C\nmajor"}, "one short line"), ({"audio_duration": 601}, "audio_duration"),
                            ({"lyrics": "x" * 4096}, "4096")]:
        with pytest.raises(ValueError, match=message):
            server.validate_request({**base, **change})


def test_the_server_bridges_short_corrupt_runs_and_fails_a_long_one():
    audio = np.full((48_000, 2), 0.25, dtype=np.float32)
    assert server.bridge_corrupt_samples(audio)[1] == []
    audio[1000:1100, 0] = 1e34
    audio[2000, 1] = np.nan
    repaired, spans = server.bridge_corrupt_samples(audio)
    assert np.allclose(repaired, 0.25) and [span["channel"] for span in spans] == [1, 2]
    audio[5000:5000 + 4801, 0] = np.inf
    with pytest.raises(RuntimeError, match="longer than 100 ms"):
        server.bridge_corrupt_samples(audio)


def test_the_server_writes_16_bit_audio_with_its_peak_at_minus_one_dbfs(tmp_path):
    audio = np.stack([np.sin(np.linspace(0, 200, 48_000)) * 1.8] * 2, axis=1).astype(np.float32)
    path = tmp_path / "out.wav"
    assert server.write_wav16(audio, path) == pytest.approx(1.8, rel=1e-3)
    with wave.open(str(path), "rb") as handle:
        assert (handle.getsampwidth(), handle.getframerate(), handle.getnchannels()) == (2, 48_000, 2)
        samples = np.frombuffer(handle.readframes(handle.getnframes()), dtype="<i2")
    assert abs(samples).max() / 32767 == pytest.approx(10 ** (-1 / 20), abs=1e-3)
    assert server.audio_identity(path)["durationSeconds"] == pytest.approx(1.0)


class FakeEngine:
    real_inference = False

    def __init__(self, _models, _work):
        pass

    def generate(self, request, destination, observe):
        audio = np.stack([np.sin(np.linspace(0, 300, 48_000))] * 2, axis=1).astype(np.float32)
        server.write_wav16(audio, destination)
        return {"bpm": request["bpm"], "keyscale": request["key_scale"], "timesignature": "4", "language": "zxx"}

    def close(self):
        pass


def test_the_server_runs_one_task_end_to_end_and_never_claims_real_inference_for_a_fake(tmp_path):
    state = server.FlashState(tmp_path, tmp_path / "models", engine_factory=FakeEngine)
    state.start()
    for _ in range(200):
        if state.health()["models_initialized"]:
            break
        time.sleep(0.01)
    assert state.health()["realInference"] is False and state.health()["service"] == "ACE Music Flash API"
    task = state.submit({"prompt": "lo-fi", "lyrics": "[Instrumental]", "audio_duration": 1, "seed": 4, "model": MODEL, "bpm": 85})
    state.pending.join()
    row = json.loads(state.query([task])[0]["result"])[0]
    assert row["file"] == f"/v1/audio?artifact_id={task}" and row["metas"]["bpm"] == 85
    assert row["realInference"] is False and row["metas"]["recipe"]["steps"] == 15
    assert state.artifact(task).is_file()
    state.pending.put(None)
    # A day-old record and its audio go; an unfinished one is marked interrupted.
    registry = json.loads((tmp_path / "tasks.json").read_text())
    registry[task]["createdAt"] = time.time() - server.KEEP_SECONDS - 1
    registry["f" * 32] = {"taskId": "f" * 32, "status": 0, "stage": "queued", "progress": 0, "request": {"seed": 1},
                          "createdAt": time.time()}
    (tmp_path / "tasks.json").write_text(json.dumps(registry))
    again = server.FlashState(tmp_path, tmp_path / "models", engine_factory=FakeEngine)
    assert task not in again.tasks and not (tmp_path / "outputs" / f"{task}.wav").exists()
    assert again.tasks["f" * 32]["status"] == 2
