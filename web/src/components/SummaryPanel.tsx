import type { Narrative } from "../api/types";
import { humanize } from "../format";
import { ClaimList } from "./ClaimList";
import type { EvidenceIndex } from "./evidence";
import { TierBadge } from "./TierBadge";

interface SummaryPanelProps {
  narrative: Narrative;
  index: EvidenceIndex;
  activeId: string | null;
  onCite: (evidenceId: string) => void;
}

function TemplateNotice({ validation }: { validation: Narrative["validation"] }) {
  if (validation.status === "rejected") {
    return (
      <div className="notice notice--warn" role="note">
        <p className="notice__title">The model’s text was rejected, so this summary comes from a fixed template.</p>
        {validation.reasons.length > 0 ? (
          <ul className="notice__reasons" aria-label="Why the model’s text was rejected">
            {validation.reasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        ) : null}
      </div>
    );
  }
  return (
    <div className="notice" role="note">
      <p className="notice__title">
        {validation.status === "skipped"
          ? "Model text was never requested for this profile, so this summary comes from a fixed template."
          : "This summary comes from a fixed template; no model wrote any of it."}
      </p>
      {validation.reasons.length > 0 ? (
        <ul className="notice__reasons">
          {validation.reasons.map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

export function SummaryPanel({ narrative, index, activeId, onCite }: SummaryPanelProps) {
  const { validation } = narrative;
  return (
    <section className="panel summary" data-source={narrative.source} aria-labelledby="summary-heading">
      <header className="panel__head">
        <h2 id="summary-heading">Written summary</h2>
        <TierBadge {...narrative.provenance} showMethod />
      </header>
      <p className="panel__sub">
        {narrative.source !== "llm"
          ? `Filled in from a template (provider: ${narrative.provider}).`
          : narrative.provider.startsWith("stub")
            ? `Written by the offline stand-in for a language model (${narrative.provider}; no model was called), then checked against the evidence like any model text before it was stored.`
            : `Written by a language model (${narrative.provider}), then checked against the evidence before it was stored.`}
      </p>
      {narrative.source === "template" ? <TemplateNotice validation={validation} /> : null}
      {narrative.claims.length > 0 ? (
        <ClaimList
          claims={narrative.claims}
          numbers={index.numbers}
          labels={index.labels}
          activeId={activeId}
          onCite={onCite}
        />
      ) : (
        <p className="muted">The summary has no claims.</p>
      )}
      <details className="checks" open={validation.status !== "passed"}>
        <summary>
          Validation {validation.status} ({validation.checks.filter((check) => check.passed).length} of{" "}
          {validation.checks.length} checks passed)
        </summary>
        {validation.checks.length > 0 ? (
          <table className="table table--compact">
            <caption className="visually-hidden">Checks run on the summary, cheapest first</caption>
            <thead>
              <tr>
                <th scope="col">Check</th>
                <th scope="col">Result</th>
                <th scope="col">Performed by</th>
                <th scope="col">Detail</th>
              </tr>
            </thead>
            <tbody>
              {validation.checks.map((check) => (
                <tr key={check.name}>
                  <th scope="row">{humanize(check.name)}</th>
                  <td>
                    <span className="verdict" data-passed={check.passed}>
                      {check.passed ? "Passed" : "Failed"}
                    </span>
                  </td>
                  <td>
                    <TierBadge tier={check.tier} />
                  </td>
                  <td>{check.detail ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="muted">No checks were run.</p>
        )}
      </details>
    </section>
  );
}
