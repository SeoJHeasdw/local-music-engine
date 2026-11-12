"""A version whose length ran out mid-music: how it is told from an ending, and what the listener gets."""

import wave
from pathlib import Path

import numpy as np
import pytest

from local_music_engine import auto_quality
from local_music_engine.auto_quality import quality_policy
from local_music_engine.ending import FADE_SECONDS, fade_plan, measure_ending
from local_music_engine.listening import listening_copies, master_versions
from local_music_engine.loops import loop_copies
from local_music_engine.mastering import MasteringError, master_audio
from local_music_engine.storage import ProjectStore
from local_music_engine.views import candidate_rows
from local_music_engine.workflow import generate_candidates
from test_auto_quality import Reports
from test_loop_copy import _generate as generate_bgm
from test_loop_cut import groove, write
from test_mastering import _read
from test_rhythm_workflow import structure_report
from test_workflow import FakeAceClient

RATE = 48000


def _music(seconds: float) -> np.ndarray:
    """A kick every half second, a held chord and hi-hats, as the mastering tests use."""

    t = np.arange(int(seconds * RATE)) / RATE
    kick = np.sin(2 * np.pi * 55 * t) * np.exp(-(t % 0.5) * 12)
    chord = sum(np.sin(2 * np.pi * frequency * t) for frequency in (220.0, 277.2, 329.6)) / 3
    hats = np.random.default_rng(7).standard_normal(len(t)) * np.exp(-(t % 0.25) * 60)
    return 0.2 * (0.6 * kick + 0.3 * chord + 0.1 * hats)


def _save(path: Path, mono: np.ndarray) -> Path:
    stereo = np.stack([mono, 0.9 * np.roll(mono, 24)], 1)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes((np.clip(stereo, -1, 1) * 32767).astype("<i2").tobytes())
    return path


def _silence(seconds: float) -> np.ndarray:
    return np.zeros(int(seconds * RATE))


def _song(kind: str) -> np.ndarray:
    music = _music(12.0)
    if kind == "runs to the last sample":
        return music
    if kind == "stops just before the file ends":
        return np.concatenate([music, _silence(0.4)])
    if kind == "quieter passage runs to the last sample":
        return np.concatenate([music, 0.35 * _music(1.0)])   # 9 dB down and still playing when the file ends
    if kind == "quieter passage stops before the file ends":
        return np.concatenate([music, 0.35 * _music(1.0), _silence(0.5)])
    if kind == "rings out":
        tail = _music(3.0) * np.exp(-np.arange(3 * RATE) / RATE * 2.5)
        return np.concatenate([music, tail, _silence(0.5)])
    if kind == "stops and leaves silence":
        return np.concatenate([music, _silence(3.0)])
    if kind == "pause and a last hit":
        return np.concatenate([music, _silence(0.3), _music(0.3), _silence(0.6)])
    raise AssertionError(kind)


@pytest.mark.parametrize(("kind", "state", "stop"), [
    ("runs to the last sample", "cut_off", 12.0),
    ("stops just before the file ends", "cut_off", 12.0),
    ("quieter passage runs to the last sample", "cut_off", 13.0),
    ("quieter passage stops before the file ends", "natural", None),
    ("rings out", "natural", None),
    ("stops and leaves silence", "abrupt_stop", 12.0),
    ("pause and a last hit", "natural", None),
])
def test_only_music_that_runs_into_the_end_of_the_file_is_cut_off(tmp_path: Path, kind: str, state: str, stop: float | None) -> None:
    ending = measure_ending(_save(tmp_path / "version.wav", _song(kind)))
    assert ending["state"] == state
    if stop is not None:
        assert abs(ending["playingEndSeconds"] - stop) <= 0.05 and ending["decaySeconds"] <= 0.05
    plan = fade_plan(ending, RATE)
    if state != "cut_off":
        assert plan is None
        return
    # A quarter of twelve or thirteen seconds of music is less than the usual four.
    assert plan["seconds"] == stop / 4 < FADE_SECONDS and plan["endSeconds"] == ending["playingEndSeconds"]
    assert plan["startFrame"] + plan["frames"] == round(plan["endSeconds"] * RATE)


def test_a_long_song_fades_for_four_seconds_and_a_clip_too_short_to_judge_is_left() -> None:
    ending = {"state": "cut_off", "playingEndSeconds": 119.65}
    assert fade_plan(ending, RATE) == {"startFrame": round(115.65 * RATE), "frames": 4 * RATE, "startSeconds": 115.65,
                                       "endSeconds": 119.65, "seconds": 4.0, "curve": "hsin"}


def test_a_clip_shorter_than_the_stretch_it_is_judged_on_is_unknown(tmp_path: Path) -> None:
    assert measure_ending(_save(tmp_path / "short.wav", _music(1.5)))["state"] == "unknown"
    assert measure_ending(_save(tmp_path / "silent.wav", _silence(6.0)))["state"] == "unknown"


def test_the_copy_of_a_cut_off_version_fades_out_and_is_otherwise_the_same_copy(tmp_path: Path) -> None:
    source = _save(tmp_path / "version.wav", _song("stops just before the file ends"))
    seconds = 12.4
    faded = master_audio(source, tmp_path / "faded.wav", channels=2, sample_rate=RATE, duration_seconds=seconds)
    fade = faded["ending"]["fade"]
    assert faded["ending"]["state"] == "cut_off" and faded["ending"]["fadeRequested"] is True
    assert fade["startSeconds"] == 9.0 and "afade=t=out" in faded["chain"]
    kept = master_audio(source, tmp_path / "kept.wav", channels=2, sample_rate=RATE, duration_seconds=seconds, fade_ending=False)
    assert kept["ending"]["state"] == "cut_off" and kept["ending"]["fade"] is None and kept["ending"]["fadeRequested"] is False
    assert "afade" not in kept["chain"]
    # The song's level is found without the fade, so the faded copy is only as much quieter as its tail.
    assert faded["driveDb"] == kept["driveDb"] and abs(kept["output"]["integratedLufs"] - kept["targetLufs"]) <= 0.5
    assert 0 < kept["output"]["integratedLufs"] - faded["output"]["integratedLufs"] < 1.5
    assert faded["output"]["truePeakDbtp"] <= kept["output"]["truePeakDbtp"] <= -1.0
    _, with_fade = _read(tmp_path / "faded.wav")
    _, without = _read(tmp_path / "kept.wav")
    start, end = fade["startFrame"], fade["startFrame"] + fade["frames"]
    assert with_fade.shape == without.shape
    # Up to the fade the two copies are the same samples; after it the faded one is silent.
    assert np.array_equal(with_fade[:start], without[:start])
    assert not with_fade[end:].any() and np.abs(without[end - RATE // 10:end]).max() > 0.1
    level = lambda audio: 10 * np.log10(np.mean(audio ** 2) + 1e-12)  # noqa: E731
    middle = slice(start + (end - start) // 2 - RATE // 4, start + (end - start) // 2 + RATE // 4)
    last = slice(end - RATE // 4, end)
    assert -8 < level(with_fade[middle]) - level(without[middle]) < -4    # half-way down a half-sine is -6 dB
    assert level(with_fade[last]) - level(without[last]) < -25


def test_an_ending_that_rings_out_is_mastered_without_a_fade(tmp_path: Path) -> None:
    source = _save(tmp_path / "version.wav", _song("rings out"))
    report = master_audio(source, tmp_path / "copy.wav", channels=2, sample_rate=RATE, duration_seconds=15.5)
    assert report["ending"]["state"] == "natural" and report["ending"]["fade"] is None and "afade" not in report["chain"]


def test_an_unreadable_version_fails_as_mastering_does(tmp_path: Path) -> None:
    source = _save(tmp_path / "version.wav", _music(6.0))
    source.write_bytes(source.read_bytes()[:-1])  # the last frame is cut in half
    with pytest.raises(MasteringError):
        master_audio(source, tmp_path / "copy.wav", channels=2, sample_rate=RATE, duration_seconds=6.0)
    assert not (tmp_path / "copy.wav").exists()


class CutOffGroove(FakeAceClient):
    """Four intro bars and twenty groove bars at 120 BPM that are still playing when the file ends."""

    def download(self, file_path, destination):
        destination.parent.mkdir(parents=True, exist_ok=True)
        samples = groove("iiii" + "g" * 20, bpm=120)
        write(destination, samples[:len(samples) - RATE])  # drop the second of silence the helper appends


@pytest.fixture
def cut_off_bgm(tmp_path, monkeypatch) -> ProjectStore:
    monkeypatch.setattr(auto_quality, "analyze_music_structure", lambda path, **kwargs: structure_report())
    FakeAceClient.submitted, FakeAceClient.fail_seeds = [], set()
    store = ProjectStore.initialize(tmp_path / "song", title="배경", lyrics="[Instrumental]", style_prompt="lofi hip hop",
                                    target_duration_seconds=48, bpm=120, time_signature="4", purpose="bgm")
    policy = quality_policy("audio", max_attempts=1)
    policy.pop("diagnosticsVersion")
    generate_candidates(store.root, seeds=[1], client_factory=CutOffGroove, quality=policy, quality_backend=Reports(),
                        engine="ace-step")
    return store


def _version(project):
    return next(candidate for candidate in project["candidates"] if candidate.get("parentCandidateId"))


def test_the_listener_is_told_about_the_fade_and_the_loop_stays_clear_of_it(cut_off_bgm) -> None:
    project = cut_off_bgm.load()
    version = _version(project)
    copy = listening_copies(project)[version["artifactId"]]
    fade = copy["mastering"]["ending"]["fade"]
    assert copy["mastering"]["ending"]["state"] == "cut_off" and fade["startSeconds"] == 44.0 and fade["seconds"] == 4.0
    row = next(row for row in candidate_rows(cut_off_bgm, project) if row["candidateId"] == version["candidateId"])
    assert row["endingFade"] == {"startSeconds": 44.0, "endSeconds": 48.0, "seconds": 4.0}
    # The version itself still runs into the end of its file.
    source = cut_off_bgm.resolve_artifact(cut_off_bgm.find_by_id(project, "artifacts", "artifactId", version["artifactId"]))
    assert measure_ending(source)["state"] == "cut_off"
    loop = loop_copies(project)[copy["artifactId"]]["loop"]
    assert loop["usableEndSeconds"] == 44.0
    # The loop, and what is read just after its end to join and check the seam, lie before the fade.
    assert loop["endSeconds"] + 0.3 <= 44.0 and loop["bars"] == 16
    assert "mastering_gain_differs" not in loop["warnings"]


def test_keeping_the_ending_is_a_choice_that_stays_until_it_is_changed(cut_off_bgm) -> None:
    version = _version(cut_off_bgm.load())
    first = listening_copies(cut_off_bgm.load())[version["artifactId"]]
    kept_id = master_versions(cut_off_bgm.root, fade_ending=False)["listeningArtifactIds"][version["candidateId"]]
    project = cut_off_bgm.load()
    kept = listening_copies(project)[version["artifactId"]]
    assert kept["artifactId"] == kept_id != first["artifactId"]
    assert kept["mastering"]["ending"]["fade"] is None and kept["mastering"]["ending"]["fadeRequested"] is False
    assert cut_off_bgm.find_by_id(project, "artifacts", "artifactId", first["artifactId"])["retired"]["supersededBy"] == kept_id
    assert next(row for row in candidate_rows(cut_off_bgm, project) if row["candidateId"] == version["candidateId"])["endingFade"] is None
    # Asking for nothing in particular keeps the copy and the choice it was made with.
    assert master_versions(cut_off_bgm.root)["listeningArtifactIds"][version["candidateId"]] == kept_id
    assert len(cut_off_bgm.load()["artifacts"]) == len(project["artifacts"])
    faded_id = master_versions(cut_off_bgm.root, fade_ending=True)["listeningArtifactIds"][version["candidateId"]]
    faded = listening_copies(cut_off_bgm.load())[version["artifactId"]]
    assert faded["artifactId"] == faded_id != kept_id and faded["mastering"]["ending"]["fade"]["startSeconds"] == 44.0


def test_a_choice_about_the_ending_leaves_the_copies_it_would_not_change(tmp_path, monkeypatch) -> None:
    store = generate_bgm(tmp_path / "song", monkeypatch)  # its groove stops before a bar of silence
    project = store.load()
    copy = listening_copies(project)[_version(project)["artifactId"]]
    assert copy["mastering"]["ending"]["state"] == "abrupt_stop" and copy["mastering"]["ending"]["fade"] is None
    assert master_versions(store.root, fade_ending=False)["listeningArtifactIds"] == {_version(project)["candidateId"]: copy["artifactId"]}
    assert len(store.load()["artifacts"]) == len(project["artifacts"])
