import { ApiError } from "../api/client";

/** When the daily decision-model allowance resets: from `Retry-After`, else the next 00:00 UTC (the API's rule). */
function resetTime(error: ApiError, now: Date): Date {
  if (error.retryAfterSeconds !== null) return new Date(now.getTime() + error.retryAfterSeconds * 1000);
  return new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + 1));
}

function describeReset(at: Date, now: Date): string {
  const time = at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const utc = `${String(at.getUTCHours()).padStart(2, "0")}:${String(at.getUTCMinutes()).padStart(2, "0")} UTC`;
  const sameDay = at.toDateString() === now.toDateString();
  const day = sameDay ? "today" : at.toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" });
  return `The limit resets at ${time} your time ${day} (${utc}). Try again after that.`;
}

/**
 * The refusal in one sentence with its numbers (needed, remaining, limit). The server's own
 * reset wording is left out: the reset sentence that follows says it, in local time and UTC.
 */
function describeLimit(detail: string | null): string {
  const text = detail ?? "";
  const subject = /\bthis (\w+) could need\b/.exec(text)?.[1] ?? "request";
  const needed = /\bup to (\d+)/.exec(text)?.[1];
  const left = /\b(\d+) of (\d+)\b/.exec(text);
  const parts: string[] = [];
  if (needed !== undefined) parts.push(`this ${subject} needs up to ${needed} calls`);
  if (left) parts.push(`only ${left[1] ?? ""} of the ${left[2] ?? ""} allowed today remain`);
  if (parts.length > 0) return `The daily decision-model limit has been reached: ${parts.join(", but ")}.`;
  const rest = text.replace(/\s*The allowance resets[^.]*\./g, "").trim();
  return rest === "" ? "The daily decision-model limit has been reached." : rest;
}

export type ProblemKind =
  | "unreachable"
  | "gone"
  | "limit"
  | "session"
  | "forbidden"
  | "invalid"
  | "conflict"
  | "server"
  | "unknown";

export interface Problem {
  kind: ProblemKind;
  /** What happened, in plain words. */
  what: string;
  /** Text from the server worth showing (never an HTTP reason phrase or a programmer message). */
  detail: string | null;
  /** What the reader can do next. */
  next: string;
}

function unreachable(): Problem {
  return {
    kind: "unreachable",
    what: "The server could not be reached.",
    detail: null,
    next: "Check your connection, then try again.",
  };
}

/**
 * Turns any error into plain words. A record that does not exist and one that belongs to
 * another workspace both arrive as 404 and read exactly the same, whatever the server's detail says.
 */
export function describeProblem(error: unknown, subject = "record", now: Date = new Date()): Problem {
  if (!(error instanceof ApiError)) {
    if (error instanceof TypeError) {
      return unreachable();
    }
    return {
      kind: "unknown",
      what: "Something unexpected went wrong.",
      detail: null,
      next: "Reload the page and try again.",
    };
  }
  const { status } = error;
  if (status === 0) {
    return unreachable();
  }
  if (status === 404) {
    return {
      kind: "gone",
      what: `This ${subject} no longer exists. It may have been removed by a workspace reset.`,
      detail: null,
      next: "Go back to the list and choose another.",
    };
  }
  if (status === 429) {
    return {
      kind: "limit",
      what: describeLimit(error.detail),
      detail: null,
      next: describeReset(resetTime(error, now), now),
    };
  }
  if (status === 401) {
    return { kind: "session", what: "Your session has ended.", detail: null, next: "Sign in again to carry on." };
  }
  if (status === 403) {
    return {
      kind: "forbidden",
      what: "Your account is not allowed to do this.",
      detail: null,
      next: "Ask an admin of your workspace if you need it.",
    };
  }
  if (status === 409) {
    return {
      kind: "conflict",
      what: "This clashes with a change made elsewhere.",
      detail: error.detail,
      next: "Reload the page to see the latest state, then try again.",
    };
  }
  if (status >= 400 && status < 500) {
    return {
      kind: "invalid",
      what: "The request was not accepted.",
      detail: error.detail,
      next: "Check the details, then try again.",
    };
  }
  return {
    kind: "server",
    what: "Something went wrong on the server.",
    detail: status === 503 ? error.detail : null,
    next: "Try again in a moment. If it keeps happening, contact support with the request ID.",
  };
}

