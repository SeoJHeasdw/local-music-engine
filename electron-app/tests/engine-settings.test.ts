import assert from "node:assert/strict";
import { test } from "node:test";
import { mkdtemp, readFile, readdir, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { ACE_MUSIC_CREDIT, isCreditUrl } from "../shared.ts";
import { ACE_EDIT_MODEL, FLASH_MODEL, defaultSettings, normalizeSettings } from "../main/settings-schema.ts";
import { loadAndMigrateSettings } from "../main/settings-storage.ts";
import { aceRepaintArgs, flashGenerationArgs, requirePlanAction } from "../main/generation-arguments.ts";

const defaults = () => defaultSettings("/tmp/songs");

test("fresh preferences make songs on Flash and edit ranges on ACE XL turbo, up to five minutes", () => {
  const settings = defaults();
  assert.equal(settings.schemaVersion, 4);
  assert.equal(settings.engine, "ace-music-flash");
  assert.equal(settings.engineBaseUrl, "http://127.0.0.1:18003");
  assert.equal(settings.editBaseUrl, "http://127.0.0.1:18001");
  assert.equal(settings.defaultVersions, 1);
  assert.equal(settings.defaultDurationSeconds, 60);
  assert.equal(normalizeSettings({ ...settings, defaultDurationSeconds: 600 }, settings).defaultDurationSeconds, 300);
  // The engines run only while a song is being made, and the models are fixed: no start or model preference.
  for (const key of ["musicModel", "ditModel", "lmModel", "aceBaseUrl", "aceAutoStart", "engineAutoStart", "repaintStrength"]) {
    assert.equal(key in settings, false);
  }
});

test("ACE preferences move to Flash for songs and keep their ACE address for range edits", () => {
  const old = { schemaVersion: 3, engine: "ace-step", projectsDir: "/tmp/personal music", engineBaseUrl: "http://127.0.0.1:18011",
    musicModel: "acestep-v15-turbo", defaultDurationSeconds: 240, defaultVersions: 4, feedbackStrength: "strong",
    assistant: { kind: "ollama", baseUrl: "http://127.0.0.1:11435", model: "local" }, lastExportDir: "/tmp/exports" };
  const snapshot = structuredClone(old);
  const result = normalizeSettings(old, defaults());
  assert.equal(result.engine, "ace-music-flash");
  assert.equal(result.engineBaseUrl, "http://127.0.0.1:18003");
  assert.equal(result.editBaseUrl, "http://127.0.0.1:18011");
  assert.equal("musicModel" in result, false);
  assert.equal(result.projectsDir, old.projectsDir);
  assert.deepEqual(result.assistant, old.assistant);
  assert.equal(result.defaultVersions, 4);
  assert.equal(result.defaultDurationSeconds, 240);
  assert.equal(result.feedbackStrength, "strong");
  assert.equal(result.lastExportDir, old.lastExportDir);
  assert.deepEqual(old, snapshot);
});

test("Music 3 and first-generation ACE preferences start on the default addresses, keeping an old ACE address", () => {
  const music3 = normalizeSettings({ schemaVersion: 2, engine: "minimax-music3", engineBaseUrl: "http://127.0.0.1:18002",
    engineAutoStart: false, musicModel: "mlx-community/MiniMax-Music3-bf16" }, defaults());
  assert.equal(music3.engineBaseUrl, "http://127.0.0.1:18003");
  assert.equal(music3.editBaseUrl, "http://127.0.0.1:18001");
  assert.equal("engineAutoStart" in music3, false);
  const first = normalizeSettings({ aceBaseUrl: "http://127.0.0.1:18999", aceAutoStart: false, ditModel: "acestep-v15-turbo",
    repaintStrength: "light" }, defaults());
  assert.equal(first.engineBaseUrl, "http://127.0.0.1:18003");
  assert.equal(first.editBaseUrl, "http://127.0.0.1:18999");
  assert.equal(first.feedbackStrength, "light");
});

test("current preferences keep loopback addresses, reject remote ones, and cannot inject a model", () => {
  const current = defaults();
  assert.equal(normalizeSettings({ ...current, engineBaseUrl: "http://localhost:18009" }, current).engineBaseUrl, "http://localhost:18009");
  assert.equal(normalizeSettings({ ...current, editBaseUrl: "http://localhost:18008" }, current).editBaseUrl, "http://localhost:18008");
  assert.equal("musicModel" in normalizeSettings({ ...current, musicModel: "acestep-v15-xl-sft" }, current), false);
  assert.throws(() => normalizeSettings({ ...current, engineBaseUrl: "http://example.com" }, current));
  assert.throws(() => normalizeSettings({ ...current, editBaseUrl: "http://example.com" }, current));
});

test("disk migration keeps the first backup per engine change and never touches project or audio data", async () => {
  const directory = await mkdtemp(path.join(tmpdir(), "engine-settings-"));
  try {
    const file = path.join(directory, "settings.json");
    const original = { schemaVersion: 3, engine: "ace-step", engineBaseUrl: "http://127.0.0.1:18001", musicModel: "acestep-v15-xl-turbo",
      projectsDir: directory, defaultDurationSeconds: 30 };
    await writeFile(file, JSON.stringify(original));
    await writeFile(path.join(directory, "project.json"), "original project");
    await writeFile(path.join(directory, "source.wav"), "original audio");
    const first = await loadAndMigrateSettings(file, defaults());
    assert.deepEqual(JSON.parse(await readFile(file, "utf8")), first);
    assert.equal(first.engine, "ace-music-flash");
    assert.deepEqual(JSON.parse(await readFile(path.join(directory, "settings-before-flash.json"), "utf8")), original);
    assert.equal(await readFile(path.join(directory, "project.json"), "utf8"), "original project");
    assert.equal(await readFile(path.join(directory, "source.wav"), "utf8"), "original audio");
    await writeFile(file, JSON.stringify({ ...original, defaultDurationSeconds: 60 }));
    await loadAndMigrateSettings(file, defaults());
    assert.deepEqual(JSON.parse(await readFile(path.join(directory, "settings-before-flash.json"), "utf8")), original);
    const migrated = JSON.parse(await readFile(file, "utf8"));
    await loadAndMigrateSettings(file, defaults());
    assert.deepEqual(JSON.parse(await readFile(file, "utf8")), migrated);
    assert.equal((await readdir(directory)).some((name) => name.endsWith(".tmp")), false);
  } finally { await rm(directory, { recursive: true, force: true }); }
});

test("songs run on Flash at its address; every repaint runs on ACE XL turbo at the edit address", () => {
  const settings = { ...defaults(), engineBaseUrl: "http://127.0.0.1:18013", editBaseUrl: "http://127.0.0.1:18011" };
  assert.deepEqual(flashGenerationArgs("/tmp/song", "41,42", settings), ["generate", "/tmp/song", "--seeds", "41,42",
    "--engine", "ace-music-flash", "--base-url", "http://127.0.0.1:18013", "--model", FLASH_MODEL]);
  assert.deepEqual(aceRepaintArgs("/tmp/song", "candidate_x", { startSeconds: 41, endSeconds: 58.256 }, "7", settings), ["repaint", "/tmp/song",
    "--engine", "ace-step", "--candidate-id", "candidate_x", "--start", "41.00", "--end", "58.26", "--seed", "7",
    "--model", ACE_EDIT_MODEL, "--base-url", "http://127.0.0.1:18011"]);
  assert.equal(ACE_EDIT_MODEL, "acestep-v15-xl-turbo");
});

test("only the ACE Music credit opens outside the app", () => {
  assert.equal(ACE_MUSIC_CREDIT.text, "ACE Music");
  assert.equal(isCreditUrl("https://acemusic.ai"), true);
  assert.equal(isCreditUrl("https://acemusic.ai/"), true);
  for (const url of ["https://acemusic.ai/other", "http://acemusic.ai/", "https://acemusic.ai.example.com/", "file:///etc/passwd", "not a url"]) {
    assert.equal(isCreditUrl(url), false, url);
  }
});

test("plans are either whole-song regeneration or a valid range repaint", () => {
  requirePlanAction({ action: "regenerate", range: null });
  requirePlanAction({ action: "repaint", range: { startSeconds: 2, endSeconds: 3 } });
  assert.throws(() => requirePlanAction({ action: "repaint", range: null }), /구간/);
  assert.throws(() => requirePlanAction({ action: "repaint", range: { startSeconds: 3, endSeconds: 3 } }), /구간/);
  assert.throws(() => requirePlanAction({ action: "repaint", range: { startSeconds: -1, endSeconds: 3 } }), /구간/);
  assert.throws(() => requirePlanAction({ action: "regenerate", range: { startSeconds: 2, endSeconds: 3 } }), /수정 방식/);
});
