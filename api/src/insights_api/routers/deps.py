"""Shared router dependencies."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from insights_api.state import AppState, get_app_state

State = Annotated[AppState, Depends(get_app_state)]
