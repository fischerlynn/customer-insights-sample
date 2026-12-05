// Build records and their live stage stream (API contract: /builds, POST /profiles with build_id).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useApi } from "./ApiContext";
import type { ApiHttp } from "./client";
import { queryKeys } from "./hooks";
import type { ProfileDetail } from "./types";

export type BuildStatus = "running" | "succeeded" | "failed";

/** Stage names, in the order a build runs them. */
export const BUILD_STAGES = [
  "dataset",
  "features",
  "cohort",
  "traits",
  "holdout",
  "model_vs_rule",
  "narrative",
  "stored",
] as const;

export type BuildStageName = (typeof BUILD_STAGES)[number];

export interface BuildStage {
  seq: number;
  at: string;
  stage: BuildStageName;
  status: "ok" | "failed" | "skipped";
  summary: string;
  /** Counts only, never row values or customer references. */
  counts: Record<string, unknown>;
  detail: Record<string, unknown>;
}

export interface Build {
  id: string;
  dataset_id: string;
  profile_id: string | null;
  status: BuildStatus;
  started_at: string;
  finished_at: string | null;
  started_by: string;
  error: string | null;
  decision_calls: number;
  stages: BuildStage[];
}

export interface BuildDoneEvent {
  status: "succeeded" | "failed";
  profile_id: string | null;
  error: string | null;
}

/** One parsed server-sent event from `/builds/{id}/events`. */
export type BuildEvent = { type: "stage"; stage: BuildStage } | { type: "done"; done: BuildDoneEvent };

/** A client-generated build id, so the stream can be opened before the build is posted. */
export function newBuildId(): string {
  return crypto.randomUUID();
}

export function getBuild(http: ApiHttp, buildId: string): Promise<Build> {
  return http.getJson(`/builds/${encodeURIComponent(buildId)}`);
}

/** Builds a profile synchronously, recording the build under `buildId`. */
export function startBuild(http: ApiHttp, datasetId: string, buildId: string): Promise<ProfileDetail> {
  return http.postJson("/profiles", { dataset_id: datasetId, build_id: buildId });
}

/**
 * Opens the build's event stream (bearer-authenticated fetch, not EventSource).
 * The caller reads `response.body`; aborting `signal` closes the stream.
 */
export function openBuildEvents(http: ApiHttp, buildId: string, signal?: AbortSignal): Promise<Response> {
  return http.fetchRaw(`/builds/${encodeURIComponent(buildId)}/events`, {
    headers: { Accept: "text/event-stream" },
    cache: "no-store",
    signal: signal ?? null,
  });
}

// --- reading the event stream ----------------------------------------------------------

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** Parses one SSE block (lines up to a blank line). Comments (`: ping`) and unknown events give null. */
export function parseBuildEvent(block: string): BuildEvent | null {
  let event = "message";
  const data: string[] = [];
  for (const line of block.split(/\r?\n/)) {
    if (line === "" || line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const name = colon === -1 ? line : line.slice(0, colon);
    const value = colon === -1 ? "" : line.slice(colon + 1).replace(/^ /, "");
    if (name === "event") event = value;
    else if (name === "data") data.push(value);
  }
  if (data.length === 0) return null;
  let payload: unknown;
  try {
    payload = JSON.parse(data.join("\n"));
  } catch {
    return null;
  }
  if (!isRecord(payload)) return null;
  if (event === "stage") return { type: "stage", stage: payload as unknown as BuildStage };
  if (event === "done") return { type: "done", done: payload as unknown as BuildDoneEvent };
  return null;
}

/** Reads a `text/event-stream` body to its end, calling `onEvent` for each stage and `done`. */
export async function readBuildEvents(response: Response, onEvent: (event: BuildEvent) => void): Promise<void> {
  if (!response.body) throw new Error("The build stream has no body.");
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (value) buffer += value;
    const blocks = buffer.split(/\r?\n\r?\n/);
    buffer = done ? "" : (blocks.pop() ?? "");
    for (const block of blocks) {
      const event = parseBuildEvent(block);
      if (event) onEvent(event);
    }
    if (done) return;
  }
}

// --- following a live build -------------------------------------------------------------

export interface LiveBuildState {
  stages: BuildStage[];
  done: BuildDoneEvent | null;
  /** Set when the stream itself failed (not when the build failed: see `done`). */
  error: string | null;
}

type Listener = () => void;

/** One followed build: a stream opened before the build is posted, and what it has shown. */
export class LiveBuild {
  private current: LiveBuildState = { stages: [], done: null, error: null };
  private readonly listeners = new Set<Listener>();
  private readonly controller = new AbortController();

  constructor(
    readonly buildId: string,
    http: ApiHttp,
  ) {
    void this.follow(http);
  }

  readonly subscribe = (listener: Listener): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  readonly getSnapshot = (): LiveBuildState => this.current;

  stop(): void {
    this.controller.abort();
  }

  private update(next: Partial<LiveBuildState>): void {
    this.current = { ...this.current, ...next };
    for (const listener of this.listeners) listener();
  }

  private async follow(http: ApiHttp): Promise<void> {
    try {
      const response = await openBuildEvents(http, this.buildId, this.controller.signal);
      await readBuildEvents(response, (event) => {
        if (event.type === "stage") {
          if (!this.current.stages.some((s) => s.seq === event.stage.seq)) {
            this.update({ stages: [...this.current.stages, event.stage] });
          }
        } else {
          this.update({ done: event.done });
        }
      });
      if (!this.current.done && !this.controller.signal.aborted) {
        this.update({ error: "The live view ended before the build finished." });
      }
    } catch (cause) {
      if (this.controller.signal.aborted) return;
      this.update({ error: cause instanceof Error ? cause.message : "The live view could not be opened." });
    }
  }
}

const followed = new Map<string, LiveBuild>();

/** Opens (once) the event stream of `buildId`. Call before posting the build. */
export function followBuild(http: ApiHttp, buildId: string): LiveBuild {
  let live = followed.get(buildId);
  if (!live) {
    live = new LiveBuild(buildId, http);
    followed.set(buildId, live);
  }
  return live;
}

// --- hooks ------------------------------------------------------------------------------

export const buildQueryKey = (buildId: string) => ["build", buildId] as const;

export function useBuildRecord(buildId: string) {
  const api = useApi();
  return useQuery({ queryKey: buildQueryKey(buildId), queryFn: () => getBuild(api.http, buildId) });
}

/** Follows a build live from a fresh client id, then posts it. */
export function useStartBuild() {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ datasetId, buildId }: { datasetId: string; buildId: string }) => {
      followBuild(api.http, buildId);
      return startBuild(api.http, datasetId, buildId);
    },
    onSuccess: async (profile) => {
      client.setQueryData(queryKeys.profile(profile.id), profile);
      await client.invalidateQueries({ queryKey: queryKeys.profiles });
    },
  });
}
