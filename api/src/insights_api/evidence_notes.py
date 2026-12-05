"""Plain-language definitions of the value fields in each kind of evidence record.

An evidence record is a label plus named numbers. The names are short
(``challenger_precision_at_k``, ``lift``) and a reader who has only the record
cannot tell which number belongs to the model and which to the rule, or what a
lift is a ratio of. The web page solves that for people with labelled cards.
These notes solve it for a decision model that is asked whether a sentence is
supported by a record: they go with the record, so the judge checks the
sentence against what the fields mean, not against a guess.

They are fixed text about the schema. They contain no data, and they are the
same for every tenant. A test builds both demo profiles and fails if analytics
emits a field that has no note here.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from insights_api.contracts import EvidenceKind, EvidenceRecord

_MOST_VALUABLE = "Number of customers in the most valuable group."
_ALL_CUSTOMERS = "Number of customers with any purchase before the cutoff date."

FIELD_NOTES: Mapping[EvidenceKind, Mapping[str, str]] = MappingProxyType(
    {
        EvidenceKind.COHORT: {
            "top_share": (
                "Share of customers, ranked by total spend before the cutoff date, "
                "that counts as the most valuable group."
            ),
            "valuable_customers": _MOST_VALUABLE,
            "total_customers": _ALL_CUSTOMERS,
            "share_of_spend": (
                "Share of all spend before the cutoff date that came from the most valuable group."
            ),
        },
        EvidenceKind.TRAIT: {
            "share_valuable": (
                "Share of the most valuable customers who have the trait named in the label."
            ),
            "share_all": "Share of all customers who have the trait.",
            "lift": (
                "share_valuable divided by share_all: how many times as common the trait is "
                "among the most valuable customers as among all customers."
            ),
            "n_valuable": "Number of the most valuable customers who have the trait.",
            "n_all": "Number of all customers who have the trait.",
            "valuable_customers": _MOST_VALUABLE,
            "total_customers": _ALL_CUSTOMERS,
            "threshold": "The cut-off value in the trait's own definition.",
        },
        EvidenceKind.HOLDOUT: {
            "lift": (
                "outcome_rate_matched divided by outcome_rate_all: how many times the base "
                "rate the profile reached on the later period."
            ),
            "threshold": "The lift the profile must reach to pass.",
            "passed": "Whether the profile passed the test.",
            "matched_customers": (
                "Customers who fit the profile, judged only on purchases before the cutoff date."
            ),
            "evaluated_customers": "All customers the test was run on.",
            "outcome_rate_matched": (
                "Share of the customers who fit the profile who were high-value in the "
                "later period."
            ),
            "outcome_rate_all": (
                "Share of all evaluated customers who were high-value in the later period "
                "(the base rate)."
            ),
            "high_value_matched": (
                "Customers who fit the profile and were high-value in the later period."
            ),
            "traits_used": "The traits that make up the profile.",
        },
        EvidenceKind.MODEL_COMPARISON: {
            "method": (
                "Which scorer is used to rank promising recent customers: 'learned' means "
                "the fitted model, 'computed' means the simple rule."
            ),
            "k": "How many top-ranked recent customers precision is measured on.",
            "baseline_precision_at_k": "Precision at k of the simple rule (the baseline).",
            "challenger_precision_at_k": "Precision at k of the fitted model (the challenger).",
            "relative_gain": (
                "The model's precision gain over the rule, as a fraction of the rule's precision."
            ),
            "margin_required": (
                "The relative gain the model must reach to be used instead of the rule."
            ),
            "challenger_brier": (
                "Brier score of the fitted model's probabilities (lower is better)."
            ),
            "evaluated_customers": "Recent customers the two scorers were compared on.",
            "high_value_customers": "How many of those recent customers turned out high-value.",
            "trained_on_customers": "Customers in the earlier snapshot the model was fitted on.",
        },
    }
)


def notes_for(record: EvidenceRecord) -> dict[str, str]:
    """Definitions of the fields this record actually carries, in the record's own order."""
    notes = FIELD_NOTES.get(record.kind, {})
    return {key: notes[key] for key in record.values if key in notes}
