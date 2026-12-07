import type { Promising } from "../api/types";
import { formatCount, formatNumber, formatShare, formatWholePercent } from "../format";
import { CiteButton } from "./CiteButton";
import type { EvidenceIndex } from "./evidence";
import { TierBadge } from "./TierBadge";

interface PromisingCardProps {
  promising: Promising;
  index: EvidenceIndex;
  onCite: (evidenceId: string) => void;
}

/** The model's precision gain as a fraction of the rule's, as the API's rule (model_margin) defines it. */
function relativeGain(promising: Promising): number {
  const rule = promising.baseline.precision_at_k;
  return rule ? (promising.challenger.precision_at_k - rule) / rule : 0;
}

/** Gain and margin both in percent of the rule's precision, so they compare directly. */
function verdict(promising: Promising): string {
  const margin = `at least ${formatWholePercent(promising.margin_required)} higher than the rule's`;
  if (promising.method !== "learned" && promising.challenger.brier === null) {
    return "The rule is used. No learned model was fitted, so there was nothing to compare it with.";
  }
  const gain = relativeGain(promising);
  const amount = formatWholePercent(Math.abs(gain));
  const change =
    amount === formatWholePercent(0)
      ? "the same as the rule's"
      : `${amount} ${gain > 0 ? "higher" : "lower"} than the rule's`;
  return promising.method === "learned"
    ? `The learned model is used. Its precision was ${change}, clearing the required margin of ${margin}.`
    : `The rule is used. The learned model's precision was ${change}, short of the required margin of ${margin}, so it did not earn its place.`;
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
