"""Evidence records: storing them safely and showing them safely.

Suppression is enforced twice: a suppressed draft is stored without its
numbers, and the output converter blanks values and statistics regardless of
what the row holds.
"""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from insights_api.contracts import EvidenceDraft, EvidenceKind, EvidenceRecord, Provenance
from insights_api.models import Evidence
from insights_api.schemas import EvidenceOut, ProvenanceOut


def provenance_out(provenance: Provenance) -> ProvenanceOut:
    return ProvenanceOut(tier=provenance.tier, method=provenance.method, detail=provenance.detail)


def evidence_row(
    draft: EvidenceDraft, *, tenant_id: UUID, profile_id: UUID, evidence_id: UUID
) -> Evidence:
    return Evidence(
        tenant_id=tenant_id,
        id=evidence_id,
        profile_id=profile_id,
        key=draft.key,
        kind=draft.kind.value,
        label=draft.label,
        values={} if draft.suppressed else dict(draft.values),
        n=None if draft.suppressed else draft.n,
        suppressed=draft.suppressed,
    )


def evidence_record(row: Evidence) -> EvidenceRecord:
    """The narrative layer's view of a stored row."""
    return EvidenceRecord(
        id=str(row.id),
        kind=EvidenceKind(row.kind),
        label=row.label,
        values={} if row.suppressed else dict(row.values),
        n=None if row.suppressed else row.n,
        suppressed=row.suppressed,
    )


def evidence_out(row: Evidence) -> EvidenceOut:
    return EvidenceOut.model_validate(
        {
            "id": row.id,
            "kind": row.kind,
            "label": row.label,
            "values": {} if row.suppressed else row.values,
            "n": None if row.suppressed else row.n,
            "suppressed": row.suppressed,
        }
    )


def evidence_list(rows: Iterable[Evidence]) -> list[EvidenceOut]:
    return [evidence_out(row) for row in rows]
