"""The privacy gate: decides whether an uploaded CSV may be stored at all."""

from insights_api.ingest.gate import GATE_PROVENANCE, inspect_csv

__all__ = ["GATE_PROVENANCE", "inspect_csv"]
