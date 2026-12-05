// Wire types for the HTTP API (build spec section 7). Field names are the API's,
// character for character; ISO timestamps and UUIDs arrive as strings.

export type Tier = "computed" | "learned" | "decision" | "generated";

export interface Provenance {
  tier: Tier;
  method: string;
  detail: string | null;
}

export interface GateCheck {
  code: string;
  severity: "error" | "warning";
  column: string | null;
  message: string;
  sample_count: number;
}

export interface GateReport {
  accepted: boolean;
  row_count: number;
  columns: string[];
  checks: GateCheck[];
  provenance: Provenance;
}

export interface Dataset {
  id: string;
  name: string;
  status: "accepted" | "rejected";
  row_count: number;
  customer_count: number;
  period_start: string | null;
  period_end: string | null;
  sha256: string;
  uploaded_by: string;
  created_at: string;
  gate_report: GateReport;
}

export type EvidenceKind = "cohort" | "trait" | "holdout" | "model_comparison";

export interface Evidence {
  id: string;
  kind: EvidenceKind;
  label: string;
  values: Record<string, number | string>;
  n: number | null;
  suppressed: boolean;
}

export interface Trait {
  evidence_id: string;
  key: string;
  label: string;
  share_valuable: number | null;
  share_all: number | null;
  lift: number | null;
  n_valuable: number | null;
  n_all: number | null;
  suppressed: boolean;
  provenance: Provenance;
}

export interface Claim {
  text: string;
  evidence_ids: string[];
}

export interface ValidationCheck {
  name: string;
  passed: boolean;
  tier: string;
  detail: string | null;
}

export interface Narrative {
  source: "llm" | "template";
  provider: string;
  claims: Claim[];
  validation: {
    status: "passed" | "rejected" | "skipped";
    checks: ValidationCheck[];
    reasons: string[];
  };
  provenance: Provenance;
}

export type ProfileStatus = "validated" | "failed_validation" | "published";
export type PromisingMethod = "learned" | "computed";

export interface ProfileSummary {
  id: string;
  dataset_id: string;
  dataset_name: string;
  status: ProfileStatus;
  created_at: string;
  created_by: string;
  published_at: string | null;
  published_by: string | null;
  holdout_passed: boolean;
  promising_method: PromisingMethod;
}

export interface ProfileWindows {
  observation_start: string;
  cutoff: string;
  holdout_end: string;
}

export interface Cohort {
  total_customers: number;
  valuable_customers: number;
  definition: string;
  evidence_id: string;
  provenance: Provenance;
}

export interface Holdout {
  passed: boolean;
  metric: "lift";
  value: number;
  threshold: number;
  matched_customers: number;
  outcome_rate_matched: number;
  outcome_rate_all: number;
  evidence_id: string;
  provenance: Provenance;
}

export interface Promising {
  method: PromisingMethod;
  reason: string;
  k: number;
  evaluated_customers: number;
  margin_required: number;
  baseline: { name: string; precision_at_k: number };
  challenger: { name: string; precision_at_k: number; brier: number | null };
  evidence_id: string;
  provenance: Provenance;
}

export interface ProfileDetail extends ProfileSummary {
  windows: ProfileWindows;
  cohort: Cohort;
  traits: Trait[];
  holdout: Holdout;
  promising: Promising;
  narrative: Narrative;
  evidence: Evidence[];
  /** The build that produced this profile, when it was built with a build record. */
  build_id: string | null;
}

export type Segment = "valuable" | "promising";

export interface CustomerSummary {
  customer_ref: string;
  segments: Segment[];
  orders: number;
  total_spend_cents: number;
  last_purchase_at: string;
  promising_score: number | null;
  matched_traits: number;
}

export interface CustomerTransaction {
  id: string;
  occurred_at: string;
  amount_cents: number;
  category: string;
  channel: string;
}

export interface CustomerDetail extends CustomerSummary {
  profile_id: string;
  first_purchase_at: string;
  features: Record<string, number>;
  insight: {
    score: number;
    band: "low" | "medium" | "high";
    claims: Claim[];
    cited_evidence: Evidence[];
    provenance: Provenance;
  };
  promising: {
    score: number | null;
    method: PromisingMethod;
    provenance: Provenance;
  };
  transactions: CustomerTransaction[];
}

export interface Me {
  sub: string;
  name: string;
  email: string;
  roles: string[];
  tenant: { id: string; name: string; slug: string };
  /** The API's deployed build (BUILD_COMMIT). */
  build: string;
}

export interface ItemList<T> {
  items: T[];
}

export type SegmentFilter = "all" | Segment;

export interface CustomerPage {
  items: CustomerSummary[];
  total: number;
  limit: number;
  offset: number;
  profile_id: string;
}

export interface CustomerQuery {
  profileId?: string | undefined;
  q?: string | undefined;
  segment?: SegmentFilter | undefined;
  limit?: number | undefined;
  offset?: number | undefined;
}

export interface AuditEntry {
  seq: number;
  at: string;
  actor: string;
  action: string;
  resource: string;
  detail: Record<string, unknown>;
  prev_hash: string;
  hash: string;
}

export interface AuditPage {
  items: AuditEntry[];
  total: number;
}

export interface AuditVerification {
  valid: boolean;
  entries: number;
  first_invalid_seq: number | null;
}

export interface ProblemFieldError {
  field: string;
  message: string;
}
