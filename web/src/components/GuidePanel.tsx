import { useMutationState } from "@tanstack/react-query";
import { useEffect, useId, useSyncExternalStore } from "react";
import { Link, useLocation } from "react-router";
import { useMe, useProfiles, verifyAuditKey } from "../api/hooks";
import type { AuditVerification, ProfileSummary } from "../api/types";

type StepId =
  | "signed-in"
  | "summary"
  | "build-record"
  | "privacy-gate"
  | "export"
  | "live-build"
  | "experiments"
  | "audit-chain"
  | "other-tenant";

interface Targets {
  /** The published profile, else the newest one; null when the tenant has none. */
  profilePath: string | null;
}

interface GuideStep {
  id: StepId;
  title: string;
  claim: string;
  what: string;
  /** How the step ticks itself, when it can; otherwise the visitor ticks it. */
  auto?: string;
  target: (targets: Targets) => string;
}

const DATASETS = "/profiles#datasets-heading";

const STEPS: readonly GuideStep[] = [
  {
    id: "signed-in",
    title: "Who you are signed in as",
    claim: "Each workspace (tenant) is kept apart from the others.",
    what: "The top bar names the tenant and your account and role. Everything you see below belongs to that tenant only.",
    auto: "Ticks itself once your account has loaded.",
    target: () => "/profiles",
  },
  {
    id: "summary",
    title: "The published summary and its citations",
    claim: "Every sentence of the written summary cites evidence.",
    what: "Open the published profile, read the written summary and choose a citation: the evidence record it points to is highlighted.",
    auto: "Ticks itself when you open a profile.",
    target: ({ profilePath }) => profilePath ?? "/profiles",
  },
  {
    id: "build-record",
    title: "The stored build record",
    claim: "Each sentence is checked four ways, and scored by the decision model when one is configured, before it is kept.",
    what: "At the foot of the profile, the build record lists every stage and, per sentence, the four checks and the decision score (none when no decision model is configured).",
    target: ({ profilePath }) => (profilePath ? `${profilePath}#build-timeline-heading` : "/profiles"),
  },
  {
    id: "privacy-gate",
    title: "The privacy gate",
    claim: "Files that look like they hold personal identifiers are refused and none of their rows are stored.",
    what: "In the Harbor tenant, the upload with identifiers is listed as rejected with its reasons. As an admin you can also upload the contains-identifiers sample from Try it.",
    target: () => DATASETS,
  },
  {
    id: "export",
    title: "Export a dataset (admins)",
    claim: "Admins can take their data out in the same format they uploaded, and the export is audited.",
    what: "Use the export control on a dataset row to download it as CSV.",
    target: () => DATASETS,
  },
  {
    id: "live-build",
    title: "Build and watch the stages arrive",
    claim: "A build shows only what it has stored, stage by stage, as it happens.",
    what: "Choose Build profile on an accepted dataset. Its stages stream into the Live build region of the row, which then links to the new profile.",
    target: () => DATASETS,
  },
  {
    id: "experiments",
    title: "The experiments on Try it",
    claim: "The analysis finds a planted trait and fails on history with no real signal.",
    what: "The planted-trait file should show its trait with a lift near 3; the shuffled-history file should fail its holdout test.",
    auto: "Ticks itself when you open Try it.",
    target: () => "/samples",
  },
  {
    id: "audit-chain",
    title: "Verify the audit chain (admins)",
    claim: "Every change is recorded in a hash-chained log that shows tampering.",
    what: "Open the audit log and run the chain check: each entry must link to the one before it.",
    auto: "Ticks itself when the chain verifies.",
    target: () => "/admin/audit",
  },
  {
    id: "other-tenant",
    title: "Try another tenant's address",
    claim: "One tenant cannot open another tenant's records, even with the exact address.",
    what: "Copy this profile's address, sign out, sign in as a user of the other tenant and open the address: the profile is not found.",
    target: ({ profilePath }) => profilePath ?? "/profiles",
  },
];

const STEP_IDS = new Set<string>(STEPS.map((step) => step.id));

/* ---------- Progress, kept in localStorage ---------- */

interface Progress {
  done: readonly StepId[];
  /** null until the visitor opens or hides the guide; it then starts as wide screens allow. */
  collapsed: boolean | null;
}

const STORAGE_KEY = "profile-workspace.demo-guide.v1";
const EMPTY: Progress = { done: [], collapsed: null };
/** Where the open guide becomes a side column (matches the stylesheet). */
const WIDE_QUERY = "(min-width: 64rem)";

let startsCollapsed: boolean | null = null;

/** Below 64rem the guide starts collapsed, decided once per visit so resizing never toggles it. */
function defaultCollapsed(): boolean {
  startsCollapsed ??= typeof window.matchMedia === "function" ? !window.matchMedia(WIDE_QUERY).matches : false;
  return startsCollapsed;
}
const listeners = new Set<() => void>();
let cached: { raw: string | null; value: Progress } = { raw: null, value: EMPTY };

function isStepId(value: unknown): value is StepId {
  return typeof value === "string" && STEP_IDS.has(value);
}

function parseProgress(raw: string | null): Progress {
  if (raw === null) return EMPTY;
  try {
    const value: unknown = JSON.parse(raw);
    if (typeof value !== "object" || value === null) return EMPTY;
    const record = value as Record<string, unknown>;
    const done = Array.isArray(record.done) ? record.done.filter(isStepId) : [];
    return { done, collapsed: typeof record.collapsed === "boolean" ? record.collapsed : null };
  } catch {
    return EMPTY;
  }
}

function readRaw(): string | null {
  try {
    return window.localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

function readProgress(): Progress {
  const raw = readRaw();
  if (raw !== cached.raw) cached = { raw, value: parseProgress(raw) };
  return cached.value;
}

function writeProgress(next: Progress): void {
  const raw = JSON.stringify(next);
  try {
    window.localStorage.setItem(STORAGE_KEY, raw);
  } catch {
    // Storage may be unavailable (private mode); progress then lasts for this page only.
  }
  cached = { raw: readRaw() ?? raw, value: next };
  listeners.forEach((listener) => {
    listener();
  });
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  const onStorage = (event: StorageEvent) => {
    if (event.key === STORAGE_KEY) listener();
  };
  window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", onStorage);
  };
}

function markDone(ids: readonly StepId[]): void {
  const current = readProgress();
  const missing = ids.filter((id) => !current.done.includes(id));
  if (missing.length > 0) writeProgress({ ...current, done: [...current.done, ...missing] });
}

function setDone(id: StepId, done: boolean): void {
  const current = readProgress();
  const rest = current.done.filter((item) => item !== id);
  writeProgress({ ...current, done: done ? [...rest, id] : rest });
}

/* ---------- Real app state that ticks steps ---------- */

function isVerification(value: unknown): value is AuditVerification {
  return typeof value === "object" && value !== null && typeof (value as Partial<AuditVerification>).valid === "boolean";
}

function useChainVerified(): boolean {
  const results = useMutationState({
    filters: { mutationKey: verifyAuditKey, status: "success" },
    select: (mutation) => isVerification(mutation.state.data) && mutation.state.data.valid,
  });
  return results.includes(true);
}

function pickProfile(items: readonly ProfileSummary[] | undefined): string | null {
  if (!items || items.length === 0) return null;
  const chosen = items.find((profile) => profile.status === "published") ?? items[0];
  return chosen ? `/profiles/${chosen.id}` : null;
}

/** After a "Take me there" link with a #fragment, scroll to it once the page has rendered it. */
function useScrollToHash(hash: string, key: string): void {
  useEffect(() => {
    if (!hash) return;
    const id = decodeURIComponent(hash.slice(1));
    let tries = 0;
    const timer = window.setInterval(() => {
      tries += 1;
      const target = document.getElementById(id);
      if (target) target.scrollIntoView({ block: "start" });
      if (target || tries >= 50) window.clearInterval(timer);
    }, 100);
    return () => {
      window.clearInterval(timer);
    };
  }, [hash, key]);
}

/* ---------- The panel ---------- */

function StepItem({ step, index, done, href }: { step: GuideStep; index: number; done: boolean; href: string }) {
  const titleId = useId();
  return (
    <li className="guide-step" data-testid={`guide-step-${step.id}`} data-done={done}>
      <h3 id={titleId} className="guide-step__title">
        <span className="guide-step__number">{index + 1}.</span> {step.title}
      </h3>
      <p className="guide-step__claim">
        <span className="guide-step__label">Claim:</span> {step.claim}
      </p>
      <p className="guide-step__what">{step.what}</p>
      <div className="guide-step__actions">
        <Link to={href} className="guide-step__go" aria-describedby={titleId}>
          Take me there
        </Link>
        <label className="guide-step__tick">
          <input
            type="checkbox"
            checked={done}
            onChange={(event) => {
              setDone(step.id, event.currentTarget.checked);
            }}
          />
          <span>
            Done<span className="visually-hidden">: {step.title}</span>
          </span>
        </label>
        <span className="guide-step__state">{done ? "Done" : "To do"}</span>
      </div>
      {step.auto ? <p className="guide-step__auto">{step.auto}</p> : null}
    </li>
  );
}

/**
 * The demo guide: a side panel that walks a visitor through what this sample claims and where
 * to see each claim in the app. Not a dialog: it never takes or traps keyboard focus.
 */
export function GuidePanel() {
  const progress = useSyncExternalStore(subscribe, readProgress, readProgress);
  const location = useLocation();
  const me = useMe();
  const profiles = useProfiles();
  const chainVerified = useChainVerified();
  const headingId = useId();
  const bodyId = useId();

  const signedIn = me.data !== undefined;
  const onProfile = /^\/profiles\/[^/]+$/.test(location.pathname);
  const onSamples = location.pathname === "/samples";
  useEffect(() => {
    const ticked: StepId[] = [];
    if (signedIn) ticked.push("signed-in");
    if (onProfile) ticked.push("summary");
    if (onSamples) ticked.push("experiments");
    if (chainVerified) ticked.push("audit-chain");
    markDone(ticked);
  }, [signedIn, onProfile, onSamples, chainVerified]);

  useScrollToHash(location.hash, location.key);

  const targets: Targets = { profilePath: pickProfile(profiles.data?.items) };
  const doneCount = STEPS.filter((step) => progress.done.includes(step.id)).length;
  const expanded = !(progress.collapsed ?? defaultCollapsed());

  return (
    <aside className="guide" aria-labelledby={headingId} data-testid="guide-panel" data-expanded={expanded}>
      <div className="guide__head">
        <h2 id={headingId} className="guide__title">
          Demo guide
        </h2>
        <p className="guide__progress">
          {doneCount} of {STEPS.length} steps done
        </p>
        <button
          type="button"
          className="button button--quiet guide__toggle"
          aria-expanded={expanded}
          aria-controls={bodyId}
          onClick={() => {
            writeProgress({ ...readProgress(), collapsed: expanded });
          }}
        >
          {expanded ? "Hide guide" : "Show guide"}
        </button>
      </div>
      <div id={bodyId} className="guide__body" hidden={!expanded}>
        <p className="guide__intro">
          A walkthrough of this portfolio sample, not part of the product. Each step names a claim and takes you to where
          the app shows it. Your progress is kept in this browser only.
        </p>
        <p className="guide__caveat">
          None of this is strict proof: a hosted demo can only show what it was built to show. The strongest check is to
          run the public repository locally, read the code and run its tests yourself.
        </p>
        <ol className="guide__steps" aria-label="Demo guide steps">
          {STEPS.map((step, index) => (
            <StepItem
              key={step.id}
              step={step}
              index={index}
              done={progress.done.includes(step.id)}
              href={step.target(targets)}
            />
          ))}
        </ol>
        <button
          type="button"
          className="link-button guide__clear"
          onClick={() => {
            writeProgress({ ...readProgress(), done: [] });
          }}
        >
          Clear progress
        </button>
      </div>
    </aside>
  );
}
