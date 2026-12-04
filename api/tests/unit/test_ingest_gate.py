from __future__ import annotations

from datetime import UTC, datetime

import pytest

from insights_api.contracts import GateReport, GateSeverity
from insights_api.ingest import inspect_csv

HEADER = "customer_ref,occurred_at,amount,category,channel\n"


def csv(*lines: str, header: str = HEADER) -> bytes:
    return (header + "".join(line + "\n" for line in lines)).encode()


def codes(report: GateReport) -> set[str]:
    return {check.code for check in report.checks}


CLEAN = csv(
    "c_0a1b2c3d4e,2026-03-01T14:30:00Z,12.50,kitchen,online",
    "c_0a1b2c3d4e,2026-03-02T09:00:00+02:00,7,books,store",
    "c_9f8e7d6c5b,2026-03-03,100.05,garden,app",
)


def test_clean_file_is_accepted_and_parsed() -> None:
    result = inspect_csv(CLEAN)
    assert result.report.accepted
    assert result.report.checks == ()
    assert result.report.row_count == 3
    assert result.report.columns == ("customer_ref", "occurred_at", "amount", "category", "channel")
    first, second, third = result.rows
    assert first.amount_cents == 1250 and first.occurred_at == datetime(
        2026, 3, 1, 14, 30, tzinfo=UTC
    )
    assert second.amount_cents == 700 and second.occurred_at == datetime(
        2026, 3, 2, 7, 0, tzinfo=UTC
    )
    assert third.amount_cents == 10005 and third.occurred_at == datetime(2026, 3, 3, tzinfo=UTC)


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (b"", "empty_file"),
        (HEADER.encode(), "no_rows"),
        ("\udcff".encode("utf-8", "surrogateescape") + HEADER.encode(), "encoding"),
        (
            csv("c_1,2026-03-01,1,a,b,extra", header=HEADER.strip() + ",notes\n"),
            "unexpected_column",
        ),
        (
            csv("c_1,2026-03-01,1,a", header="customer_ref,occurred_at,amount,category\n"),
            "missing_column",
        ),
        (csv("c_1,2026-03-01,1,a,b,c", header=HEADER.strip() + ",channel\n"), "duplicate_column"),
        (
            csv("c_1,2026-03-01,1,a,b,x", header=HEADER.strip() + ",phone_number\n"),
            "identifier_column",
        ),
        (csv("c_1,2026-03-01,1,someone@example.org,b"), "email_values"),
        (csv("c_1,2026-03-01,1,a,+44 20 7946 0000"), "phone_values"),
        (csv("c_1,2026-03-01,1,4111 1111 1111 1111,b"), "card_number_values"),
        (csv("Jane Smith,2026-03-01,1,a,b"), "name_like_ref"),
        (csv("c_1,05/03/2026,1,a,b"), "invalid_date"),
        (csv("c_1,2026-02-30,1,a,b"), "invalid_date"),
        (csv("c_1,2026-03-01,12;50,a,b"), "invalid_amount"),
        (csv("c_1,2026-03-01,$12,a,b"), "invalid_amount"),
        (csv("c_1,2026-03-01,1,,b"), "empty_value"),
        (csv("c_1,2026-03-01,1," + "x" * 65 + ",b"), "long_value"),
        (csv("c_1,2026-03-01,1,a"), "malformed_row"),
    ],
)
def test_each_rejection_reason(data: bytes, expected: str) -> None:
    result = inspect_csv(data)
    assert not result.report.accepted
    assert result.rows == ()
    matching = [check for check in result.report.checks if check.code == expected]
    assert matching and all(check.severity is GateSeverity.ERROR for check in matching)


def test_too_many_rows() -> None:
    data = csv(*(f"c_{i:04d}x,2026-03-01,1,a,b" for i in range(5)))
    result = inspect_csv(data, max_rows=3)
    assert not result.report.accepted
    assert "too_many_rows" in codes(result.report)
    assert result.report.row_count == 3


def test_identifier_file_reports_counts_never_values() -> None:
    data = csv(
        "c_1a,2026-03-01,1,a,b,jo@demo.example",
        "c_2b,2026-03-01,1,a,b,sam@demo.example",
        header=HEADER.strip() + ",email\n",
    )
    result = inspect_csv(data)
    assert not result.report.accepted
    email = next(check for check in result.report.checks if check.code == "email_values")
    assert email.sample_count == 2 and email.column == "email"
    assert "identifier_column" in codes(result.report)
    rendered = repr(result.report)
    assert "jo@demo.example" not in rendered and "sam@demo.example" not in rendered


def test_card_check_requires_luhn() -> None:
    result = inspect_csv(csv("c_1,2026-03-01,1,4111 1111 1111 1112,b"))
    assert "card_number_values" not in codes(result.report)


def test_plain_amounts_and_dates_are_not_mistaken_for_phones() -> None:
    result = inspect_csv(csv("c_1,2026-03-01T10:00:00Z,1234567.89,a,b"))
    assert result.report.accepted


@pytest.mark.parametrize(
    ("line", "warning"),
    [
        ("c_1,2026-03-01T10:00:00,1,a,b", "naive_timestamp"),
        ("c_1,2026-03-01,-4.99,a,b", "negative_amount"),
    ],
)
def test_warnings_are_accepted(line: str, warning: str) -> None:
    result = inspect_csv(csv(line))
    assert result.report.accepted
    check = next(c for c in result.report.checks if c.code == warning)
    assert check.severity is GateSeverity.WARNING and check.sample_count == 1
    assert len(result.rows) == 1


def test_sequential_integer_refs_warn() -> None:
    result = inspect_csv(csv("1,2026-03-01,1,a,b", "2,2026-03-01,1,a,b", "3,2026-03-02,1,a,b"))
    assert result.report.accepted
    assert "sequential_refs" in codes(result.report)
