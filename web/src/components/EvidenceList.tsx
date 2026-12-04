import type { Evidence } from "../api/types";
import { formatCount, formatValue, humanize } from "../format";
import { evidenceAnchor } from "./evidence";

const KIND_LABELS: Record<Evidence["kind"], string> = {
  cohort: "Cohort",
  trait: "Trait",
  holdout: "Holdout test",
  model_comparison: "Model comparison",
};

export function EvidenceRecord({ record, number, active }: { record: Evidence; number: number; active: boolean }) {
  const entries = Object.entries(record.values);
  return (
    <li
      id={evidenceAnchor(record.id)}
      className="evidence"
      data-active={active || undefined}
      data-suppressed={record.suppressed || undefined}
      tabIndex={-1}
      aria-current={active ? "true" : undefined}
    >
      <div className="evidence__head">
        <span className="evidence__number" aria-hidden="true">
          {number}
        </span>
        <div>
          <p className="evidence__label">
            <span className="visually-hidden">{`Evidence ${number}: `}</span>
            {record.label}
          </p>
          <p className="evidence__meta">
            {KIND_LABELS[record.kind]}
            {record.n !== null && !record.suppressed ? `, n = ${formatCount(record.n)}` : null}
          </p>
        </div>
      </div>
      {record.suppressed ? (
        <p className="withheld">withheld: group too small</p>
      ) : entries.length > 0 ? (
        <dl className="evidence__values">
          {entries.map(([key, value]) => (
            <div key={key}>
              <dt>{humanize(key)}</dt>
              <dd>{formatValue(value)}</dd>
            </div>
          ))}
        </dl>
      ) : null}
      <p className="evidence__id">
        ID <code>{record.id}</code>
      </p>
    </li>
  );
}

interface EvidenceListProps {
  evidence: readonly Evidence[];
  numbers: ReadonlyMap<string, number>;
  activeId: string | null;
}

export function EvidenceList({ evidence, numbers, activeId }: EvidenceListProps) {
  if (evidence.length === 0) return <p className="muted">No evidence records.</p>;
  return (
    <ol className="evidence-list">
      {evidence.map((record) => (
        <EvidenceRecord
          key={record.id}
          record={record}
          number={numbers.get(record.id) ?? 0}
          active={record.id === activeId}
        />
      ))}
    </ol>
  );
}
