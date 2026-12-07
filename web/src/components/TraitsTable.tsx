import { useId, type CSSProperties } from "react";
import type { Trait } from "../api/types";
import { formatCount, formatLift, formatShare } from "../format";
import type { EvidenceIndex } from "./evidence";
import { TierBadge } from "./TierBadge";

interface TraitsTableProps {
  traits: readonly Trait[];
  index?: EvidenceIndex;
  onCite?: (evidenceId: string) => void;
}

function LiftCell({ lift, scale }: { lift: number; scale: number }) {
  const style = {
    "--lift-width": `${Math.min(lift / scale, 1) * 100}%`,
    "--lift-baseline": `${(1 / scale) * 100}%`,
  } as CSSProperties;
  return (
    <div className="lift" style={style} data-direction={lift >= 1 ? "over" : "under"}>
      <span className="lift__track" aria-hidden="true">
        <span className="lift__bar" />
        <span className="lift__baseline" />
      </span>
      <span className="lift__value">{formatLift(lift)}</span>
    </div>
  );
}

const optionalShare = (value: number | null) => (value === null ? "—" : formatShare(value));
const optionalCount = (value: number | null) => (value === null ? "—" : formatCount(value));

/** Profile traits. Suppressed rows show no numbers at all. */
export function TraitsTable({ traits, index, onCite }: TraitsTableProps) {
  const captionId = useId();
  if (traits.length === 0) return <p className="muted">This profile has no traits.</p>;
  const lifts = traits.flatMap((trait) => (trait.suppressed || trait.lift === null ? [] : [trait.lift]));
  const scale = Math.max(2, ...lifts);

  return (
    <div className="table-wrap" role="region" aria-labelledby={captionId} tabIndex={0}>
      <table className="table traits">
        <caption id={captionId}>
          How often each trait appears among valuable customers compared with everyone. Lift is the ratio of the two; the
          tick marks ×1, no difference.
        </caption>
        <thead>
          <tr>
            <th scope="col">Trait</th>
            <th scope="col" className="num">
              Valuable
            </th>
            <th scope="col" className="num">
              Everyone
            </th>
            <th scope="col">Lift</th>
            <th scope="col" className="num">
              Group sizes
              <span className="th-sub">valuable / all</span>
            </th>
            <th scope="col">Tier</th>
          </tr>
        </thead>
        <tbody>
          {traits.map((trait) => {
            const number = index?.numbers.get(trait.evidence_id);
            return (
              <tr key={trait.key} data-suppressed={trait.suppressed || undefined}>
                <th scope="row">
                  <span className="trait__label">{trait.label}</span>
                  {number !== undefined && onCite ? (
                    <button
                      type="button"
                      className="cite"
                      aria-label={`Show evidence ${number}: ${trait.label}`}
                      onClick={() => {
                        onCite(trait.evidence_id);
                      }}
                    >
                      {number}
                    </button>
                  ) : null}
                </th>
                {trait.suppressed ? (
                  <td colSpan={4} className="withheld">
                    withheld: group too small
                  </td>
                ) : (
                  <>
                    <td className="num">{optionalShare(trait.share_valuable)}</td>
                    <td className="num">{optionalShare(trait.share_all)}</td>
                    <td>{trait.lift === null ? "—" : <LiftCell lift={trait.lift} scale={scale} />}</td>
                    <td className="num">
                      {optionalCount(trait.n_valuable)} / {optionalCount(trait.n_all)}
                    </td>
                  </>
                )}
                <td>
                  <TierBadge {...trait.provenance} />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
