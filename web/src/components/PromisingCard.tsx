import type { Promising } from "../api/types";
import { formatCount, formatNumber, formatPoints, formatShare } from "../format";
import { CiteButton } from "./CiteButton";
import type { EvidenceIndex } from "./evidence";
import { TierBadge } from "./TierBadge";

interface PromisingCardProps {
  promising: Promising;
  index: EvidenceIndex;
  onCite: (evidenceId: string) => void;
}

function verdict(promising: Promising): string {
  const gain = formatPoints(promising.challenger.precision_at_k - promising.baseline.precision_at_k);
  const margin = formatPoints(promising.margin_required);
  return promising.method === "learned"
    ? `The learned model is used. It beat the rule by ${gain}, clearing the required margin of ${margin}.`
    : `The rule is used. The learned model changed precision by ${gain}, short of the required margin of ${margin}, so it did not earn its place.`;
}

/** Rule versus model for "promising" customers, and which one won. */
export function PromisingCard({ promising, index, onCite }: PromisingCardProps) {
  const rows = [
    { key: "baseline", tier: "computed", role: "Rule", ...promising.baseline, brier: null },
    { key: "challenger", tier: "learned", role: "Model", ...promising.challenger },
  ] as const;
  const usedKey = promising.method === "learned" ? "challenger" : "baseline";

  return (
    <section className="panel gate" data-method={promising.method} aria-labelledby="promising-heading">
      <header className="panel__head">
        <h2 id="promising-heading">Promising-customer method</h2>
        <TierBadge {...promising.provenance} />
      </header>
      <p className="gate__statement">{verdict(promising)}</p>
      <p className="panel__sub">{promising.reason}</p>
      <table className="table table--compact versus">
        <caption>
          Precision at {formatCount(promising.k)} on a later snapshot, {formatCount(promising.evaluated_customers)} customers
          evaluated
        </caption>
        <thead>
          <tr>
            <th scope="col">Method</th>
            <th scope="col" className="num">
              Precision
            </th>
            <th scope="col" className="num">
              Brier
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key} data-used={row.key === usedKey || undefined}>
              <th scope="row">
                <TierBadge tier={row.tier} />
                {row.key === usedKey ? <strong className="versus__used">In use</strong> : null}
                <span className="versus__name">
                  {row.role}: {row.name}
                </span>
              </th>
              <td className="num">
                <span className="meter" aria-hidden="true">
                  <span className="meter__fill" style={{ width: `${Math.min(row.precision_at_k, 1) * 100}%` }} />
                </span>
                {formatShare(row.precision_at_k)}
              </td>
              <td className="num">{row.brier === null ? "—" : formatNumber(row.brier)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <CiteButton evidenceId={promising.evidence_id} index={index} onCite={onCite} />
    </section>
  );
}
