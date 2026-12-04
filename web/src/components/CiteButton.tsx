import type { EvidenceIndex } from "./evidence";

interface CiteButtonProps {
  evidenceId: string;
  index: EvidenceIndex;
  onCite: (evidenceId: string) => void;
}

/** A labelled link from a card to the evidence record behind it. */
export function CiteButton({ evidenceId, index, onCite }: CiteButtonProps) {
  const number = index.numbers.get(evidenceId);
  if (number === undefined) return null;
  return (
    <button
      type="button"
      className="link-button"
      onClick={() => {
        onCite(evidenceId);
      }}
    >
      See evidence {number}
    </button>
  );
}
