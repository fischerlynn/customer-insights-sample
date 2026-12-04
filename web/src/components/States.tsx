import type { ReactNode } from "react";
import { ApiError } from "../api/client";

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

export function ErrorView({ error, context }: { error: unknown; context?: string }) {
  const api = error instanceof ApiError ? error : null;
  const title = api?.title ?? (error instanceof Error ? error.message : "Something went wrong");
  return (
    <div className="state state--error" role="alert">
      <p className="state__title">{context ? `${context}: ${title}` : title}</p>
      {api?.detail ? <p className="state__body">{api.detail}</p> : null}
      {api && api.fieldErrors.length > 0 ? (
        <ul className="state__fields">
          {api.fieldErrors.map((fieldError) => (
            <li key={`${fieldError.field}:${fieldError.message}`}>
              <code>{fieldError.field}</code> {fieldError.message}
            </li>
          ))}
        </ul>
      ) : null}
      {api?.requestId ? (
        <p className="state__meta">
          Request ID <code>{api.requestId}</code>
        </p>
      ) : null}
    </div>
  );
}
