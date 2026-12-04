"""The privacy gate: decide whether an uploaded CSV may be stored at all.

The gate is pure arithmetic and pattern matching (``Tier.COMPUTED``). It
reports *how many* rows tripped each check and never echoes a value back,
because the report itself is stored and shown in the UI: repeating an e-mail
address in the rejection message would defeat the point of rejecting it.
"""

from __future__ import annotations

import csv
import io
from collections import Counter
from collections.abc import Iterator

from insights_api.contracts import (
    REQUIRED_COLUMNS,
    GateCheck,
    GateReport,
    GateSeverity,
    IngestResult,
    Provenance,
    Tier,
    TransactionRow,
)
from insights_api.ingest.detectors import (
    contains_email,
    is_identifier_column,
    looks_like_card_number,
    looks_like_person_name,
    looks_like_phone,
    normalise_column,
)
from insights_api.ingest.parsing import parse_amount_cents, parse_timestamp

GATE_PROVENANCE = Provenance(
    tier=Tier.COMPUTED,
    method="privacy_gate",
    detail="Column allow-list and pattern checks; no model is involved.",
)

MAX_TEXT_LENGTH = 64  # category and channel are short codes, not free text

_ERROR = GateSeverity.ERROR
_WARNING = GateSeverity.WARNING

# code -> (severity, message). Messages describe the problem, never the data.
_VALUE_CHECKS: dict[str, tuple[GateSeverity, str]] = {
    "email_values": (_ERROR, "Values shaped like e-mail addresses were found."),
    "phone_values": (_ERROR, "Values shaped like phone numbers were found."),
    "card_number_values": (_ERROR, "Values shaped like payment card numbers were found."),
    "name_like_ref": (_ERROR, "Customer references look like personal names."),
    "invalid_date": (_ERROR, "Dates must be ISO 8601, for example 2026-03-01T14:30:00Z."),
    "invalid_amount": (_ERROR, "Amounts must be plain decimals such as 12.50."),
    "empty_value": (_ERROR, "Required values are empty."),
    "long_value": (_ERROR, f"Values longer than {MAX_TEXT_LENGTH} characters look like free text."),
    "malformed_row": (_ERROR, "Rows have a different number of fields from the header."),
    "naive_timestamp": (_WARNING, "Timestamps without a time zone were read as UTC."),
    "negative_amount": (_WARNING, "Negative amounts (refunds) were kept as they are."),
}


class _Tally:
    """Counts rows per (check, column); the only thing the report ever exposes."""

    def __init__(self) -> None:
        self.counts: Counter[tuple[str, str | None]] = Counter()

    def hit(self, code: str, column: str | None) -> None:
        self.counts[(code, column)] += 1

    def checks(self) -> list[GateCheck]:
        result = []
        for (code, column), count in sorted(
            self.counts.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")
        ):
            severity, message = _VALUE_CHECKS[code]
            result.append(GateCheck(code, severity, column, message, sample_count=count))
        return result


def inspect_csv(data: bytes, *, max_rows: int = 500_000) -> IngestResult:
    """Run every check and return the report plus parsed rows (empty when rejected)."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return _reject(
            (), 0, GateCheck("encoding", _ERROR, None, "The file must be UTF-8 encoded.")
        )
    reader = csv.reader(io.StringIO(text, newline=""))
    header = next(reader, None)
    if header is None or not any(cell.strip() for cell in header):
        return _reject((), 0, GateCheck("empty_file", _ERROR, None, "The file is empty."))

    columns = tuple(cell.strip() for cell in header)
    header_checks = _check_header(columns)
    tally = _Tally()
    rows: list[TransactionRow] = []
    row_count = 0
    refs: set[str] = set()
    index = {normalise_column(name): i for i, name in enumerate(columns)}
    usable = not any(check.severity is _ERROR for check in header_checks)

    for record in _data_records(reader):
        row_count += 1
        if row_count > max_rows:
            break
        _scan_values(record, columns, tally)
        if len(record) != len(columns):
            tally.hit("malformed_row", None)
            continue
        if usable:
            parsed = _parse_row(record, index, tally)
            if parsed is not None:
                rows.append(parsed)
                refs.add(parsed.customer_ref)

    checks = header_checks + tally.checks()
    if row_count > max_rows:
        checks.append(
            GateCheck(
                "too_many_rows",
                _ERROR,
                None,
                f"The file has more than {max_rows} rows.",
                sample_count=row_count - max_rows,
            )
        )
        row_count = max_rows
    if row_count == 0:
        checks.append(GateCheck("no_rows", _ERROR, None, "The file has a header but no data rows."))
    if _sequential_integers(refs):
        checks.append(
            GateCheck(
                "sequential_refs",
                _WARNING,
                "customer_ref",
                "Customer references are sequential integers; they may be internal "
                "database ids rather than pseudonyms.",
                sample_count=len(refs),
            )
        )

    if any(check.severity is _ERROR for check in checks):
        return _reject(columns, row_count, *checks)
    report = GateReport(accepted=True, checks=tuple(checks), columns=columns, row_count=row_count)
    return IngestResult(report=report, rows=tuple(rows))


def _reject(columns: tuple[str, ...], row_count: int, *checks: GateCheck) -> IngestResult:
    report = GateReport(accepted=False, checks=tuple(checks), columns=columns, row_count=row_count)
    return IngestResult(report=report, rows=())


def _data_records(reader: Iterator[list[str]]) -> Iterator[list[str]]:
    """Skip fully blank lines, which spreadsheet exports often leave at the end."""
    for record in reader:
        if any(cell.strip() for cell in record):
            yield record


def _check_header(columns: tuple[str, ...]) -> list[GateCheck]:
    checks: list[GateCheck] = []
    normalised = [normalise_column(name) for name in columns]
    for name, norm in zip(columns, normalised, strict=True):
        if norm in REQUIRED_COLUMNS:
            continue
        if is_identifier_column(name):
            checks.append(
                GateCheck(
                    "identifier_column", _ERROR, name, "This column name suggests personal data."
                )
            )
        else:
            checks.append(
                GateCheck(
                    "unexpected_column", _ERROR, name, "Only the documented columns are allowed."
                )
            )
    for norm, count in Counter(normalised).items():
        if count > 1:
            checks.append(
                GateCheck("duplicate_column", _ERROR, norm, "This column appears more than once.")
            )
    for required in REQUIRED_COLUMNS:
        if required not in normalised:
            checks.append(
                GateCheck("missing_column", _ERROR, required, "A required column is missing.")
            )
    return checks


def _scan_values(record: list[str], columns: tuple[str, ...], tally: _Tally) -> None:
    """Look for personal data in every cell, including columns that will be rejected anyway."""
    for position, cell in enumerate(record):
        if not cell:
            continue
        column = columns[position] if position < len(columns) else None
        if contains_email(cell):
            tally.hit("email_values", column)
        elif looks_like_card_number(cell):
            tally.hit("card_number_values", column)
        elif looks_like_phone(cell):
            tally.hit("phone_values", column)


def _parse_row(record: list[str], index: dict[str, int], tally: _Tally) -> TransactionRow | None:
    values = {name: record[index[name]].strip() for name in REQUIRED_COLUMNS}
    ok = True
    for name, value in values.items():
        if not value:
            tally.hit("empty_value", name)
            ok = False
        elif name in ("customer_ref", "category", "channel") and len(value) > MAX_TEXT_LENGTH:
            tally.hit("long_value", name)
            ok = False
    if values["customer_ref"] and looks_like_person_name(values["customer_ref"]):
        tally.hit("name_like_ref", "customer_ref")
        ok = False
    stamp = parse_timestamp(values["occurred_at"]) if values["occurred_at"] else None
    if values["occurred_at"] and stamp is None:
        tally.hit("invalid_date", "occurred_at")
        ok = False
    elif stamp is not None and not stamp.had_offset:
        tally.hit("naive_timestamp", "occurred_at")
    cents = parse_amount_cents(values["amount"]) if values["amount"] else None
    if values["amount"] and cents is None:
        tally.hit("invalid_amount", "amount")
        ok = False
    elif cents is not None and cents < 0:
        tally.hit("negative_amount", "amount")
    if not ok or stamp is None or cents is None:
        return None
    return TransactionRow(
        customer_ref=values["customer_ref"],
        occurred_at=stamp.value,
        amount_cents=cents,
        category=values["category"],
        channel=values["channel"],
    )


def _sequential_integers(refs: set[str]) -> bool:
    """True when every reference is an integer and together they form 1..n (or similar)."""
    if len(refs) < 2 or not all(ref.isdigit() for ref in refs):
        return False
    numbers = sorted(int(ref) for ref in refs)
    return numbers[-1] - numbers[0] == len(numbers) - 1
