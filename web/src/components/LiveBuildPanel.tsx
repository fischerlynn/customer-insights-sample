import { useSyncExternalStore } from "react";
import { Link } from "react-router";
import { useApi } from "../api/ApiContext";
import { followBuild, type LiveBuildState } from "../api/builds";
import type { Dataset } from "../api/types";
import { StageItem } from "./BuildTimeline";

export interface LiveBuildPanelProps {
  dataset: Dataset;
  /** The build being followed, or null when none has started. */
  buildId: string | null;
}

const IDLE: LiveBuildState = { stages: [], done: null, error: null };
const noSubscribe = () => () => undefined;
const idle = () => IDLE;

/** Live stages of a running build, as the server stores them, then a link to the profile. */
export function LiveBuildPanel({ dataset, buildId }: LiveBuildPanelProps) {
  const api = useApi();
  // Already opened by the build button before it posted; followBuild returns that same stream.
  const live = buildId ? followBuild(api.http, buildId) : undefined;
  const state = useSyncExternalStore(live?.subscribe ?? noSubscribe, live?.getSnapshot ?? idle);
  if (!buildId) return null;
  const { stages, done, error } = state;
  const headingId = `live-build-${dataset.id}`;
  return (
    <section className="live-build" aria-labelledby={headingId} data-testid="live-build">
      <h3 id={headingId}>Live build</h3>
      <p role="status">
        {done
          ? done.status === "succeeded"
            ? `Build succeeded after ${String(stages.length)} stages.`
            : `Build failed${done.error ? `: ${done.error}` : "."}`
          : `Building… ${String(stages.length)} stages so far.`}
      </p>
      <ol className="build-stages" aria-label="Live build stages" aria-live="polite">
        {stages.map((stage) => (
          <StageItem key={stage.seq} stage={stage} />
        ))}
      </ol>
      {error && !done ? <p className="notice notice--warn">{error}</p> : null}
      {done?.profile_id ? (
        <p>
          <Link to={`/profiles/${done.profile_id}`}>Open the profile</Link>
        </p>
      ) : null}
    </section>
  );
}
