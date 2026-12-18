import { access, stat } from "node:fs/promises";
import path from "node:path";
import type { EngineStatus, MusicEngine } from "../shared.ts";
import { aceAuthHeaders } from "./ace-auth.ts";
import { MemoryHandoff } from "./handoff.ts";
import { acePython, aceServer, engineRoot, flashPython, flashServer } from "./paths.ts";
import { ACE_EDIT_MODEL, ACE_LM_MODEL, FLASH_MODEL, MAX_DURATION } from "./settings-schema.ts";

type Health = {
  status?: "ok" | "error";
  stage?: string;
  service?: string;
  engine?: string;
  models_initialized?: boolean;
  llm_initialized?: boolean;
  loaded_model?: string | null;
  loaded_lm_model?: string | null;
};

export type EngineUrls = { songs: string; edits: string };

// Flash makes new songs and versions; ACE-Step XL turbo edits ranges. Each runs only while
// its run needs it, so at most one answers. Cover stays a CLI feature; the app does not offer it.
const SERVICES: Record<MusicEngine, string> = { "ace-music-flash": "ACE Music Flash API", "ace-step": "ACE-Step API" };
const NAMES: Record<MusicEngine, string> = { "ace-music-flash": "ACE Music Flash", "ace-step": "ACE-Step" };
const OFF_DETAIL = "곡을 만들 때 켜고, 다 만들면 꺼서 메모리를 돌려줘요.";

// The generation run writes the log of the server it starts (src/local_music_engine/ace_runtime.py).
export const engineLogFiles = [
  path.join(engineRoot, ".runtime", "logs", "flash-server.log"),
  path.join(engineRoot, ".runtime", "logs", "ace-server.log"),
];

export type EngineDependencies = {
  fetch: typeof fetch;
  installed(): Promise<unknown>;
  authHeaders(): Promise<Record<string, string>>;
  pause(milliseconds: number): Promise<void>;
};

const defaultDependencies: EngineDependencies = {
  fetch: (...args) => fetch(...args),
  installed: async () => {
    const missing = [];
    for (const [name, files] of [["bootstrap_flash.sh", [flashPython, flashServer]], ["bootstrap_ace.sh", [acePython, aceServer]]] as const) {
      try { for (const file of files) await access(file); } catch { missing.push(name); }
    }
    if (missing.length) throw new Error(missing.join(", "));
  },
  authHeaders: aceAuthHeaders,
  pause: (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds)),
};

// An engine runs only while a song is being made or edited: the run (the CLI this app starts)
// brings it up and the server stops itself when the run ends. The app watches and never owns it.
export class EngineManager {
  private monitor: NodeJS.Timeout | null = null;
  private status: EngineStatus;
  private failures = 0;
  private dependencies: EngineDependencies;
  // Assistant LLM calls run only while no music engine holds memory; see handoff.ts.
  readonly handoff = new MemoryHandoff({
    running: async () => !["offline", "missing"].includes((await this.check()).state),
    pause: (milliseconds) => this.dependencies.pause(milliseconds),
  });

  constructor(
    private urls: () => EngineUrls,
    private emit: (status: EngineStatus) => void,
    dependencies: Partial<EngineDependencies> = {},
  ) {
    this.dependencies = { ...defaultDependencies, ...dependencies };
    this.status = this.make("checking", "엔진 상태를 확인하는 중");
  }

  snapshot(): EngineStatus {
    return { ...this.status };
  }

  // The log of the engine that ran last.
  async latestLogFile(): Promise<string | null> {
    let latest: { file: string; time: number } | null = null;
    for (const file of engineLogFiles) {
      try {
        const time = (await stat(file)).mtimeMs;
        if (!latest || time > latest.time) latest = { file, time };
      } catch {
        // Not written yet: that engine has not run on this Mac.
      }
    }
    return latest?.file ?? null;
  }

  private safeUrls(): EngineUrls {
    try {
      return this.urls();
    } catch {
      return { songs: "", edits: "" };
    }
  }

  private make(state: EngineStatus["state"], detail: string, health?: Health, engine: MusicEngine = "ace-music-flash"): EngineStatus {
    const ready = health?.models_initialized === true;
    const urls = this.safeUrls();
    return {
      state,
      detail,
      baseUrl: engine === "ace-step" ? urls.edits : urls.songs,
      engine,
      models: { music: health?.loaded_model ?? null, lm: health?.loaded_lm_model ?? null },
      capabilities: { text2music: ready, cover: false, repaint: ready && engine === "ace-step", referenceAudio: false },
      maxDurationSeconds: MAX_DURATION,
      since: this.status && this.status.state === state && this.status.engine === engine ? this.status.since : Date.now(),
    };
  }

  private set(next: EngineStatus): void {
    const changed =
      next.state !== this.status.state ||
      next.engine !== this.status.engine ||
      next.detail !== this.status.detail ||
      next.baseUrl !== this.status.baseUrl ||
      next.models.music !== this.status.models.music ||
      next.models.lm !== this.status.models.lm ||
      next.capabilities.text2music !== this.status.capabilities.text2music;
    this.status = next;
    if (changed) this.emit(this.snapshot());
  }

  private async health(baseUrl: string): Promise<Health | null> {
    try {
      // A server busy with the LM can answer slowly; a short timeout here would report it as off.
      const response = await this.dependencies.fetch(`${baseUrl}/health`, {
        headers: await this.dependencies.authHeaders(),
        signal: AbortSignal.timeout(6000),
        redirect: "error",
      });
      if (!response.ok) return null;
      const body = (await response.json()) as { data?: Health };
      // A model-loading failure leaves the HTTP process alive. Preserve that
      // state without forwarding its exception text or response body to UI.
      return body?.data?.status === "ok" || body?.data?.status === "error" ? body.data : null;
    } catch {
      return null;
    }
  }

  async check(): Promise<EngineStatus> {
    const checked = this.urls();
    const [songs, edits] = await Promise.all([this.health(checked.songs), this.health(checked.edits)]);
    // Ignore a poll for an address that changed while its response was in flight.
    const now = this.urls();
    if (checked.songs !== now.songs || checked.edits !== now.edits) return this.snapshot();
    const [engine, health] = songs ? ["ace-music-flash", songs] as const : edits ? ["ace-step", edits] as const : [null, null];
    if (engine && health) {
      this.failures = 0;
      const mismatch = this.modelMismatch(engine, health);
      if (mismatch) this.set(this.make("failed", mismatch, health, engine));
      else if (health.status === "error" || health.stage === "failed") {
        this.set(this.make("failed", "음악 모델을 불러오지 못했어요. 엔진 기록을 확인하세요. 터미널에서 켠 엔진이면 그곳에서 끈 뒤 다시 만들어 보세요.", health, engine));
      } else if (!health.models_initialized) this.set(this.make("starting", `${NAMES[engine]} 모델을 메모리에 올리는 중`, health, engine));
      else this.set(this.make("ready", "곡을 만드는 동안 켜져 있어요. 다 만들면 저절로 꺼져요.", health, engine));
      return this.snapshot();
    }
    try {
      await this.dependencies.installed();
    } catch (error) {
      const scripts = error instanceof Error && /bootstrap_/.test(error.message) ? error.message : "bootstrap_flash.sh, bootstrap_ace.sh";
      this.set(this.make("missing", `음악 엔진이 아직 설치되지 않았어요. scripts/의 ${scripts}로 설치해 주세요.`));
      return this.snapshot();
    }
    // A busy server can miss one poll; do not flap the whole UI on a single timeout.
    this.failures += 1;
    if (this.failures >= 3 || !["ready", "starting"].includes(this.status.state)) this.set(this.make("offline", OFF_DETAIL, undefined, this.status.engine));
    return this.snapshot();
  }

  startMonitoring(): void {
    if (this.monitor) return;
    this.monitor = setInterval(() => void this.check(), 8000);
  }

  dispose(): void {
    if (this.monitor) clearInterval(this.monitor);
    this.monitor = null;
  }

  private modelMismatch(engine: MusicEngine, health: Health): string | null {
    if (health.service !== SERVICES[engine]) {
      return `다른 음악 엔진이 ${engine === "ace-step" ? "구간 수정 엔진" : "음악 엔진"} 주소에 켜져 있어요. ${NAMES[engine]} 주소를 확인하세요.`;
    }
    const loaded = [health.loaded_model, health.loaded_lm_model];
    const expected = engine === "ace-step" ? [ACE_EDIT_MODEL, ACE_LM_MODEL] : [FLASH_MODEL, null];
    if ((!loaded[0] || loaded[0] === expected[0]) && (!loaded[1] || loaded[1] === expected[1])) return null;
    return `이 앱이 쓰는 것과 다른 모델이 켜져 있어요 (${loaded.filter(Boolean).join(" · ")}). 그 엔진이 꺼진 뒤 만들면 맞는 모델로 켜요.`;
  }
}
