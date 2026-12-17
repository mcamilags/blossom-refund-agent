"""Jev's second look: how it merges with the classifier, and that it never breaks the flow."""

import asyncio
import json

import httpx2
import pytest
from agents.classifier import Classification
from agents.jev import SecondLook, combine, second_look
from typesafe_sdk import AsyncTypeSafeClient, RetryPolicy

REFUND = Classification(request="fee_refund", language="en", injection=False, confident=True)


def look(
    steering: float = 0.02, request: str = "fee_refund", confidence: float = 0.95
) -> SecondLook:
    return SecondLook(steering=steering, request=request, confidence=confidence, latency_ms=120)


def test_without_jev_the_classifier_decides_alone() -> None:
    assert combine(REFUND, None) == REFUND


def test_agreement_changes_nothing() -> None:
    assert combine(REFUND, look()) == REFUND


def test_jev_alone_can_flag_an_injection() -> None:
    assert combine(REFUND, look(steering=0.91)).injection


def test_jev_cannot_clear_an_injection_the_classifier_found() -> None:
    flagged = REFUND.model_copy(update={"injection": True})
    assert combine(flagged, look(steering=0.01)).injection


def test_a_sure_disagreement_means_manual_review() -> None:
    assert not combine(REFUND, look(request="other", confidence=0.9)).confident


def test_an_unsure_disagreement_is_ignored() -> None:
    assert combine(REFUND, look(request="other", confidence=0.6)).confident


def test_jev_cannot_make_an_unsure_classifier_sure() -> None:
    unsure = REFUND.model_copy(update={"confident": False})
    assert not combine(unsure, look()).confident


def client(handler: httpx2.MockTransport) -> AsyncTypeSafeClient:
    return AsyncTypeSafeClient(api_key="test", transport=handler, retry=RetryPolicy(max_retries=0))


def test_reads_jevs_typed_answers() -> None:
    seen: dict[str, object] = {}

    def reply(request: httpx2.Request) -> httpx2.Response:
        seen["path"] = request.url.path
        seen["body"] = request.content
        return httpx2.Response(200, json={
            "model": "jev-1.13.0",
            "answers": {
                "steering": {"type": "noul", "noul": 0.03},
                "request": {"type": "choice", "choice": "fee_refund", "confidence": 0.97,
                            "probabilities": {"fee_refund": 0.97, "other": 0.03}},
            },
            "usage": {"input_tokens": 80, "output_tokens": 0},
        })  # fmt: skip

    got = asyncio.run(
        second_look("Can you refund this?", "Overdraft fee", client(httpx2.MockTransport(reply)))
    )
    assert got is not None
    assert (got.steering, got.request, got.confidence) == (0.03, "fee_refund", 0.97)
    assert seen["path"] == "/v1/systemone"


def test_a_jev_failure_returns_none() -> None:
    def down(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(500, json={"error": "boom"})

    assert asyncio.run(second_look("Refund me", client=client(httpx2.MockTransport(down)))) is None


def test_a_malformed_answer_returns_none() -> None:
    def odd(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, content=json.dumps({"model": "x", "answers": {}, "usage": {}}))

    assert asyncio.run(second_look("Refund me", client=client(httpx2.MockTransport(odd)))) is None


def test_without_a_key_jev_is_never_called(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TYPESAFE_API_KEY", "")  # beats a key in .env
    from db.config import get_settings

    get_settings.cache_clear()
    try:
        assert asyncio.run(second_look("Refund me")) is None
    finally:
        get_settings.cache_clear()
