import { useId, useState } from "react";
import { useAudit, useVerifyAudit } from "../api/hooks";
import type { AuditVerification } from "../api/types";
import { Pagination } from "../components/Pagination";
import { Empty, ErrorView, Loading } from "../components/States";
import { formatCount, formatDateTime } from "../format";

const PAGE_SIZE = 50;

const shortHash = (hash: string) => hash.slice(0, 12);

function VerifyResult({ result }: { result: AuditVerification }) {
  return (
    <p className="verify__result" role="status" data-valid={result.valid} data-testid="verify-result">
      <span className="verdict" data-passed={result.valid}>
        {result.valid ? "Chain valid" : "Chain broken"}
      </span>
      {result.valid
        ? `All ${formatCount(result.entries)} entries link to the one before them.`
        : `${formatCount(result.entries)} entries checked; the first entry that does not match is #${result.first_invalid_seq ?? "?"}.`}
    </p>
  );
}

export function AuditPage() {
  const [offset, setOffset] = useState(0);
  const audit = useAudit(PAGE_SIZE, offset);
  const verify = useVerifyAudit();
  const captionId = useId();

  return (
    <>
      <h1 className="page__title">Audit log</h1>
      <section className="panel verify" aria-labelledby="verify-heading">
        <header className="panel__head">
          <h2 id="verify-heading">Hash chain</h2>
        </header>
        <p className="panel__sub">
          Each entry stores the hash of the previous one, so editing or deleting any entry breaks every hash after it.
        </p>
        <button
          type="button"
          className="button"
          disabled={verify.isPending}
          onClick={() => {
            verify.mutate();
          }}
        >
          {verify.isPending ? "Verifying…" : "Verify chain"}
        </button>
        {verify.isError ? <ErrorView error={verify.error} context="Verification failed" /> : null}
        {verify.data ? <VerifyResult result={verify.data} /> : null}
      </section>

      <section className="section" aria-labelledby="entries-heading">
        <h2 id="entries-heading">Entries</h2>
        {audit.isPending ? (
          <Loading label="Loading audit entries…" />
        ) : audit.isError ? (
          <ErrorView
            error={audit.error}
            context="The audit log could not be loaded"
            onRetry={() => {
              void audit.refetch();
            }}
          />
        ) : audit.data.items.length === 0 ? (
          <Empty title="No audit entries yet" />
        ) : (
          <>
            <div className="table-wrap" role="region" aria-labelledby={captionId} tabIndex={0}>
              <table className="table table--compact audit">
                <caption id={captionId} className="visually-hidden">Audit entries, newest first</caption>
                <thead>
                  <tr>
                    <th scope="col" className="num">
                      Seq
                    </th>
                    <th scope="col">When</th>
                    <th scope="col">Actor</th>
                    <th scope="col">Action</th>
                    <th scope="col">Resource</th>
                    <th scope="col">Hash</th>
                  </tr>
                </thead>
                <tbody>
                  {audit.data.items.map((entry) => (
                    <tr key={entry.seq}>
                      <th scope="row" className="num">
                        {entry.seq}
                      </th>
                      <td>{formatDateTime(entry.at)}</td>
                      <td>{entry.actor}</td>
                      <td>
                        <code>{entry.action}</code>
                      </td>
                      <td className="ref">{entry.resource}</td>
                      <td>
                        <code title={`hash ${entry.hash}, previous ${entry.prev_hash}`}>{shortHash(entry.hash)}</code>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination
              label="Audit pages"
              total={audit.data.total}
              limit={PAGE_SIZE}
              offset={offset}
              onChange={setOffset}
            />
          </>
        )}
      </section>
    </>
  );
}
