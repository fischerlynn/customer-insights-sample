import { useBuildRecord, type BuildStage, type BuildStageName } from "../api/builds";
import { formatDate, formatDateTime, formatNumber, formatScore, humanize } from "../format";
import { ErrorView, Loading } from "./States";

export interface BuildTimelineProps {
  buildId: string;
}

const STAGE_LABELS: Record<BuildStageName, string> = {
  dataset: "Dataset read",
  features: "Features computed",
  cohort: "Valuable customers found",
  traits: "Traits tested",
  holdout: "Holdout test",
  model_vs_rule: "Model versus rule",
  narrative: "Summary written and checked",
  stored: "Profile stored",
};

const STAGE_STATUS: Record<BuildStage["status"], string> = { ok: "Done", failed: "Failed", skipped: "Skipped" };

const STAGE_TONE: Record<BuildStage["status"], "good" | "bad" | "neutral"> = {
  ok: "good",
  failed: "bad",
  skipped: "neutral",
};

const ISO_DATE = /^\d{4}-\d{2}-\d{2}T/;

function countValue(value: unknown): string {
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") return formatNumber(value);
  if (typeof value === "string") return ISO_DATE.test(value) ? formatDate(value) : value;
  if (value === null || value === undefined) return "—";
  return JSON.stringify(value);
}

interface SentenceCheck {
  name: string;
  passed: boolean | null;
  detail: string | null;
}

interface Sentence {
  text: string;
  checks: SentenceCheck[];
  decision_score: number | null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function sentencesOf(stage: BuildStage): Sentence[] {
  const raw = stage.detail.sentences;
  if (!Array.isArray(raw)) return [];
  return raw.filter(isRecord).map((item) => ({
    text: typeof item.text === "string" ? item.text : "",
    decision_score: typeof item.decision_score === "number" ? item.decision_score : null,
    checks: (Array.isArray(item.checks) ? item.checks : []).filter(isRecord).map((check) => ({
      name: typeof check.name === "string" ? check.name : "",
      passed: typeof check.passed === "boolean" ? check.passed : null,
      detail: typeof check.detail === "string" ? check.detail : null,
    })),
  }));
}

function checkResult(passed: boolean | null): string {
  if (passed === null) return "Not run";
  return passed ? "Passed" : "Failed";
}

function SentenceList({ sentences }: { sentences: Sentence[] }) {
  return (
    <ol className="build-sentences" aria-label="Summary sentences and their checks">
      {sentences.map((sentence, index) => (
        <li key={`${String(index)}:${sentence.text}`} className="build-sentence">
          <p className="build-sentence__text">{sentence.text}</p>
          <ul className="build-sentence__checks" aria-label={`Checks for sentence ${String(index + 1)}`}>
            {sentence.checks.map((check) => (
              <li key={check.name} data-passed={check.passed === null ? "not-run" : String(check.passed)}>
                <strong>{humanize(check.name)}:</strong> {checkResult(check.passed)}
                {check.detail ? <span className="cell-sub">{check.detail}</span> : null}
              </li>
            ))}
          </ul>
          <p className="cell-sub">
            {sentence.decision_score === null
              ? "Decision score: none (no decision model scored this sentence)"
              : `Decision score: ${formatScore(sentence.decision_score)}`}
          </p>
        </li>
      ))}
    </ol>
  );
}

/** One stage of a build: its name, status in words, summary and counts. */
export function StageItem({ stage }: { stage: BuildStage }) {
  const counts = Object.entries(stage.counts);
  const sentences = stage.stage === "narrative" ? sentencesOf(stage) : [];
  return (
    <li className="build-stage" data-stage={stage.stage} data-status={stage.status}>
      <p className="build-stage__head">
        <strong>{STAGE_LABELS[stage.stage]}</strong>{" "}
        <span className="pill" data-tone={STAGE_TONE[stage.status]}>
          {STAGE_STATUS[stage.status]}
        </span>{" "}
        <span className="cell-sub">{formatDateTime(stage.at)}</span>
      </p>
      <p>{stage.summary}</p>
      {counts.length > 0 ? (
        <dl className="facts facts--inline" aria-label={`${STAGE_LABELS[stage.stage]} counts`}>
          {counts.map(([key, value]) => (
            <div key={key}>
              <dt>{humanize(key)}</dt>
              <dd>{countValue(value)}</dd>
            </div>
          ))}
        </dl>
      ) : null}
      {sentences.length > 0 ? <SentenceList sentences={sentences} /> : null}
    </li>
  );
}

const BUILD_STATUS = { running: "Running", succeeded: "Succeeded", failed: "Failed" } as const;

/** The stored stages of the build that produced a profile. */
export function BuildTimeline({ buildId }: BuildTimelineProps) {
  const build = useBuildRecord(buildId);
  return (
    <section className="section build-timeline" aria-labelledby="build-timeline-heading">
      <h2 id="build-timeline-heading">How this profile was built</h2>
      {build.isPending ? (
        <Loading label="Loading the build record…" />
      ) : build.isError ? (
        <ErrorView
          error={build.error}
          context="The build record could not be loaded"
          subject="build record"
          onRetry={() => {
            void build.refetch();
          }}
        />
      ) : (
        <>
          <p className="section__lede">
            Build {BUILD_STATUS[build.data.status].toLowerCase()}: started {formatDateTime(build.data.started_at)} by{" "}
            {build.data.started_by}; {build.data.decision_calls} decision-model calls.
            {build.data.error ? ` Error: ${build.data.error}` : ""}
          </p>
          <ol className="build-stages" aria-label="Build stages">
            {build.data.stages.map((stage) => (
              <StageItem key={stage.seq} stage={stage} />
            ))}
          </ol>
        </>
      )}
    </section>
  );
}
