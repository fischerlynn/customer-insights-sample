import { formatCount } from "../format";

interface PaginationProps {
  total: number;
  limit: number;
  offset: number;
  onChange: (offset: number) => void;
  label: string;
}

export function Pagination({ total, limit, offset, onChange, label }: PaginationProps) {
  if (total === 0) return null;
  const first = offset + 1;
  const last = Math.min(offset + limit, total);
  return (
    <nav className="pagination" aria-label={label}>
      <p className="pagination__status" aria-live="polite">
        {formatCount(first)}–{formatCount(last)} of {formatCount(total)}
      </p>
      <div className="pagination__buttons">
        <button
          type="button"
          className="button button--quiet"
          disabled={offset === 0}
          onClick={() => {
            onChange(Math.max(0, offset - limit));
          }}
        >
          Previous
        </button>
        <button
          type="button"
          className="button button--quiet"
          disabled={last >= total}
          onClick={() => {
            onChange(offset + limit);
          }}
        >
          Next
        </button>
      </div>
    </nav>
  );
}
