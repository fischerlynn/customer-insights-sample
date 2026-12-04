"""Decision models: answer whether a sentence is supported by its cited evidence."""

import httpx

from insights_api.contracts import DecisionModel
from insights_api.decisions.deterministic import DeterministicDecisionModel
from insights_api.decisions.jev import JevDecisionModel, JevError

DECISION_MODEL_NAMES = ("deterministic", "jev")


def make_decision_model(
    name: str,
    *,
    jev_api_key: str | None = None,
    jev_base_url: str = "https://api.typesafe.ai",
    jev_model: str = "jev-latest",
    http_client: httpx.AsyncClient | None = None,
) -> DecisionModel:
    if name == "deterministic":
        return DeterministicDecisionModel()
    if name == "jev":
        return JevDecisionModel(
            api_key=jev_api_key or "",
            base_url=jev_base_url or "https://api.typesafe.ai",
            model=jev_model or "jev-latest",
            http_client=http_client,
        )
    raise ValueError(f"unknown decision model {name!r}; expected one of {DECISION_MODEL_NAMES}")


__all__ = [
    "DECISION_MODEL_NAMES",
    "DeterministicDecisionModel",
    "JevDecisionModel",
    "JevError",
    "make_decision_model",
]
