// Display formatting. Locale comes from the browser; the synthetic data is
// denominated in US dollars, stored as integer cents.

const CURRENCY = "USD";

const money = new Intl.NumberFormat(undefined, { style: "currency", currency: CURRENCY });
const integer = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 });
const decimal = new Intl.NumberFormat(undefined, { maximumFractionDigits: 3 });
const percent = new Intl.NumberFormat(undefined, { style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1 });
const oneDp = new Intl.NumberFormat(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const twoDp =new Intl.NumberFormat(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const date = new Intl.DateTimeFormat(undefined, { year: "numeric", month: "short", day: "numeric" });
const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

export const formatMoney = (cents: number): string => money.format(cents / 100);
export const formatCount = (value: number): string => integer.format(value);
export const formatNumber = (value: number): string => decimal.format(value);
/** A 0..1 share as a percentage with one decimal place. */
export const formatShare = (value: number): string => percent.format(value);
export const formatLift = (value: number): string => `×${twoDp.format(value)}`;
export const formatScore = (value: number): string => twoDp.format(value);
/** A 0..1 difference expressed in percentage points. */
export const formatPoints = (value: number): string =>
  `${value >= 0 ? "+" : "−"}${oneDp.format(Math.abs(value) * 100)} pts`;

function parse(iso: string): Date | null {
  const parsed = new Date(iso);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

export function formatDate(iso: string | null): string {
  if (!iso) return "—";
  const parsed = parse(iso);
  return parsed ? date.format(parsed) : iso;
}

export function formatDateTime(iso: string | null): string {
  if (!iso) return "—";
  const parsed = parse(iso);
  return parsed ? dateTime.format(parsed) : iso;
}

export function formatPeriod(start: string | null, end: string | null): string {
  if (!start && !end) return "—";
  return `${formatDate(start)} – ${formatDate(end)}`;
}

/** Turns an API key such as `share_valuable` into "Share valuable". */
export function humanize(key: string): string {
  const words = key.replace(/[_-]+/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function formatValue(value: number | string): string {
  return typeof value === "number" ? formatNumber(value) : value;
}
