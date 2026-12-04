"""The written summary and the checks it must pass before anyone sees it."""

import httpx

from insights_api.contracts import NarrativeProvider
from insights_api.narrative.anthropic_provider import AnthropicProvider, NarrativeProviderError
from insights_api.narrative.stub import StubProvider, UnfaithfulStubProvider
from insights_api.narrative.template import template_narrative
from insights_api.narrative.validator import write_validated_narrative

PROVIDER_NAMES = ("stub", "anthropic", "stub_unfaithful")


def make_provider(
    name: str,
    *,
    anthropic_api_key: str | None = None,
    anthropic_model: str | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> NarrativeProvider:
    """Build a provider by its configured name.

    ``http_client`` is accepted for symmetry with ``make_decision_model`` but is
    not forwarded: the Anthropic SDK (2.x) runs on its own ``httpx2`` transport
    and rejects clients from the ``httpx`` package.
    """
    del http_client
    if name == "stub":
        return StubProvider()
    if name == "stub_unfaithful":
        return UnfaithfulStubProvider()
    if name == "anthropic":
        return AnthropicProvider(api_key=anthropic_api_key or None, model=anthropic_model or None)
    raise ValueError(f"unknown narrative provider {name!r}; expected one of {PROVIDER_NAMES}")


__all__ = [
    "PROVIDER_NAMES",
    "AnthropicProvider",
    "NarrativeProviderError",
    "StubProvider",
    "UnfaithfulStubProvider",
    "make_provider",
    "template_narrative",
    "write_validated_narrative",
]
