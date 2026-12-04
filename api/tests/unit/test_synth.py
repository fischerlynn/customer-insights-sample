from __future__ import annotations

from pathlib import Path

import pytest

from insights_api.ingest import inspect_csv
from insights_api.synth import DATA_END, csv_with_identifiers, generate_transactions, to_csv

SAMPLES = Path(__file__).resolve().parents[3] / "samples"


@pytest.mark.parametrize("tenant", ["orchard", "harbor"])
def test_volume_and_period(tenant: str) -> None:
    rows = generate_transactions(tenant)
    assert 20_000 <= len(rows) <= 35_000
    assert len({r.customer_ref for r in rows}) == 2500
    assert max(r.occurred_at for r in rows) < DATA_END
    assert (DATA_END - min(r.occurred_at for r in rows)).days >= 28 * 30
    assert all(r.customer_ref.startswith("c_") and len(r.customer_ref) == 12 for r in rows)


def test_seeded_and_reproducible() -> None:
    assert generate_transactions("harbor", seed=3) == generate_transactions("harbor", seed=3)
    assert generate_transactions("harbor", seed=3) != generate_transactions("harbor", seed=4)


def test_unknown_tenant() -> None:
    with pytest.raises(ValueError, match="unknown tenant"):
        generate_transactions("nowhere")


def test_csv_round_trips_through_the_gate() -> None:
    rows = generate_transactions("orchard")[:500]
    result = inspect_csv(to_csv(rows))
    assert result.report.accepted and result.report.checks == ()
    assert list(result.rows) == rows


def test_identifier_file_is_rejected() -> None:
    result = inspect_csv(csv_with_identifiers())
    assert not result.report.accepted
    assert {"identifier_column", "email_values"} <= {c.code for c in result.report.checks}


def test_sample_files_behave_as_documented() -> None:
    clean = inspect_csv((SAMPLES / "clean-sample.csv").read_bytes())
    assert clean.report.accepted and 100 <= clean.report.row_count <= 1000
    dirty = inspect_csv((SAMPLES / "contains-identifiers.csv").read_bytes())
    assert not dirty.report.accepted and 100 <= dirty.report.row_count <= 1000
