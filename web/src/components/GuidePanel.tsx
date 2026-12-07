import { useMutationState } from "@tanstack/react-query";
import { useEffect, useId, useState, useSyncExternalStore } from "react";
import { Link, useLocation } from "react-router";
import { useMe, useProfiles, verifyAuditKey } from "../api/hooks";
import type { AuditVerification, ProfileStatus, ProfileSummary } from "../api/types";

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
  /** The published profile, else the newest validated one, else the newest; null when the tenant has none. */
  profilePath: string | null;
  /** The status of that profile, so the step can say what the link opens. */
  profileStatus: ProfileStatus | null;
  /** Whether the list of profiles has loaded; until it has, nothing is known about them. */
  list: "loading" | "error" | "ready";
}

interface GuideStep {
  id: StepId;
  title: string;
  claim: string;
  what: string | ((targets: Targets) => string);
  /** How the step ticks itself, when it can; otherwise the visitor ticks it. */
  auto?: string;
  /** Only admins can do this step, so analysts are not shown it. */
  adminOnly?: boolean;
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
    title: "A profile's written summary and its citations",
    claim: "Every sentence of the written summary cites evidence.",
    what: summaryWhat,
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
    what: "Each demo tenant lists an upload that held personal identifiers as rejected, with the reasons the gate gave. As an admin you can also upload the contains-identifiers sample from Try it.",
    target: () => DATASETS,
  },
  {
    id: "export",
    title: "Export a dataset (admins)",
    claim: "Admins can take their data out in the same format they uploaded, and the export is audited.",
    what: "Use the export control on a dataset row to download it as CSV.",
    adminOnly: true,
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
    adminOnly: true,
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

const READ_SUMMARY = "Read its written summary and choose a citation: the evidence record it points to is highlighted.";

/** Step 2's words: what its link opens, only once the list of profiles says so. */
function summaryWhat({ profileStatus, list }: Targets): string {
  if (list === "loading") return "Which profile Take me there opens is shown here once this tenant's profiles have loaded.";
  if (list === "error") {
    return "The list of profiles could not be loaded, so Take me there goes to the Profiles page; reload it to try again.";
  }
  if (profileStatus === null) return openedProfile(null);
  return `${openedProfile(profileStatus)} ${READ_SUMMARY}`;
}

/** What step 2's link opens, in words that hold for whichever profile pickProfile chose. */
function openedProfile(status: ProfileStatus | null): string {
  switch (status) {
    case "published":
      return "Take me there opens the profile marked Published.";
    case "validated":
      return "No profile is published in this tenant yet, so Take me there opens the newest one, marked Validated.";
    case "failed_validation":
      return "No profile here has passed its holdout test, so Take me there opens the newest one, marked Failed validation.";
    case null:
      return "This tenant has no profile yet: build one from an accepted dataset first.";
  }
}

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

/** The published profile, else the newest validated one, else the newest (the list is newest first). */
function pickProfile(items: readonly ProfileSummary[] | undefined, list: Targets["list"]): Targets {
  const chosen =
    items?.find((profile) => profile.status === "published") ??
    items?.find((profile) => profile.status === "validated") ??
    items?.[0];
  return chosen
    ? { profilePath: `/profiles/${chosen.id}`, profileStatus: chosen.status, list: "ready" }
    : { profilePath: null, profileStatus: null, list };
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

/**
 * Narrow screens scroll the steps inside a short box: controls not wholly inside it are faded out
 * (they are clipped anyway) so they never sit, invisible but present, over the page below. They
 * stay focusable, and focusing one scrolls it into the box.
 */
function useFadeOutOfView(body: HTMLElement | null, active: boolean, count: number): void {
  useEffect(() => {
    if (!body || !active || typeof IntersectionObserver !== "function") return;
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) entry.target.toggleAttribute("data-out-of-view", entry.intersectionRatio < 0.99);
      },
      { root: body, threshold: [0, 0.99, 1] },
    );
    body.querySelectorAll(".guide-step__title, .guide-step__actions, .guide__clear").forEach((element) => {
      observer.observe(element);
    });
    return () => {
      observer.disconnect();
    };
  }, [body, active, count]);
}

/* ---------- The panel ---------- */

function StepItem({ step, index, done, targets }: { step: GuideStep; index: number; done: boolean; targets: Targets }) {
  const titleId = useId();
  return (
    <li className="guide-step" data-testid={`guide-step-${step.id}`} data-done={done}>
      <h3 id={titleId} className="guide-step__title">
        <span className="guide-step__number">{index + 1}.</span> {step.title}
      </h3>
      <p className="guide-step__claim">
        <span className="guide-step__label">Claim:</span> {step.claim}
      </p>
      <p className="guide-step__what">{typeof step.what === "string" ? step.what : step.what(targets)}</p>
      <div className="guide-step__actions">
        <Link to={step.target(targets)} className="guide-step__go" aria-describedby={titleId}>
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
            Mark as done<span className="visually-hidden">: {step.title}</span>
          </span>
        </label>
        <span className="guide-step__state">
          Status: {done ? "Done" : "To do"}
        </span>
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

  const targets = pickProfile(
    profiles.data?.items,
    profiles.data !== undefined ? "ready" : profiles.isError ? "error" : "loading",
  );
  // Until the account has loaded its role is unknown, so every step is listed.
  const isAnalyst = me.data !== undefined && !me.data.roles.includes("admin");
  const steps = isAnalyst ? STEPS.filter((step) => step.adminOnly !== true) : STEPS;
  const hiddenCount = STEPS.length - steps.length;
  const doneCount = steps.filter((step) => progress.done.includes(step.id)).length;
  const expanded = !(progress.collapsed ?? defaultCollapsed());
  const [body, setBody] = useState<HTMLDivElement | null>(null);
  useFadeOutOfView(body, expanded, steps.length);

  return (
    <aside className="guide" aria-labelledby={headingId} data-testid="guide-panel" data-expanded={expanded}>
      <div className="guide__head">
        <h2 id={headingId} className="guide__title">
          Demo guide
        </h2>
        <p className="guide__progress">
          {doneCount} of {steps.length} steps done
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
      <div id={bodyId} ref={setBody} className="guide__body" hidden={!expanded}>
        <p className="guide__brief">
          A walkthrough of this portfolio sample, not part of the product and not strict proof: to check it, run the public
          repository locally.
        </p>
        <p className="guide__intro">
          A walkthrough of this portfolio sample, not part of the product. Each step names a claim and takes you to where
          the app shows it. Your progress is kept in this browser only.
        </p>
        <p className="guide__caveat">
          None of this is strict proof: a hosted demo can only show what it was built to show. The strongest check is to
          run the public repository locally, read the code and run its tests yourself.
        </p>
        {hiddenCount > 0 ? (
          <p className="guide__role-note" data-testid="guide-role-note">
            Admins see {hiddenCount} more steps: exporting data and verifying the audit log.
          </p>
        ) : null}
        <ol className="guide__steps" aria-label="Demo guide steps">
          {steps.map((step, index) => (
            <StepItem
              key={step.id}
              step={step}
              index={index}
              done={progress.done.includes(step.id)}
              targets={targets}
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
