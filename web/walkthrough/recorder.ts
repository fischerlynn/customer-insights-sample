import { appendFileSync, mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import type { BrowserContext, Page } from "@playwright/test";
import { PASSWORD_MODE } from "../e2e/helpers";

/** Where every part writes its record: $WALK_OUT/<part>/. */
export const WALK_OUT = process.env.WALK_OUT ?? "test-results/walk";
export const STRICT = process.env.WALK_MODE === "strict";
/** Building, uploading, publishing and resetting change data: against a hosted demo only with E2E_ALLOW_MUTATION=1. */
export const MAY_MUTATE = !PASSWORD_MODE || process.env.E2E_ALLOW_MUTATION === "1";
export const NO_MUTATION =
  "Not done: this step changes data, and this run against a hosted demo is not allowed to change data.";

export type Outcome = "ok" | "finding" | "not-applicable";

export interface FailedRequest {
  method: string;
  path: string;
  status: number;
}

export interface AxeIssue {
  id: string;
  impact: string;
  count: number;
  target: string;
}

export interface StepRecord {
  part: string;
  account: string;
  browser: string;
  step: string;
  viewport: string;
  theme: "light" | "dark";
  outcome: Outcome;
  detail: string;
  ms: number;
  consoleErrors: string[];
  failedRequests: FailedRequest[];
  axe: AxeIssue[];
  screenshot: string;
}

/** Something a client would notice: recorded as a finding, in plain words. */
export class Finding extends Error {}

/** The step does not apply to this account, and the app behaves as the step says it should. */
export class NotApplicable extends Error {}

/** Runs one check; if it fails, the step stops with `plain` as its finding. */
export async function must<T>(plain: string, action: () => Promise<T>): Promise<T> {
  try {
    return await action();
  } catch (error) {
    if (error instanceof Finding || error instanceof NotApplicable) throw error;
    throw new Finding(plain);
  }
}

/** True when the check passes, false otherwise; never throws. */
export async function holds(action: () => Promise<unknown>): Promise<boolean> {
  try {
    await action();
    return true;
  } catch {
    return false;
  }
}

/** Removes host names, query strings and anything that looks like a token from free text. */
export function scrub(text: string): string {
  const firstLine = text.split("\n")[0] ?? "";
  return firstLine
    .replace(/https?:\/\/[^\s"'()<>]+/g, (url) => {
      try {
        return new URL(url).pathname;
      } catch {
        return "[address]";
      }
    })
    .replace(/eyJ[\w-]+\.[\w-]+\.[\w-]*/g, "[token]")
    .replace(/Bearer\s+\S+/gi, "Bearer [token]")
    .slice(0, 300);
}

function pathOf(url: string): string {
  try {
    return new URL(url).pathname;
  } catch {
    return "[unparsable address]";
  }
}

function plainError(error: unknown): string {
  if (error instanceof Finding || error instanceof NotApplicable) return error.message;
  const message = error instanceof Error ? error.message : String(error);
  // eslint-disable-next-line no-control-regex
  return `The step stopped unexpectedly (${scrub(message.replace(/\u001b\[[0-9;]*m/g, ""))}).`;
}

const CRASHED_EARLIER = "The page crashed at an earlier step, so this step could not be shown.";

interface Allowance {
  status: number;
  path: RegExp;
}

/** What a step can tell the recorder while it runs. */
export interface StepControl {
  /** A response with this status on a matching path is expected in this step and not reported. */
  allowResponse: (status: number, path: RegExp) => void;
  /** Console errors matching this are expected in this step and not reported. */
  allowConsole: (pattern: RegExp) => void;
  /** A finding that does not stop the step: the step goes on and is recorded as a finding. */
  note: (detail: string) => void;
  /** Runs axe now, on the page as it is; the step's record keeps these results. */
  runAxe: () => Promise<AxeResult[]>;
}

/** One axe violation, with axe's own one-line description of the rule. */
export interface AxeResult extends AxeIssue {
  help: string;
}

export interface StepOptions {
  /** Run axe after the step (default true). A step that called runAxe keeps those results regardless. */
  axe?: boolean;
}

export interface Displayed {
  account: string;
  dataset: string;
  status: string;
  export: string | null;
  summary: {
    source: string;
    validation: string;
    notice: string | null;
    sentences: { text: string; evidence: number[] }[];
  };
  evidence: {
    number: number;
    label: string;
    kind: string;
    n: string | null;
    suppressed: boolean;
    values: Record<string, string>;
  }[];
  cohort: { valuable: string; total: string; share: string };
  traits: {
    label: string;
    suppressed: boolean;
    share_valuable: string | null;
    share_all: string | null;
    lift: string | null;
    n_valuable: string | null;
    n_all: string | null;
  }[];
  holdout: {
    verdict: string;
    lift: string;
    threshold: string;
    matched: string;
    rate_matched: string;
    rate_all: string;
  };
  windows: { built: string; tested: string };
  /** The model-versus-rule card. */
  promising: {
    in_use: string;
    statement: string;
    reason: string;
    caption: string;
    rule_precision: string;
    model_precision: string;
    model_brier: string;
  };
}

/**
 * Records a walk: one JSON line per step in $WALK_OUT/<part>/steps.jsonl, a full-page
 * screenshot per step, and what the step left in the console, the network and axe.
 */
export class Walk {
  readonly dir: string;
  page: Page | null = null;
  /** In password mode nothing is captured until the app has loaded after sign-in. */
  appLoaded = false;
  private readonly records: StepRecord[] = [];
  private planned: { id: string; account: string }[] = [];
  private consoleErrors: string[] = [];
  private failedRequests: FailedRequest[] = [];
  private readonly counters = new Map<string, number>();
  private readonly attached = new WeakSet<BrowserContext>();
  private readonly crashedPages = new WeakSet<Page>();

  /** Prefix for this walk's files, so two browsers can record into one part folder. */
  readonly fileTag: string;

  constructor(
    readonly part: string,
    readonly browser: string,
  ) {
    this.fileTag = browser === "chromium" ? "" : `${browser}-`;
    this.dir = join(WALK_OUT, part);
    mkdirSync(this.dir, { recursive: true });
  }

  /** Listens to a context's console and network, so every page it opens is covered. */
  watch(context: BrowserContext, page: Page): void {
    this.page = page;
    page.on("crash", (crashed) => {
      this.crashedPages.add(crashed);
    });
    if (this.attached.has(context)) return;
    this.attached.add(context);
    context.on("console", (message) => {
      if (message.type() === "error") this.consoleErrors.push(scrub(message.text()));
    });
    context.on("weberror", (webError) => {
      this.consoleErrors.push(scrub(webError.error().message));
    });
    context.on("response", (response) => {
      if (response.status() >= 400) {
        this.failedRequests.push({
          method: response.request().method(),
          path: pathOf(response.url()),
          status: response.status(),
        });
      }
    });
    context.on("requestfailed", (request) => {
      const failure = request.failure()?.errorText ?? "";
      // A request the browser cancelled on navigation (an open stream, say) is not a failure.
      if (/abort|cancel/i.test(failure)) return;
      this.failedRequests.push({ method: request.method(), path: pathOf(request.url()), status: 0 });
    });
  }

  /** The steps this walk means to record, so a walk cut short still records each one. */
  plan(steps: { id: string; account: string }[]): void {
    this.planned.push(...steps);
  }

  /** The next number for a per-account file such as displayed-<account>-<n>.json. */
  nextNumber(account: string): number {
    const next = (this.counters.get(account) ?? 0) + 1;
    this.counters.set(account, next);
    return next;
  }

  writeDisplayed(account: string, n: number, displayed: Displayed): string {
    const file = `displayed-${this.fileTag}${account}-${String(n)}.json`;
    writeFileSync(join(this.dir, file), `${JSON.stringify(displayed, null, 2)}\n`);
    return file;
  }

  async step(
    id: string,
    account: string,
    run: (control: StepControl) => Promise<void>,
    options: StepOptions = {},
  ): Promise<StepRecord> {
    const started = Date.now();
    this.consoleErrors = [];
    this.failedRequests = [];
    const allowed: Allowance[] = [];
    const allowedConsole: RegExp[] = [];
    const notes: string[] = [];
    const axeRun: { results: AxeResult[] | null } = { results: null };
    const control: StepControl = {
      allowResponse: (status, path) => allowed.push({ status, path }),
      allowConsole: (pattern) => allowedConsole.push(pattern),
      note: (detail) => notes.push(detail),
      runAxe: async () => {
        axeRun.results = await this.axe();
        return axeRun.results;
      },
    };

    const crashedBefore = this.pageCrashed();
    let crashedDuring = false;
    let outcome: Outcome = "ok";
    let detail = "";
    try {
      await run(control);
      if (notes.length > 0) {
        outcome = "finding";
        detail = notes.join(" ");
      }
    } catch (error) {
      if (!(error instanceof Finding) && error instanceof Error && /\b(page|target) crashed\b/i.test(error.message)) {
        crashedDuring = true;
      }
      if (error instanceof NotApplicable && notes.length === 0) {
        outcome = "not-applicable";
        detail = error.message;
      } else {
        outcome = "finding";
        detail = [...notes, plainError(error)].join(" ");
      }
    }
    // A crashed page is reported as a crash, whatever check failed because of it.
    if (crashedDuring || this.pageCrashed()) {
      outcome = "finding";
      detail = crashedBefore ? CRASHED_EARLIER : "The page crashed during this step, so the step could not be completed.";
    }
    const ms = Date.now() - started;

    const consoleErrors = this.consoleErrors.filter((text) => !allowedConsole.some((pattern) => pattern.test(text)));
    const failedRequests = this.failedRequests.filter(
      (request) => !allowed.some((allow) => allow.status === request.status && allow.path.test(request.path)),
    );
    const record: StepRecord = {
      part: this.part,
      account,
      browser: this.browser,
      step: id,
      viewport: this.viewport(),
      theme: await this.theme(),
      outcome,
      detail,
      ms,
      consoleErrors,
      failedRequests,
      axe: (axeRun.results ?? (options.axe === false ? [] : await this.axe())).map(({ id: rule, impact, count, target }) => ({
        id: rule,
        impact,
        count,
        target,
      })),
      screenshot: await this.screenshot(`${this.fileTag}${account}-${id}.png`),
    };
    this.write(record);
    return record;
  }

  /** Records each planned step the walk never reached, so the record is complete. */
  async recordMissing(reason: string): Promise<void> {
    const why = this.pageCrashed() ? CRASHED_EARLIER : reason;
    for (const { id, account } of this.planned) {
      if (this.records.some((record) => record.step === id && record.account === account)) continue;
      this.write({
        part: this.part,
        account,
        browser: this.browser,
        step: id,
        viewport: this.viewport(),
        theme: await this.theme(),
        outcome: "finding",
        detail: why,
        ms: 0,
        consoleErrors: [],
        failedRequests: [],
        axe: [],
        screenshot: await this.screenshot(`${this.fileTag}${account}-${id}.png`),
      });
    }
  }

  /** In strict mode, what this walk found that should fail the run. */
  strictProblems(): string[] {
    return this.records.flatMap((record) => {
      const where = `${record.account} ${record.step}`;
      const problems: string[] = [];
      if (record.outcome === "finding") problems.push(`${where}: ${record.detail}`);
      for (const text of record.consoleErrors) problems.push(`${where}: console error ${text}`);
      for (const request of record.failedRequests) {
        problems.push(`${where}: ${request.method} ${request.path} answered ${String(request.status)}`);
      }
      for (const issue of record.axe) {
        if (issue.impact === "serious" || issue.impact === "critical") {
          problems.push(`${where}: accessibility ${issue.id} (${issue.impact}) on ${String(issue.count)} elements`);
        }
      }
      return problems;
    });
  }

  private write(record: StepRecord): void {
    this.records.push(record);
    appendFileSync(join(this.dir, "steps.jsonl"), `${JSON.stringify(record)}\n`);
    if (record.outcome !== "ok") {
      process.stdout.write(`${record.part} ${record.account} ${record.step} ${record.outcome}: ${record.detail}\n`);
    }
  }

  /** True once the browser has reported that the walk's current page crashed. */
  pageCrashed(): boolean {
    return this.page !== null && this.crashedPages.has(this.page);
  }

  private livePage(): Page | null {
    return this.page && !this.page.isClosed() && !this.pageCrashed() ? this.page : null;
  }

  private captureTarget(): Page | null {
    return !PASSWORD_MODE || this.appLoaded ? this.livePage() : null;
  }

  private viewport(): string {
    const size = this.livePage()?.viewportSize();
    return size ? `${String(size.width)}x${String(size.height)}` : "1440x900";
  }

  private async theme(): Promise<"light" | "dark"> {
    const page = this.livePage();
    if (!page) return "light";
    try {
      const dark = await page.evaluate(() => window.matchMedia("(prefers-color-scheme: dark)").matches);
      return dark ? "dark" : "light";
    } catch {
      return "light";
    }
  }

  private async axe(): Promise<AxeResult[]> {
    const page = this.captureTarget();
    if (!page) return [];
    try {
      const results = await new AxeBuilder({ page }).analyze();
      return results.violations.map((violation) => ({
        id: violation.id,
        impact: violation.impact ?? "unknown",
        count: violation.nodes.length,
        target: violation.nodes[0]?.target.map(String).join(" ") ?? "",
        help: violation.help,
      }));
    } catch {
      return [];
    }
  }

  private async screenshot(file: string): Promise<string> {
    const page = this.captureTarget();
    if (!page) return "";
    try {
      await page.screenshot({ path: join(this.dir, file), fullPage: true, timeout: 15_000 });
      return file;
    } catch {
      return "";
    }
  }
}
