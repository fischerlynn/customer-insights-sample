import type { CustomerDetail } from "../api/types";
import { ClaimList } from "./ClaimList";
import { useEvidenceFocus, useEvidenceIndex } from "./evidence";
import { EvidenceList } from "./EvidenceList";
import { TierBadge } from "./TierBadge";

const BAND_LABELS: Record<CustomerDetail["insight"]["band"], string> = {
  low: "Low fit",
  medium: "Medium fit",
  high: "High fit",
};

/** How well one customer matches the profile, with the evidence behind each statement. */
export function InsightPanel({ insight }: { insight: CustomerDetail["insight"] }) {
  const index = useEvidenceIndex(insight.cited_evidence);
  const { activeId, activate } = useEvidenceFocus();
  const score = Math.max(0, Math.min(100, insight.score));

  return (
    <section className="panel insight" aria-labelledby="insight-heading">
      <header className="panel__head">
        <h2 id="insight-heading">Profile fit</h2>
        <TierBadge {...insight.provenance} showMethod />
      </header>
      <div className="insight__score" data-band={insight.band}>
        <p className="insight__number">
          <span data-testid="insight-score">{score}</span>
          <span className="insight__of"> / 100</span>
        </p>
        <p className="insight__band">{BAND_LABELS[insight.band]}</p>
        <meter className="visually-hidden" min={0} max={100} low={34} high={67} optimum={100} value={score}>
          {score} out of 100
        </meter>
        <span className="scale" aria-hidden="true">
          <span className="scale__fill" style={{ width: `${score}%` }} />
        </span>
      </div>
      <p className="panel__sub">
        The share of the profile’s traits this customer matches, counting only traits that are more common among the most
        valuable customers than among all customers (lift above 1) and not withheld for a small group. No model is
        involved.
      </p>
      {insight.claims.length > 0 ? (
        <ClaimList
          claims={insight.claims}
          numbers={index.numbers}
          labels={index.labels}
          activeId={activeId}
          onCite={activate}
        />
      ) : (
        <p className="muted">No statements for this customer.</p>
      )}
      <h3 className="subhead">Cited evidence</h3>
      <EvidenceList evidence={insight.cited_evidence} numbers={index.numbers} activeId={activeId} />
    </section>
  );
}
