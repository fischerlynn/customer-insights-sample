import { useApi } from "../api/ApiContext";
import { followBuild, newBuildId, useStartBuild } from "../api/builds";
import { ApiError } from "../api/client";
import type { Dataset } from "../api/types";
import { ErrorView } from "./States";

export interface BuildButtonProps {
  dataset: Dataset;
  /** Called with the client-generated build id when a build that records its stages starts. */
  onBuildStarted?: (buildId: string) => void;
  /** Called when the server refused to start the build (the daily limit): its message says it all. */
  onBuildRefused?: () => void;
}

/**
 * Starts a recorded build. The id is made here so the live stream is opened
 * (bearer-authenticated fetch) before the build is posted; the panel beside it shows the stages.
 */
export function BuildButton({ dataset, onBuildStarted, onBuildRefused }: BuildButtonProps) {
  const api = useApi();
  const build = useStartBuild();
  return (
    <div className="build">
      <button
        type="button"
        className="button"
        disabled={build.isPending}
        aria-describedby={build.isError ? `build-error-${dataset.id}` : undefined}
        onClick={() => {
          const buildId = newBuildId();
          // Subscribe first: the stream waits for the build row the post is about to create.
          followBuild(api.http, buildId);
          onBuildStarted?.(buildId);
          build.mutate(
            { datasetId: dataset.id, buildId },
            {
              onError: (error) => {
                if (error instanceof ApiError && error.status === 429) onBuildRefused?.();
              },
            },
          );
        }}
      >
        {build.isPending ? "Building…" : "Build profile"}
      </button>
      {build.isError ? (
        <div id={`build-error-${dataset.id}`}>
          <ErrorView error={build.error} context="The profile could not be built" />
        </div>
      ) : null}
    </div>
  );
}
