// Contract between the Electron main process and the renderer. The renderer never sees
// a file path it can act on: songs, versions and exports are addressed by ids that main
// resolves against the projects it listed itself.

export type ReviewStatus = "unreviewed" | "listened" | "approved" | "rejected";
export type Strength = "light" | "medium" | "strong";
export type TimeRange = { startSeconds: number; endSeconds: number };

export type ProductionRuleSelection = { version: 1; presetId: string | null; ruleIds: string[] };
export type ProductionRule = {
  id: string;
  label: string;
  description: string;
  caption: string;
  instrumentalCaption?: string | null;
  shortCaption?: string | null;
  shortInstrumentalCaption?: string | null;
};
export type ProductionPreset = {
  id: string;
  label: string;
  description: string;
  caption: string;
  bpm: number | null;
  keyScale: string | null;
  timeSignature: string | null;
  ruleIds: string[];
};
// What a song is for when that changes how it is made: a BGM song is an instrumental that
// also gets a seamless loop cut on its bars.
export type SongPurpose = "bgm";
export type ProductionPurpose = { id: SongPurpose; label: string; description: string; caption: string };
export type ProductionCatalog = { version: 1; presets: ProductionPreset[]; rules: ProductionRule[]; purposes?: ProductionPurpose[]; captionBudgetCharacters?: number; captionBudgetScope?: "api_prompt_character_limit" | "guidance_advisory"; captionTokenBudgetMeasured?: boolean };
export type ProductionSnapshot = {
  version: 1;
  selection: ProductionRuleSelection;
  baseStylePrompt: string;
  preset: ProductionPreset | null;
  rules: ProductionRule[];
  appliedCaptions: string[];
  appliedRuleIds: string[];
  skippedRuleIds: string[];
  inputMetas: Record<string, unknown>;
  songPlan?: SongPlanResult;
  purpose?: { id: SongPurpose; caption: string };
};

export type SongPlanInput = {
  lyrics: string;
  durationSeconds: number;
  bpm: number | null;
  timeSignature: string | null;
  presetId: string | null;
  development: boolean;
  breathing: boolean;
  instrumental: boolean;
};
export type SongPlanResult = {
  version: 1;
  lyricsOriginal: string;
  lyricsPrepared: string;
  changes: Array<{ kind: "line-break" | "section-guidance"; lineIndex: number; before: string; after: string }>;
  arrangement: Array<{ label: string; bars: number; startSeconds: number; endSeconds: number; energy: number; instruments: string[]; guidance: string }>;
  phrases: Array<{ section: string | null; lineIndex: number; phraseIndex: number; text: string; syllables: number; syllableMethod: "hangul-exact+english-heuristic"; estimatedBars: number; breathAfterBeats: number; targetSyllables: number }>;
  warnings: string[];
  timing: { bpm: number; timeSignature: string; quarterBeatsPerBar: number; secondsPerBar: number; estimatedTotalBars: number; bpmBeatUnit: "quarter-note" };
  options: { presetId: string | null; instrumental: boolean; development: boolean; breathing: boolean };
  guidance: string[];
};

export type RegenerateSongInput = {
  songId: string;
  versionId: string;
  stylePrompt?: string;
  lyrics?: string;
  versions: number;
};

export type Finding = {
  findingId: string;
  check: string;
  severity: "info" | "warning" | "failure";
  message: string;
  observed: Record<string, unknown>;
  threshold: Record<string, unknown>;
  startSeconds: number | null;
  endSeconds: number | null;
};

export type Review = {
  status: ReviewStatus;
  rating: number | null;
  notes: Array<{ text: string; createdAt: string }>;
  updatedAt: string | null;
};

export type RhythmDiagnosticSource = {
  kind: "isolated_percussion" | "percussive_estimate" | "synthetic_percussion" | "separated_accompaniment" | "separated_instrumental" | "synthetic_accompaniment" | "separated_vocal" | "synthetic_vocal" | "full_mix_pcm";
  method: string;
  reliability: number;
};

export type RhythmDiagnosticCheck = {
  status: "observed" | "needs_review" | "unknown";
  reason: string;
  source: RhythmDiagnosticSource | null;
  vocalSource?: RhythmDiagnosticSource | null;
  observed: Record<string, unknown>;
};

export type RhythmDiagnosticEvent = {
  check: "beat_timing_instability_suspected" | "backing_dropout_suspected" | "possible_arrangement_break" | "percussive_gap_observed" | "mix_dropout_suspected"
    | "repeated_hit_timing_shift_suspected" | "smooth_timing_change_observed";
  category: "beat_timing" | "percussion_gap" | "backing_dropout" | "arrangement_break" | "mix_dropout";
  severity: "warning" | "info";
  confidence: number;
  startSeconds: number;
  endSeconds: number;
  evidenceStatus: "suspected" | "observed" | "intent_unknown" | "consistent_with_declared_silence";
  message: string;
  observed: Record<string, unknown>;
  threshold: Record<string, unknown>;
  retryEligible: false;
};

export type RhythmDiagnostics = {
  version: "rhythm-diagnostics-v1" | "rhythm-diagnostics-v2" | "rhythm-diagnostics-v3" | "rhythm-diagnostics-v4";
  status: "observed" | "needs_review" | "unknown";
  durationSeconds: number | null;
  checks: { beatTiming: RhythmDiagnosticCheck; backingContinuity: RhythmDiagnosticCheck; mixContinuity?: RhythmDiagnosticCheck; hitTiming?: RhythmDiagnosticCheck };
  events: RhythmDiagnosticEvent[];
  findings: RhythmDiagnosticEvent[];
  limitations: string[];
  confidenceMeaning?: string;
  eventsTruncated?: boolean;
  totalEventCount?: number;
  omittedEventCount?: number;
  omittedWarningCount?: number;
};

export type RhythmQuality = {
  status: "observed" | "needs_review" | "unknown";
  measuredArtifactSha256?: string;
  requestedBpm: number | null;
  estimatedBpm: number | null;
  confidence: number;
  diagnostics?: RhythmDiagnostics | null;
  segments: Array<{ startSeconds: number; endSeconds: number; estimatedBpm: number | null; confidence: number }>;
  meter: {
    status: "projected" | "unknown";
    timeSignature: string | null;
    quarterNotesPerBar: number | null;
    caveat: string;
  };
  frameSeries: { columns: string[]; points: Array<Array<number | null>>; analysisHopSeconds: number; analysisWindowSeconds?: number; intervalSeconds: number };
  findings: Array<{
    check: string;
    severity: "warning" | "info";
    message: string;
    startSeconds?: number | null;
    endSeconds?: number | null;
    value?: unknown;
    observed?: Record<string, unknown>;
    threshold?: Record<string, unknown>;
    confidence?: number;
    retryEligible?: false;
  }>;
};

export type AutomaticQuality = {
  complete?: boolean;
  status: "passed" | "attention" | "unknown";
  summary: string;
  attempt: number;
  maxAttempts: number;
  originalSeed: number;
  groupId?: string;
  preferred: boolean;
  score: number | null;
  retryReasons: string[];
  audio: Record<string, unknown>;
  lyrics: {
    status: "pass" | "warning" | "unknown" | "not_applicable";
    orderedCoverage?: number | null;
    koreanCER?: number | null;
    englishWER?: number | null;
    [key: string]: unknown;
  };
  processing: Record<string, unknown> | null;
  /** Why the played copy could not be tidied; this version is then the checked original. */
  finishingError?: string;
  /** Set on a take whose unsung lines were repainted during generation, and on each such attempt. */
  repair?: {
    ofCandidateId: string; attempt: number; maxAttempts: number; strength?: string;
    section: string; lineCount: number; firstLine: string; range: TimeRange;
    accepted?: boolean; rejectedBecause?: string[];
  };
  preparation?: { requestedDurationSeconds?: number; effectiveDurationSeconds?: number; changes?: string[] };
  observation?: { loudness?: Record<string, unknown>; separation?: Record<string, unknown>; [key: string]: unknown };
  rhythm?: RhythmQuality | null;
};

export type EditSplice = {
  /** true: every sample outside ``changedRange`` is the edited version's own. */
  applied: boolean;
  reason?: string | null;
  changedRange?: TimeRange | null;
  gainDb?: number | null;
  peakReductionDb?: number | null;
};

/** The seamless loop of a BGM version, or why it has none. */
export type VersionLoop =
  | { status: "ready"; startSeconds: number; endSeconds: number; durationSeconds: number; bars: number; bpm: number;
      sampleRate: number; barSource: "kick" | "beats"; warnings: string[]; audioUrl: string }
  | { status: "none" | "failed" | "missing"; code: string; reason: string };

export type Version = {
  id: string;
  kind: "full" | "edit" | "cover";
  parentId: string | null;
  editRange: TimeRange | null;
  seed: number | null;
  durationSeconds: number | null;
  isFinal: boolean;
  fileOk: boolean;
  fileMessage: string;
  review: Review;
  findings: Finding[];
  stylePrompt: string;
  lyrics: string;
  model: string | null;
  bpm: number | null;
  keyScale: string | null;
  repaintStrength: number | null;
  instruction: string | null;
  feedbackId: string | null;
  createdAt: string | null;
  audioUrl: string | null;
  waveform: number[];
  quality?: AutomaticQuality | null;
  /** How an edit was joined to the version it edits. */
  splice?: EditSplice | null;
  /** The fade-out the played file was given because the version's length ran out mid-music. */
  endingFade?: { startSeconds: number; endSeconds: number; seconds: number } | null;
  recommended?: boolean;
  baseStylePrompt?: string;
  productionRules?: ProductionSnapshot | null;
  coverStrength?: number | null;
  songPlan?: SongPlanResult | null;
  coverSource?: { candidateId: string; artifactId: string; sha256: string; bytes: number; durationSeconds: number } | null;
  lyricsOriginal?: string;
  purpose?: SongPurpose | null;
  loop?: VersionLoop | null;
};

export type TagChange = { op: "add" | "remove"; term: string; label?: string };

export type Plan = {
  action: "repaint" | "regenerate";
  summary: string;
  stylePrompt: string;
  baseStylePrompt: string;
  lyrics: string | null;
  bpm: number | null;
  range: TimeRange | null;
  strength: Strength;
  versions: number;
  changes: TagChange[];
  assistant: "rules" | "llm";
  assistantModel: string | null;
  understood: boolean;
  notes: string[];
  candidateId: string;
};

export type FeedbackRecord = {
  feedbackId: string;
  candidateId: string | null;
  text: string;
  range: TimeRange | null;
  plan: Plan | null;
  jobId: string;
  createdAt: string;
};

export type JobView = {
  jobId: string;
  kind: "candidate-batch" | "cover-batch" | "repaint-candidate" | "export";
  status: "queued" | "running" | "succeeded" | "partial" | "failed" | "cancelling" | "cancelled" | "interrupted";
  stage: string | null;
  progress: number;
  error: string | null;
  outputCleanupErrors?: string[];
  createdAt: string | null;
  startedAt: string | null;
  finishedAt: string | null;
  feedbackId: string | null;
  resultRefs: string[];
  seeds?: number[];
  succeeded?: number;
  failed?: number;
  reused?: number;
  failures?: Array<{ seed: string; error: string; stage?: string }>;
  parentCandidateId?: string;
  candidateId?: string;
  resumeOfJobId?: string | null;
  resumedByJobId?: string | null;
  canResume?: boolean;
  // The engine a stopped batch resumes on: the one it was made with.
  engine?: string;
  resumeBlockedReason?: string | null;
};

export type ExportVariant = "song" | "loop";

export type ExportView = {
  artifactId: string;
  candidateId: string | null;
  variant: ExportVariant;
  createdAt: string | null;
  exists: boolean;
  externalPath: string | null;
  externalExists: boolean;
};

export type SongInputs = {
  lyrics: string;
  stylePrompt: string;
  durationSeconds: number;
  structure: string | null;
  bpm: number | null;
  keyScale: string | null;
  timeSignature: string | null;
  productionRules?: ProductionRuleSelection | null;
  purpose?: SongPurpose | null;
};

export type Song = {
  songId: string;
  title: string;
  folderName: string;
  folderPath: string;
  createdAt: string | null;
  updatedAt: string | null;
  inputs: SongInputs;
  finalVersionId: string | null;
  recommendedVersionId?: string | null;
  canUndoFinal: boolean;
  generationActive: boolean;
  versions: Version[];
  feedback: FeedbackRecord[];
  jobs: JobView[];
  exports: ExportView[];
};

export type SongState = {
  status: "none" | "ready" | "error";
  song: Song | null;
  error?: string;
};

export type SongSummary = {
  songId: string;
  title: string;
  folderName: string;
  createdAt: string | null;
  updatedAt: string | null;
  stylePrompt: string;
  durationSeconds: number | null;
  instrumental: boolean;
  purpose: SongPurpose | null;
  versionCount: number;
  editCount: number;
  liked: number;
  reviewed: number;
  hasFinal: boolean;
  exported: boolean;
  running: boolean;
  external: boolean;
  error: string | null;
};

export type TaskKind = "generate" | "repaint" | "resume" | "cover";

export type ActiveTask = {
  kind: TaskKind;
  songId: string;
  songTitle: string;
  label: string;
  stage: string;
  detail: string;
  progress: number;
  done: number;
  total: number;
  startedAt: number;
  cancelling: boolean;
};

export type TaskOutcome = {
  kind: TaskKind;
  songId: string;
  songTitle: string;
  ok: boolean;
  cancelled: boolean;
  message: string;
  newVersionIds: string[];
  recommendedVersionId?: string | null;
};

export type EngineState =
  | "checking"
  | "offline"
  | "starting"
  | "ready"
  | "failed"
  | "missing";

export type EngineStatus = {
  state: EngineState;
  detail: string;
  baseUrl: string;
  // The engine that answered: Flash makes songs, ACE-Step edits ranges. Off reports Flash.
  engine: MusicEngine;
  models: { music: string | null; lm: string | null };
  capabilities: EngineCapabilities;
  maxDurationSeconds: number;
  since: number;
};

export type AssistantKind = "rules" | "ollama" | "openai";

export type EngineCapabilities = { text2music: boolean; cover: boolean; repaint: boolean; referenceAudio: boolean };

export type MusicEngine = "ace-music-flash" | "ace-step";

// The license of the Flash weights asks for this credit, linked, where music is made.
export const ACE_MUSIC_CREDIT = { text: "ACE Music", url: "https://acemusic.ai/" } as const;

export function isCreditUrl(value: string): boolean {
  try {
    return new URL(value).href === ACE_MUSIC_CREDIT.url;
  } catch {
    return false;
  }
}

export type Settings = {
  schemaVersion: 4;
  engine: "ace-music-flash";
  projectsDir: string;
  // ACE Music Flash: new songs and new versions.
  engineBaseUrl: string;
  // ACE-Step XL turbo: range edits, whichever engine made the version.
  editBaseUrl: string;
  defaultVersions: number;
  defaultDurationSeconds: number;
  feedbackStrength: Strength;
  assistant: { kind: AssistantKind; baseUrl: string; model: string };
  lastExportDir: string | null;
};

export type RuleHint = { key: string; label: string; example: string; local: boolean };

export type AppInfo = {
  version: string;
  engineRoot: string;
  dataDir: string;
};

export type Bootstrap = {
  settings: Settings;
  engine: EngineStatus;
  songs: SongSummary[];
  song: SongState;
  task: ActiveTask | null;
  rules: RuleHint[];
  productionCatalog?: ProductionCatalog;
  info: AppInfo;
};

export type CreateSongInput = {
  title: string;
  stylePrompt: string;
  lyrics: string;
  durationSeconds: number;
  versions: number;
  bpm: number | null;
  keyScale: string | null;
  timeSignature: string | null;
  productionRules?: ProductionRuleSelection;
  purpose?: SongPurpose;
};

export type DraftResult = {
  title: string | null;
  stylePrompt: string;
  lyrics: string;
  durationSeconds: number | null;
  bpm: number | null;
  keyScale: string | null;
  timeSignature: string | null;
  source: "llm" | "engine" | "rules";
  sourceModel: string | null;
  notes: string[];
};

export type PlanInput = {
  songId: string;
  versionId: string;
  feedback: string;
  range: TimeRange | null;
  strength: Strength;
  versions: number;
};

export type ReviewInput = {
  songId: string;
  versionId: string;
  status: ReviewStatus;
  rating?: number | null;
  note?: string;
};

export type ReviseInput = {
  songId: string;
  title?: string;
  stylePrompt?: string;
  lyrics?: string;
  durationSeconds?: number;
  bpm?: number | null;
};

export type RevealTarget =
  | { kind: "version"; versionId: string }
  | { kind: "song"; songId: string }
  | { kind: "export"; artifactId: string }
  | { kind: "songs-dir" }
  | { kind: "engine-log" };

export type ExportResult = { state: SongState; path: string };

export type MusicEvent =
  | { type: "engine"; engine: EngineStatus }
  | { type: "task"; task: ActiveTask | null }
  | { type: "task-finished"; outcome: TaskOutcome }
  | { type: "song"; songId: string; song: SongState }
  | { type: "songs"; songs: SongSummary[] }
  // Full screen hides the traffic lights, so the sidebar controls can move left.
  | { type: "window"; fullscreen: boolean };

export type MusicAppApi = {
  bootstrap(): Promise<Bootstrap>;
  listSongs(): Promise<SongSummary[]>;
  openSong(songId: string): Promise<SongState | null>;
  openSongFolder(): Promise<SongState | null>;
  closeSong(songId: string): Promise<SongState>;
  createSong(input: CreateSongInput): Promise<SongState>;
  refreshSong(songId: string): Promise<SongState>;
  review(input: ReviewInput): Promise<SongState>;
  setFinal(songId: string, versionId: string): Promise<SongState>;
  undoFinal(songId: string): Promise<SongState>;
  exportFinal(songId: string, variant?: ExportVariant): Promise<ExportResult | null>;
  revise(input: ReviseInput): Promise<SongState>;
  draft(query: string, instrumental: boolean, durationSeconds: number, productionRules?: ProductionRuleSelection, vocalLanguage?: "ko" | "en"): Promise<DraftResult>;
  songPlan(input: SongPlanInput): Promise<SongPlanResult>;
  regenerateSong(input: RegenerateSongInput): Promise<SongState>;
  plan(input: PlanInput): Promise<Plan>;
  applyPlan(songId: string, plan: Plan, feedbackText: string): Promise<SongState>;
  generateMore(songId: string, count: number): Promise<SongState>;
  resume(songId: string, jobId: string): Promise<SongState>;
  cancelTask(songId: string, startedAt: number): Promise<void>;
  reveal(target: RevealTarget): Promise<void>;
  saveSettings(partial: Partial<Settings>): Promise<Settings>;
  pickProjectsDir(): Promise<Settings>;
  listAssistantModels(kind: AssistantKind, baseUrl: string): Promise<string[]>;
  checkEngine(): Promise<EngineStatus>;
  onEvent(listener: (event: MusicEvent) => void): () => void;
};
