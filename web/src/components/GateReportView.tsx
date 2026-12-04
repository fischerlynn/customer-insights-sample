import type { GateCheck, GateReport } from "../api/types";
import { formatCount, humanize } from "../format";
import { TierBadge } from "./TierBadge";

function CheckItem({ check }: { check: GateCheck }) {
  return (
    <li className="gate-check" data-severity={check.severity}>
      <span className="gate-check__severity">{check.severity === "error" ? "Error" : "Warning"}</span>
      <span className="gate-check__message">
        {check.message}
        <span className="gate-check__meta">
          {humanize(check.code)}
          {check.column ? `, column ${check.column}` : ""}
          {check.sample_count > 0 ? `, ${formatCount(check.sample_count)} rows` : ""}
        </span>
      </span>
    </li>
  );
}

/** The privacy gate's verdict on an uploaded file. Counts only, never the offending values. */
export function GateReportView({ report }: { report: GateReport }) {
  const errors = report.checks.filter((check) => check.severity === "error");
  const warnings = report.checks.filter((check) => check.severity === "warning");
  return (
    <div className="gate-report" data-accepted={report.accepted}>
      <p className="gate-report__verdict">
        <span className="verdict" data-passed={report.accepted}>
          {report.accepted ? "Accepted" : "Rejected"}
        </span>
        <span>
          {formatCount(report.row_count)} rows, {report.columns.length} columns
        </span>
        <TierBadge {...report.provenance} />
      </p>
      {errors.length > 0 ? (
        <ul className="gate-checks" aria-label="Reasons the file was rejected">
          {errors.map((check) => (
            <CheckItem key={`${check.code}:${check.column ?? ""}`} check={check} />
          ))}
        </ul>
      ) : null}
      {warnings.length > 0 ? (
        <ul className="gate-checks" aria-label="Warnings">
          {warnings.map((check) => (
            <CheckItem key={`${check.code}:${check.column ?? ""}`} check={check} />
          ))}
        </ul>
      ) : null}
      {report.checks.length === 0 ? <p className="muted">Every check passed.</p> : null}
    </div>
  );
}
