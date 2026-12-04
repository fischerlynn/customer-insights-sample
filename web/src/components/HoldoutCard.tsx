import type { Holdout } from "../api/types";
import { formatCount, formatLift, formatShare } from "../format";
import { CiteButton } from "./CiteButton";
import type { EvidenceIndex } from "./evidence";
import { TierBadge } from "./TierBadge";

interface HoldoutCardProps {
  holdout: Holdout;
  index: EvidenceIndex;
  onCite: (evidenceId: string) => void;
}

/** The held-out test a profile must pass before it may be published. */
export function HoldoutCard({ holdout, index, onCite }: HoldoutCardProps) {
  return (
    <section className="panel gate" data-passed={holdout.passed} aria-labelledby="holdout-heading">
      <header className="panel__head">
        <h2 id="holdout-heading">Holdout test</h2>
        <TierBadge {...holdout.provenance} />
      </header>
      <p className="gate__verdict">
        <span className="verdict" data-passed={holdout.passed}>
          {holdout.passed ? "Passed" : "Failed"}
        </span>
        <span>
          {formatLift(holdout.value)} {holdout.metric} against a threshold of {formatLift(holdout.threshold)}
        </span>
      </p>
      <p className="panel__sub">
        Customers who matched the profile before the cutoff were checked against what they did afterwards, in history the
        profile never saw.
      </p>
      <dl className="facts">
        <div>
          <dt>Matched customers</dt>
          <dd>{formatCount(holdout.matched_customers)}</dd>
        </div>
        <div>
          <dt>Outcome rate, matched</dt>
          <dd>{formatShare(holdout.outcome_rate_matched)}</dd>
        </div>
        <div>
          <dt>Outcome rate, everyone</dt>
          <dd>{formatShare(holdout.outcome_rate_all)}</dd>
        </div>
      </dl>
      <CiteButton evidenceId={holdout.evidence_id} index={index} onCite={onCite} />
    </section>
  );
}
