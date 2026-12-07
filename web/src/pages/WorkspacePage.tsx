import { useId, useState, type SubmitEvent } from "react";
import { ApiError } from "../api/client";
import {
  useResetWorkspace,
  useRestoreDemoWorkspace,
  useWorkspace,
  type Workspace,
  type WorkspaceResetResult,
  type WorkspaceRestoreResult,
} from "../api/workspace";
import { describeProblem } from "../components/problem";
import { ErrorView, Loading } from "../components/States";
import { formatCount } from "../format";

type Outcome =
  | { kind: "reset"; result: WorkspaceResetResult }
  | { kind: "restored"; result: WorkspaceRestoreResult }
  | { kind: "error"; action: string; error: unknown };

const plural = (count: number, one: string, many: string) => `${formatCount(count)} ${count === 1 ? one : many}`;

function describeError(error: unknown): string {
  const problem = describeProblem(error, "workspace");
  const parts = [problem.what, problem.detail, problem.next];
  if (error instanceof ApiError && error.requestId) parts.push(`Request ID ${error.requestId}.`);
  return parts.filter((part): part is string => part !== null).join(" ");
}

function describe(outcome: Outcome): string {
  switch (outcome.kind) {
    case "reset": {
      const d = outcome.result.deleted;
      return `Workspace reset. Deleted ${plural(d.datasets, "dataset", "datasets")} (${plural(d.transactions, "transaction", "transactions")}), ${plural(d.profiles, "profile", "profiles")} and ${plural(d.builds, "build", "builds")}.`;
    }
    case "restored":
      return `Demo data restored: ${plural(outcome.result.datasets, "dataset", "datasets")} and ${plural(outcome.result.profiles, "profile", "profiles")}.`;
    case "error":
      return `${outcome.action} failed: ${describeError(outcome.error)}`;
  }
}

function isEmpty(workspace: Workspace): boolean {
  const { datasets, profiles, builds } = workspace.counts;
  return datasets === 0 && profiles === 0 && builds === 0;
}

function DecisionAllowance({ workspace }: { workspace: Workspace }) {
  const used = workspace.decision_calls_today;
  const limit = workspace.decision_daily_limit;
  return (
    <p className="workspace__allowance" data-testid="decision-allowance">
      {limit === 0
        ? `${formatCount(used)} decision-model calls today (no daily limit).`
        : `${formatCount(used)} of ${formatCount(limit)} decision-model calls used today (UTC). Resetting the workspace does not reset this count.`}
    </p>
  );
}

function ResetForm({
  workspace,
  onOutcome,
}: {
  workspace: Workspace;
  onOutcome: (outcome: Outcome) => void;
}) {
  const reset = useResetWorkspace();
  const [confirm, setConfirm] = useState("");
  const [acceptNoRestore, setAcceptNoRestore] = useState(false);
  const inputId = useId();
  const hintId = useId();
  const warningId = useId();
  const matches = confirm === workspace.slug;
  // Resetting a demo workspace when a restore no longer fits today's allowance
  // leaves it empty until 00:00 UTC, so that needs its own confirmation.
  const restoreBlocked = workspace.is_demo && !workspace.restore_affordable;
  const confirmed = matches && (!restoreBlocked || acceptNoRestore);

  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!confirmed) return;
    reset.mutate(confirm, {
      onSuccess: (result) => {
        setConfirm("");
        setAcceptNoRestore(false);
        onOutcome({ kind: "reset", result });
      },
      onError: (error) => {
        onOutcome({ kind: "error", action: "Reset", error });
      },
    });
  };

  return (
    <section className="panel" aria-labelledby="reset-heading">
      <header className="panel__head">
        <h2 id="reset-heading">Reset the workspace</h2>
      </header>
      <p className="panel__sub">
        Deletes every dataset, profile and build in this workspace. The audit log is kept and records the reset.
      </p>
      <form onSubmit={submit}>
        <div className="field">
          <label htmlFor={inputId}>
            Type <code>{workspace.slug}</code> to confirm
          </label>
          <input
            id={inputId}
            name="confirm"
            autoComplete="off"
            spellCheck={false}
            aria-describedby={hintId}
            value={confirm}
            onChange={(event) => {
              setConfirm(event.target.value);
            }}
          />
          <p id={hintId} className="field__hint">
            {matches ? "Confirmation matches." : "The reset button stays disabled until the name matches exactly."}
          </p>
        </div>
        {restoreBlocked ? (
          <div className="notice notice--warn" role="note" data-testid="restore-unaffordable">
            <p id={warningId}>
              Today&rsquo;s decision-model allowance does not cover restoring the demo data. If you reset now, the demo
              data could not be restored until 00:00 UTC and the workspace stays empty until then.
            </p>
            <label>
              <input
                type="checkbox"
                name="accept-no-restore"
                aria-describedby={warningId}
                checked={acceptNoRestore}
                onChange={(event) => {
                  setAcceptNoRestore(event.currentTarget.checked);
                }}
              />{" "}
              I understand the demo data cannot be restored until 00:00 UTC
            </label>
          </div>
        ) : null}
        <button type="submit" className="button button--primary" disabled={!confirmed || reset.isPending}>
          {reset.isPending ? "Resetting…" : "Reset workspace"}
        </button>
      </form>
    </section>
  );
}

function RestorePanel({
  workspace,
  onOutcome,
}: {
  workspace: Workspace;
  onOutcome: (outcome: Outcome) => void;
}) {
  const restore = useRestoreDemoWorkspace();
  const empty = isEmpty(workspace);
  const hintId = useId();
  const hint = !workspace.is_demo
    ? "This is not a demo workspace, so there is no demo data to restore."
    : !workspace.restore_affordable
      ? "Today’s decision-model allowance does not cover restoring the demo data. It can be restored after 00:00 UTC, when the allowance resets."
      : empty
        ? "Loads the demo datasets and profile again through the same steps as the seed job."
        : "Reset the workspace first: demo data can only be restored into an empty workspace.";
  return (
    <section className="panel" aria-labelledby="restore-heading">
      <header className="panel__head">
        <h2 id="restore-heading">Restore the demo data</h2>
      </header>
      <p id={hintId} className="panel__sub">
        {hint}
      </p>
      <button
        type="button"
        className="button"
        aria-describedby={hintId}
        disabled={!workspace.is_demo || !empty || !workspace.restore_affordable || restore.isPending}
        onClick={() => {
          restore.mutate(undefined, {
            onSuccess: (result) => {
              onOutcome({ kind: "restored", result });
            },
            onError: (error) => {
              onOutcome({ kind: "error", action: "Restore", error });
            },
          });
        }}
      >
        {restore.isPending ? "Restoring…" : "Restore demo data"}
      </button>
    </section>
  );
}

export function WorkspacePage() {
  const workspace = useWorkspace();
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const onOutcome = setOutcome;

  return (
    <>
      <h1 className="page__title">Workspace</h1>
      <p className="workspace__outcome" role="status" aria-live="polite" data-testid="workspace-outcome">
        {outcome ? describe(outcome) : ""}
      </p>
      {workspace.isPending ? (
        <Loading label="Loading the workspace…" />
      ) : workspace.isError ? (
        <ErrorView
          error={workspace.error}
          context="The workspace could not be loaded"
          onRetry={() => {
            void workspace.refetch();
          }}
        />
      ) : (
        <>
          <section className="section" aria-labelledby="contents-heading">
            <h2 id="contents-heading">
              {workspace.data.name} <span className="cell-sub">({workspace.data.slug})</span>
            </h2>
            <dl className="facts facts--grid" data-testid="workspace-counts">
              <div>
                <dt>Datasets</dt>
                <dd>{formatCount(workspace.data.counts.datasets)}</dd>
              </div>
              <div>
                <dt>Profiles</dt>
                <dd>{formatCount(workspace.data.counts.profiles)}</dd>
              </div>
              <div>
                <dt>Builds</dt>
                <dd>{formatCount(workspace.data.counts.builds)}</dd>
              </div>
            </dl>
            <DecisionAllowance workspace={workspace.data} />
          </section>
          <ResetForm workspace={workspace.data} onOutcome={onOutcome} />
          <RestorePanel workspace={workspace.data} onOutcome={onOutcome} />
        </>
      )}
    </>
  );
}
