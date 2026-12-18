import assert from "node:assert/strict";
import { test } from "node:test";
import { humanizeError } from "../main/cli.ts";

test("a generation refused for a running service job says to wait for it", () => {
  assert.equal(
    humanizeError("error: LaneBusy: the music engine service is running a job; try again when it finishes"),
    "음악 엔진 작업 서비스가 맡은 일을 하는 중이에요. 끝난 뒤 다시 시도하세요.",
  );
});

test("a run that could not bring ACE up says why, not to switch the engine on", () => {
  assert.match(humanizeError("error: AceApiError: ACE engine did not start (exit 1): ACE runtime is missing. Run ./scripts/bootstrap_ace.sh first."),
    /설치되지 않았어요/);
  assert.match(humanizeError("error: AceApiError: ACE engine did not start (exit 1): Traceback"), /엔진을 켜지 못했어요/);
  assert.match(humanizeError("error: AceUnavailable: ACE API unavailable: [Errno 61] Connection refused"), /연결이 끊겼어요/);
  for (const raw of ["ACE engine did not start", "ACE API unavailable", "ACE server has DiT x loaded, not the requested y"]) {
    assert.doesNotMatch(humanizeError(raw), /엔진을 켠 뒤|켜세요/);
  }
});

test("a run that could not bring Flash up, or a request Flash would cut, says what to do", () => {
  assert.match(humanizeError("error: AceServerError: Flash engine did not start (exit 1): Flash runtime is missing. Run ./scripts/bootstrap_flash.sh first."),
    /ACE Music Flash가 아직 설치되지 않았어요.*bootstrap_flash\.sh/);
  assert.match(humanizeError("error: AceServerError: Flash engine did not start (exit 1): Weights do not match flash-weights.json"),
    /고정된 판본과 달라요/);
  assert.match(humanizeError("error: AceServerError: Flash engine did not finish loading within 900s: x"), /엔진을 켜지 못했어요/);
  assert.match(humanizeError("error: AceUnavailable: Flash API unavailable: [Errno 61] Connection refused"), /연결이 끊겼어요/);
  assert.match(humanizeError("error: ValueError: the style and lyrics must fit 4096 characters together for Flash; shorten the lyrics or the style"),
    /4096자 안으로/);
  assert.match(humanizeError("error: AceServerError: Flash server is not ready with the requested model ace-music-v1-flash; engine/model health must match"),
    /모델이 요청과 달라요/);
});
