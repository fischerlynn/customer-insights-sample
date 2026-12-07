import type { ReactNode } from "react";
import { Link } from "react-router";
import { ApiError } from "../api/client";
import { describeProblem } from "./problem";

export function Loading({ label }: { label: string }) {
  return (
    <p className="state state--loading" role="status" aria-live="polite">
      <span className="state__spinner" aria-hidden="true" />
      {label}
    </p>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="state state--empty">
      <p className="state__title">{title}</p>
      {children ? <div className="state__body">{children}</div> : null}
    </div>
  );
}

export interface ErrorViewProps {
  error: unknown;
  /** What failed, e.g. "The profile could not be loaded". */
  context?: string;
  /** Offered as a Try again button when the server could not be reached or failed. */
  onRetry?: () => void;
  /** Where to go when the record no longer exists, e.g. back to Profiles. */
  back?: { to: string; label: string };
  /** The kind of record, used when it no longer exists ("profile", "customer"). */
  subject?: string;
  /** How to fix what was sent, shown only when the request was refused as not valid. */
  fixHint?: ReactNode;
  /** The error is the whole page: its title is the page's main heading. */
  asPage?: boolean;
}

export function ErrorView({ error, context, onRetry, back, subject, fixHint, asPage = false }: ErrorViewProps) {
  const api = error instanceof ApiError ? error : null;
  const problem = describeProblem(error, subject);
  const title = context ?? problem.what;
  const retry = onRetry && (problem.kind === "unreachable" || problem.kind === "server" || problem.kind === "unknown");
  const next = problem.kind === "gone" && back ? `Go back to ${back.label} and choose another.` : problem.next;
  return (
    <div className="state state--error" role="alert">
      {asPage ? <h1 className="state__title">{title}</h1> : <p className="state__title">{title}</p>}
      {context ? <p className="state__body">{problem.what}</p> : null}
      {problem.detail ? <p className="state__body">{problem.detail}</p> : null}
      {api && problem.kind === "invalid" && api.fieldErrors.length > 0 ? (
        <ul className="state__fields">
          {api.fieldErrors.map((fieldError) => (
            <li key={`${fieldError.field}:${fieldError.message}`}>
              <code>{fieldError.field}</code> {fieldError.message}
            </li>
          ))}
        </ul>
      ) : null}
      <p className="state__body">{next}</p>
      {fixHint && problem.kind === "invalid" ? <div className="state__body">{fixHint}</div> : null}
      {retry || (problem.kind === "gone" && back) ? (
        <p className="state__actions">
          {retry ? (
            <button type="button" className="button" onClick={onRetry}>
              Try again
            </button>
          ) : null}
          {problem.kind === "gone" && back ? <Link to={back.to}>Back to {back.label}</Link> : null}
        </p>
      ) : null}
      {api?.requestId ? (
        <p className="state__meta">
          Request ID <code>{api.requestId}</code>
        </p>
      ) : null}
    </div>
  );
}
