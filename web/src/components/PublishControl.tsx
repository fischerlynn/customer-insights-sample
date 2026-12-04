import { useState } from "react";
import { usePublishProfile } from "../api/hooks";
import { ErrorView } from "./States";

/** Publish with an explicit confirmation step. Rendered for admins on validated profiles only. */
export function PublishControl({ profileId }: { profileId: string }) {
  const publish = usePublishProfile();
  const [confirming, setConfirming] = useState(false);

  if (!confirming) {
    return (
      <div className="publish">
        <button
          type="button"
          className="button button--primary"
          onClick={() => {
            setConfirming(true);
          }}
        >
          Publish
        </button>
      </div>
    );
  }

  return (
    <div className="publish publish--confirm" role="group" aria-labelledby="publish-question">
      <p id="publish-question">
        Publish this profile? It becomes the default for everyone in your workspace. Publishing is recorded in the audit log
        and cannot be undone here.
      </p>
      <div className="publish__buttons">
        <button
          type="button"
          className="button button--primary"
          disabled={publish.isPending}
          onClick={() => {
            publish.mutate(profileId, {
              onSuccess: () => {
                setConfirming(false);
              },
            });
          }}
        >
          {publish.isPending ? "Publishing…" : "Confirm publish"}
        </button>
        <button
          type="button"
          className="button button--quiet"
          disabled={publish.isPending}
          onClick={() => {
            setConfirming(false);
            publish.reset();
          }}
        >
          Cancel
        </button>
      </div>
      {publish.isError ? <ErrorView error={publish.error} context="The profile could not be published" /> : null}
    </div>
  );
}
