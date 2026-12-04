import type { Dataset, ProfileStatus } from "../api/types";

type Status = Dataset["status"] | ProfileStatus;

const LABELS: Record<Status, string> = {
  accepted: "Accepted",
  rejected: "Rejected",
  validated: "Validated",
  failed_validation: "Failed validation",
  published: "Published",
};

const TONES: Record<Status, "good" | "bad" | "neutral"> = {
  accepted: "good",
  rejected: "bad",
  validated: "neutral",
  failed_validation: "bad",
  published: "good",
};

export function StatusPill({ status }: { status: Status }) {
  return (
    <span className="pill" data-tone={TONES[status]}>
      {LABELS[status]}
    </span>
  );
}
