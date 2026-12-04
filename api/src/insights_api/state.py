"""Objects created once per application and shared by every request."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

from insights_api.auth.tokens import TokenValidator
from insights_api.config import Settings
from insights_api.contracts import DecisionModel, NarrativeProvider
from insights_api.db import Database


@dataclass(frozen=True, slots=True)
class AppState:
    settings: Settings
    database: Database
    token_validator: TokenValidator
    narrative_provider: NarrativeProvider
    decision_model: DecisionModel


def get_app_state(request: Request) -> AppState:
    state = request.app.state.insights
    assert isinstance(state, AppState)
    return state
