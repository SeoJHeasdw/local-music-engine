import path from "node:path";
import type { AssistantKind, Settings, Strength } from "../shared.ts";
import { requireLoopbackUrl } from "./files.ts";

// New songs and versions run on Flash; range edits on ACE-Step XL turbo (docs/DECISIONS.md).
export const FLASH_MODEL = "ace-music-v1-flash";
export const FLASH_BASE_URL = "http://127.0.0.1:18003";
export const ACE_EDIT_MODEL = "acestep-v15-xl-turbo";
export const ACE_LM_MODEL = "acestep-5Hz-lm-4B";
export const ACE_BASE_URL = "http://127.0.0.1:18001";
// Flash accepts 10 minutes and ACE longer songs; the app offers what it has measured on the 96 GB Mac.
export const MAX_DURATION = 300;

export function defaultSettings(projectsDir: string): Settings {
  return {
    schemaVersion: 4, engine: "ace-music-flash", projectsDir,
    engineBaseUrl: FLASH_BASE_URL, editBaseUrl: ACE_BASE_URL,
    defaultVersions: 1, defaultDurationSeconds: 60, feedbackStrength: "medium",
    assistant: { kind: "rules", baseUrl: "http://127.0.0.1:11434", model: "" }, lastExportDir: null,
  };
}

const clamp = (value: unknown, min: number, max: number, fallback: number) => {
  const number = Number(value);
  return Number.isFinite(number) ? Math.min(max, Math.max(min, Math.round(number))) : fallback;
};

export function isCurrentSettings(raw: Record<string, unknown>): boolean {
  return raw.schemaVersion === 4 && raw.engine === "ace-music-flash";
}

// Version 1 ran ACE (aceBaseUrl/ditModel), version 2 Music 3 on another port, version 3 ACE
// (engineBaseUrl) with a DiT picker. An ACE address carries over to range edits; new songs
// start on Flash's address. Project files and existing audio never pass through this path.
export function normalizeSettings(raw: Record<string, unknown>, base: Settings): Settings {
  const current = isCurrentSettings(raw);
  const fromAceV3 = !current && raw.schemaVersion === 3 && raw.engine === "ace-step";
  const fromAceV1 = !current && !fromAceV3 && raw.schemaVersion !== 2 && raw.engine !== "minimax-music3";
  const assistantRaw = raw.assistant && typeof raw.assistant === "object" && !Array.isArray(raw.assistant)
    ? raw.assistant as Record<string, unknown> : {};
  const kind = (["rules", "ollama", "openai"] as const).includes(assistantRaw.kind as AssistantKind)
    ? assistantRaw.kind as AssistantKind : base.assistant.kind;
  const strengthValue = raw.feedbackStrength ?? raw.repaintStrength;
  const strength = (["light", "medium", "strong"] as const).includes(strengthValue as Strength)
    ? strengthValue as Strength : base.feedbackStrength;
  const projectsDir = typeof raw.projectsDir === "string" && path.isAbsolute(raw.projectsDir)
    ? path.normalize(raw.projectsDir) : base.projectsDir;
  const songUrl = current ? raw.engineBaseUrl : undefined;
  const editUrl = current ? raw.editBaseUrl : fromAceV3 ? raw.engineBaseUrl : fromAceV1 ? raw.aceBaseUrl : undefined;
  return {
    schemaVersion: 4, engine: "ace-music-flash", projectsDir,
    engineBaseUrl: songUrl === undefined ? (current ? base.engineBaseUrl : FLASH_BASE_URL) : requireLoopbackUrl(songUrl, "음악 엔진"),
    editBaseUrl: editUrl === undefined ? (current ? base.editBaseUrl : ACE_BASE_URL) : requireLoopbackUrl(editUrl, "구간 수정 엔진"),
    defaultVersions: clamp(raw.defaultVersions, 1, 4, base.defaultVersions),
    defaultDurationSeconds: clamp(raw.defaultDurationSeconds, 10, MAX_DURATION, base.defaultDurationSeconds),
    feedbackStrength: strength,
    assistant: {
      kind,
      baseUrl: assistantRaw.baseUrl === undefined ? base.assistant.baseUrl : requireLoopbackUrl(assistantRaw.baseUrl, "도우미 LLM"),
      model: typeof assistantRaw.model === "string" ? assistantRaw.model.trim().slice(0, 200) : base.assistant.model,
    },
    lastExportDir: typeof raw.lastExportDir === "string" && path.isAbsolute(raw.lastExportDir)
      ? raw.lastExportDir : raw.lastExportDir === null ? null : base.lastExportDir,
  };
}
