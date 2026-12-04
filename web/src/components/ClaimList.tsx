import type { Claim } from "../api/types";

interface ClaimListProps {
  claims: readonly Claim[];
  numbers: ReadonlyMap<string, number>;
  labels: ReadonlyMap<string, string>;
  activeId: string | null;
  onCite: (evidenceId: string) => void;
}

/** Sentences, each followed by chips that jump to the evidence they cite. */
export function ClaimList({ claims, numbers, labels, activeId, onCite }: ClaimListProps) {
  return (
    <ul className="claims">
      {claims.map((claim, index) => (
        <li key={`${index}:${claim.text}`} className="claim">
          <span className="claim__text">{claim.text}</span>{" "}
          <span className="claim__cites">
            {claim.evidence_ids.map((id) => {
              const number = numbers.get(id);
              if (number === undefined) {
                return (
                  <span key={id} className="cite cite--missing" title={`No evidence record ${id} on this page`}>
                    missing evidence
                  </span>
                );
              }
              return (
                <button
                  key={id}
                  type="button"
                  className="cite"
                  aria-pressed={activeId === id}
                  aria-label={`Show evidence ${number}: ${labels.get(id) ?? id}`}
                  onClick={() => {
                    onCite(id);
                  }}
                >
                  {number}
                </button>
              );
            })}
          </span>
        </li>
      ))}
    </ul>
  );
}
