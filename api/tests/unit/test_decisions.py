from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from insights_api.contracts import EvidenceRecord, Tier
from insights_api.decisions import (
    DeterministicDecisionModel,
    JevDecisionModel,
    JevError,
    make_decision_model,
)

Handler = Callable[[httpx.Request], httpx.Response]


async def test_deterministic_supported_and_not(evidence: dict[str, EvidenceRecord]) -> None:
    model = DeterministicDecisionModel()
    assert model.tier is Tier.COMPUTED
    yes = await model.is_supported("200 customers.", [evidence["ev-cohort"]])
    assert yes.supported and "No model consulted" in (yes.detail or "")
    wrong = await model.is_supported("300 customers.", [evidence["ev-cohort"]])
    assert not wrong.supported
    uncited = await model.is_supported("200 customers.", [])
    assert not uncited.supported


def test_factory() -> None:
    assert make_decision_model("deterministic").name == "deterministic"
    jev = make_decision_model("jev", jev_api_key="test-key")
    assert jev.name == "jev" and jev.tier is Tier.DECISION
    with pytest.raises(ValueError, match="JEV_API_KEY"):
        make_decision_model("jev", jev_api_key="")
    with pytest.raises(ValueError, match="unknown decision model"):
        make_decision_model("oracle")


def jev_with(handler: Handler) -> JevDecisionModel:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return JevDecisionModel(api_key="test-key", base_url="https://jev.test", http_client=client)


def answer(noul: Any) -> dict[str, Any]:
    return {
        "model": "jev-1.14.0",
        "answers": {"supported": {"type": "noul", "noul": noul}},
        "usage": {"input_tokens": 300, "output_tokens": 1},
    }


async def test_jev_supported_sends_only_sentence_and_cited_records(
    evidence: dict[str, EvidenceRecord],
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=answer(0.93))

    judgement = await jev_with(handler).is_supported(
        "There are 200 valuable customers.", [evidence["ev-cohort"]]
    )

    assert (
        judgement.supported
        and judgement.score == pytest.approx(0.93)
        and judgement.model == "jev-1.14.0"
    )
    request = seen[0]
    assert request.url == "https://jev.test/v1/systemone"
    assert request.headers["authorization"] == "Bearer test-key"
    body = json.loads(request.content)
    assert body["model"] == "jev-latest"
    assert body["questions"]["supported"]["type"] == "noul"
    assert body["state"]["sentence"] == "There are 200 valuable customers."
    assert [r["label"] for r in body["state"]["evidence"]] == ["Most valuable customers"]


def test_jev_sends_a_definition_for_each_field_the_record_carries(
    evidence: dict[str, EvidenceRecord],
) -> None:
    model = JevDecisionModel(api_key="test-key")
    trait, small = evidence["ev-trait"], evidence["ev-small"]
    body = model.request_body("x", [trait, small])

    # The suppressed record is not sent at all.
    (sent,) = body["state"]["evidence"]
    assert sent["values"] == dict(trait.values)
    # One definition per field present, no definitions for fields the record lacks.
    assert list(sent["meaning"]) == list(trait.values)
    assert "threshold" not in sent["meaning"]
    assert sent["meaning"]["lift"].startswith("share_valuable divided by share_all")
    # Definitions are fixed text about the schema: none of the record's numbers appear.
    text = " ".join(sent["meaning"].values())
    assert not any(str(value) in text for value in trait.values.values())


async def test_jev_unsupported_below_threshold(evidence: dict[str, EvidenceRecord]) -> None:
    judgement = await jev_with(lambda _: httpx.Response(200, json=answer(0.4))).is_supported(
        "There are 900 valuable customers.", [evidence["ev-cohort"]]
    )
    assert not judgement.supported and judgement.score == pytest.approx(0.4)


async def test_jev_http_error_raises(evidence: dict[str, EvidenceRecord]) -> None:
    model = jev_with(lambda _: httpx.Response(400, json={"detail": "bad question"}))
    with pytest.raises(JevError, match="HTTP 400: bad question"):
        await model.is_supported("x", [evidence["ev-cohort"]])


@pytest.mark.parametrize(
    "body",
    [
        b"<html>oops</html>",
        json.dumps({"answers": {}}).encode(),
        json.dumps(answer("high")).encode(),
        json.dumps(answer(1.7)).encode(),
        b"[]",
    ],
)
async def test_jev_malformed_body_raises(evidence: dict[str, EvidenceRecord], body: bytes) -> None:
    model = jev_with(lambda _: httpx.Response(200, content=body))
    with pytest.raises(JevError):
        await model.is_supported("x", [evidence["ev-cohort"]])


async def test_jev_retries_once_on_transient_errors(evidence: dict[str, EvidenceRecord]) -> None:
    replies = iter([httpx.Response(503), httpx.Response(200, json=answer(0.8))])
    judgement = await jev_with(lambda _: next(replies)).is_supported("x", [evidence["ev-cohort"]])
    assert judgement.supported


async def test_jev_gives_up_after_the_retry(evidence: dict[str, EvidenceRecord]) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ConnectError("unreachable", request=request)

    with pytest.raises(JevError, match="failed twice"):
        await jev_with(handler).is_supported("x", [evidence["ev-cohort"]])
    assert calls == 2


def test_jev_repr_hides_the_key() -> None:
    assert "test-key" not in repr(JevDecisionModel(api_key="test-key"))
