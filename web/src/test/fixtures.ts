// Typed fixtures shaped exactly like the API contract (build spec section 7).
import type {
  AuditPage,
  CustomerDetail,
  CustomerPage,
  CustomerSummary,
  Dataset,
  Evidence,
  Me,
  Narrative,
  ProfileDetail,
  ProfileSummary,
  Trait,
} from "../api/types";

export const ORCHARD_TENANT_ID = "11111111-1111-4111-8111-111111111111";

export const analystMe: Me = {
  sub: "orchard-analyst",
  name: "Orchard Analyst",
  email: "orchard-analyst@demo.example",
  roles: ["analyst"],
  tenant: { id: ORCHARD_TENANT_ID, name: "Orchard Demo Retail", slug: "orchard" },
  build: "local",
};

export const adminMe: Me = {
  ...analystMe,
  sub: "orchard-admin",
  name: "Orchard Admin",
  email: "orchard-admin@demo.example",
  roles: ["admin"],
};

export const computed = (method: string, detail: string | null = null) =>
  ({ tier: "computed", method, detail }) as const;

export const acceptedDataset: Dataset = {
  id: "0b8f6a52-6f0e-4c1e-9d8a-1d1c3f1e0a01",
  name: "Orchard purchases 2025",
  status: "accepted",
  row_count: 48210,
  customer_count: 3120,
  period_start: "2024-01-01T00:00:00Z",
  period_end: "2025-12-31T00:00:00Z",
  sha256: "a".repeat(64),
  uploaded_by: "orchard-admin",
  created_at: "2026-01-05T10:00:00Z",
  gate_report: {
    accepted: true,
    row_count: 48210,
    columns: ["customer_ref", "occurred_at", "amount", "category", "channel"],
    checks: [],
    provenance: computed("privacy_gate"),
  },
};

export const rejectedDataset: Dataset = {
  ...acceptedDataset,
  id: "0b8f6a52-6f0e-4c1e-9d8a-1d1c3f1e0a02",
  name: "Export with contact details",
  status: "rejected",
  row_count: 0,
  customer_count: 0,
  period_start: null,
  period_end: null,
  gate_report: {
    accepted: false,
    row_count: 120,
    columns: ["customer_ref", "occurred_at", "amount", "category", "channel", "email"],
    checks: [
      {
        code: "identifier_column",
        severity: "error",
        column: "email",
        message: "Column name looks like a direct identifier.",
        sample_count: 0,
      },
      {
        code: "email_value",
        severity: "error",
        column: "email",
        message: "Values look like e-mail addresses.",
        sample_count: 120,
      },
    ],
    provenance: computed("privacy_gate"),
  },
};

export const evidence: Evidence[] = [
  {
    id: "e0000000-0000-4000-8000-000000000001",
    kind: "cohort",
    label: "Top 20% of customers by spend before the cutoff",
    values: { valuable_customers: 624, total_customers: 3120 },
    n: 3120,
    suppressed: false,
  },
  {
    id: "e0000000-0000-4000-8000-000000000002",
    kind: "trait",
    label: "Bought in three or more categories",
    values: { share_valuable: 0.62, share_all: 0.21, lift: 2.95 },
    n: 3120,
    suppressed: false,
  },
  {
    id: "e0000000-0000-4000-8000-000000000003",
    kind: "trait",
    label: "Ordered through the phone channel",
    values: {},
    n: null,
    suppressed: true,
  },
  {
    id: "e0000000-0000-4000-8000-000000000004",
    kind: "holdout",
    label: "Holdout lift of matched customers",
    values: { lift: 1.84, threshold: 1.2 },
    n: 410,
    suppressed: false,
  },
  {
    id: "e0000000-0000-4000-8000-000000000005",
    kind: "model_comparison",
    label: "Rule versus model, precision at 100",
    values: { baseline: 0.31, challenger: 0.42 },
    n: 900,
    suppressed: false,
  },
];

export const traits: Trait[] = [
  {
    evidence_id: "e0000000-0000-4000-8000-000000000002",
    key: "multi_category",
    label: "Bought in three or more categories",
    share_valuable: 0.62,
    share_all: 0.21,
    lift: 2.95,
    n_valuable: 387,
    n_all: 655,
    suppressed: false,
    provenance: computed("lift"),
  },
  {
    evidence_id: "e0000000-0000-4000-8000-000000000003",
    key: "phone_channel",
    label: "Ordered through the phone channel",
    share_valuable: null,
    share_all: null,
    lift: null,
    n_valuable: null,
    n_all: null,
    suppressed: true,
    provenance: computed("suppression", "group below min_cell"),
  },
];

export const llmNarrative: Narrative = {
  source: "llm",
  provider: "stub",
  claims: [
    {
      text: "Valuable customers are about three times as likely to buy across three or more categories.",
      evidence_ids: ["e0000000-0000-4000-8000-000000000002"],
    },
    {
      text: "Customers matching the profile kept buying in the holdout period.",
      evidence_ids: ["e0000000-0000-4000-8000-000000000004", "e0000000-0000-4000-8000-000000000001"],
    },
  ],
  validation: {
    status: "passed",
    checks: [
      { name: "shape", passed: true, tier: "computed", detail: null },
      { name: "citations_exist", passed: true, tier: "computed", detail: null },
      { name: "numbers_match", passed: true, tier: "computed", detail: null },
      { name: "claims_supported", passed: true, tier: "decision", detail: "2 of 2 supported" },
    ],
    reasons: [],
  },
  provenance: { tier: "generated", method: "stub", detail: null },
};

export const rejectedNarrative: Narrative = {
  source: "template",
  provider: "stub_unfaithful",
  claims: [
    {
      text: "624 of 3,120 customers are in the valuable group.",
      evidence_ids: ["e0000000-0000-4000-8000-000000000001"],
    },
  ],
  validation: {
    status: "rejected",
    checks: [
      { name: "shape", passed: true, tier: "computed", detail: null },
      { name: "citations_exist", passed: false, tier: "computed", detail: "1 unknown evidence id" },
    ],
    reasons: ["Claim 2 cites evidence that does not exist for this profile."],
  },
  provenance: computed("template"),
};

export const publishedSummary: ProfileSummary = {
  id: "f0000000-0000-4000-8000-000000000001",
  dataset_id: acceptedDataset.id,
  dataset_name: acceptedDataset.name,
  status: "published",
  created_at: "2026-01-05T10:05:00Z",
  created_by: "orchard-admin",
  published_at: "2026-01-06T09:00:00Z",
  published_by: "orchard-admin",
  holdout_passed: true,
  promising_method: "learned",
};

export const profileDetail: ProfileDetail = {
  ...publishedSummary,
  windows: {
    observation_start: "2024-01-01T00:00:00Z",
    cutoff: "2025-07-01T00:00:00Z",
    holdout_end: "2025-12-31T00:00:00Z",
  },
  cohort: {
    total_customers: 3120,
    valuable_customers: 624,
    definition: "Top 20% of customers by spend before the cutoff.",
    evidence_id: "e0000000-0000-4000-8000-000000000001",
    provenance: computed("spend_rank"),
  },
  traits,
  holdout: {
    passed: true,
    metric: "lift",
    value: 1.84,
    threshold: 1.2,
    matched_customers: 410,
    outcome_rate_matched: 0.46,
    outcome_rate_all: 0.25,
    evidence_id: "e0000000-0000-4000-8000-000000000004",
    provenance: computed("holdout_lift"),
  },
  promising: {
    method: "learned",
    reason: "Logistic model precision at 100 exceeded the rule by more than the margin.",
    k: 100,
    evaluated_customers: 900,
    margin_required: 0.05,
    baseline: { name: "recency_frequency_spend", precision_at_k: 0.31 },
    challenger: { name: "logistic_regression", precision_at_k: 0.42, brier: 0.162 },
    evidence_id: "e0000000-0000-4000-8000-000000000005",
    provenance: { tier: "learned", method: "logistic_regression", detail: null },
  },
  narrative: llmNarrative,
  evidence,
  build_id: null,
};

export const validatedProfile: ProfileDetail = {
  ...profileDetail,
  status: "validated",
  published_at: null,
  published_by: null,
};

export const customerSummaries: CustomerSummary[] = [
  {
    customer_ref: "c_9f3a2b7d10",
    segments: ["valuable"],
    orders: 41,
    total_spend_cents: 1_234_567,
    last_purchase_at: "2025-12-20T12:00:00Z",
    promising_score: null,
    matched_traits: 3,
  },
  {
    customer_ref: "c_1a2b3c4d5e",
    segments: ["promising"],
    orders: 6,
    total_spend_cents: 45_000,
    last_purchase_at: "2025-12-28T12:00:00Z",
    promising_score: 0.81,
    matched_traits: 2,
  },
];

export const customerPage: CustomerPage = {
  items: customerSummaries,
  total: 2,
  limit: 25,
  offset: 0,
  profile_id: publishedSummary.id,
};

export const customerDetail: CustomerDetail = {
  ...customerSummaries[1]!,
  profile_id: publishedSummary.id,
  first_purchase_at: "2025-09-01T12:00:00Z",
  features: { recency_days: 3, frequency: 6, monetary_cents: 45000 },
  insight: {
    score: 67,
    band: "high",
    claims: [
      {
        text: "Bought in three or more categories, like 62% of valuable customers.",
        evidence_ids: ["e0000000-0000-4000-8000-000000000002"],
      },
    ],
    cited_evidence: [evidence[1]!],
    provenance: computed("trait_match"),
  },
  promising: {
    score: 0.81,
    method: "learned",
    provenance: { tier: "learned", method: "logistic_regression", detail: null },
  },
  transactions: [
    {
      id: "d0000000-0000-4000-8000-000000000001",
      occurred_at: "2025-12-28T12:00:00Z",
      amount_cents: 7_500,
      category: "garden",
      channel: "web",
    },
  ],
};

export const auditPage: AuditPage = {
  items: [
    {
      seq: 2,
      at: "2026-01-06T09:00:00Z",
      actor: "orchard-admin",
      action: "profile.published",
      resource: `profile:${publishedSummary.id}`,
      detail: {},
      prev_hash: "1".repeat(64),
      hash: "2".repeat(64),
    },
  ],
  total: 1,
};
