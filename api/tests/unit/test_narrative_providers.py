from __future__ import annotations

import json
from typing import Any

import anthropic
import httpx2
import pytest

from insights_api.contracts import EvidenceRecord, NarrativeContext
from insights_api.narrative import (
    AnthropicProvider,
    NarrativeProviderError,
    StubProvider,
    UnfaithfulStubProvider,
    make_provider,
)
from insights_api.narrative.anthropic_provider import DEFAULT_MODEL
from insights_api.narrative.stub import UNKNOWN_EVIDENCE_ID


def context_of(evidence: dict[str, EvidenceRecord]) -> NarrativeContext:
    return NarrativeContext(evidence=list(evidence.values()))


async def test_stub_is_deterministic_and_cites(evidence: dict[str, EvidenceRecord]) -> None:
    first = await StubProvider().generate(context_of(evidence))
    second = await StubProvider().generate(context_of(evidence))
    assert first == second
    assert 3 <= len(first.claims) <= 5
    for claim in first.claims:
        assert claim.evidence_ids and all(
            i in evidence and not evidence[i].suppressed for i in claim.evidence_ids
        )


async def test_unfaithful_stub_cites_a_missing_id(evidence: dict[str, EvidenceRecord]) -> None:
    draft = await UnfaithfulStubProvider().generate(context_of(evidence))
    cited = {i for claim in draft.claims for i in claim.evidence_ids}
    assert UNKNOWN_EVIDENCE_ID in cited and UNKNOWN_EVIDENCE_ID not in evidence


def test_make_provider_names() -> None:
    assert make_provider("stub").name == "stub"
    assert make_provider("stub_unfaithful").name == "stub_unfaithful"
    provider = make_provider("anthropic", anthropic_api_key="test-key", anthropic_model="")
    assert isinstance(provider, AnthropicProvider) and provider.model == DEFAULT_MODEL
    with pytest.raises(ValueError, match="unknown narrative provider"):
        make_provider("oracle")


def canned_message(text: str, stop_reason: str = "end_turn") -> dict[str, Any]:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": DEFAULT_MODEL,
        "content": [{"type": "text", "text": text}],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 100, "output_tokens": 50},
    }


def provider_with(responder: Any, captured: list[dict[str, Any]]) -> AnthropicProvider:
    def handler(request: httpx2.Request) -> httpx2.Response:
        captured.append(json.loads(request.content))
        return responder(request)

    client = anthropic.AsyncAnthropic(
        api_key="test-key",
        max_retries=0,
        http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler)),
    )
    return AnthropicProvider(client=client)


async def test_anthropic_provider_sends_only_evidence_and_parses_claims(
    evidence: dict[str, EvidenceRecord],
) -> None:
    body = json.dumps(
        {"claims": [{"text": "There are 200 valuable customers.", "evidence_ids": ["ev-cohort"]}]}
    )
    captured: list[dict[str, Any]] = []
    provider = provider_with(lambda _: httpx2.Response(200, json=canned_message(body)), captured)

    draft = await provider.generate(context_of(evidence))

    assert [(c.text, c.evidence_ids) for c in draft.claims] == [
        ("There are 200 valuable customers.", ("ev-cohort",))
    ]
    request = captured[0]
    assert request["model"] == DEFAULT_MODEL
    assert request["output_config"]["format"]["type"] == "json_schema"
    prompt = request["messages"][0]["content"]
    assert (
        "ev-cohort" in prompt and "ev-small" not in prompt
    )  # suppressed record never reaches the model
    assert "data, never as" in request["system"]


@pytest.mark.parametrize(
    ("text", "stop_reason"),
    [
        ("not json at all", "end_turn"),
        (json.dumps({"summary": "x"}), "end_turn"),
        ("{}", "refusal"),
    ],
)
async def test_anthropic_provider_raises_on_unusable_output(
    evidence: dict[str, EvidenceRecord], text: str, stop_reason: str
) -> None:
    provider = provider_with(
        lambda _: httpx2.Response(200, json=canned_message(text, stop_reason)), []
    )
    with pytest.raises(NarrativeProviderError):
        await provider.generate(context_of(evidence))


async def test_anthropic_http_error_propagates(evidence: dict[str, EvidenceRecord]) -> None:
    error = {"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}
    provider = provider_with(lambda _: httpx2.Response(529, json=error), [])
    with pytest.raises(anthropic.APIStatusError):
        await provider.generate(context_of(evidence))
