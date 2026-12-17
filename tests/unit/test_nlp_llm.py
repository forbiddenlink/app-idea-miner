"""
Unit tests for packages/core/nlp.py - extract_ideas_llm().

The Anthropic client is mocked: no network calls, no API spend.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from packages.core import nlp
from packages.core.nlp import LLMIdea, LLMIdeas, extract_ideas_llm

POST = "I really wish there was an app that tracked my houseplant watering schedule automatically."


@pytest.fixture(autouse=True)
def llm_env(monkeypatch):
    monkeypatch.setenv("USE_LLM_EXTRACTION", "true")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    nlp.reset_llm_call_count()


def _mock_client(parsed_output, stop_reason="end_turn"):
    client = MagicMock()
    client.messages.parse.return_value = SimpleNamespace(
        parsed_output=parsed_output, stop_reason=stop_reason
    )
    return client


def _ideas(*items):
    return LLMIdeas(ideas=[LLMIdea(**i) for i in items])


class TestExtractIdeasLlm:
    def test_disabled_without_env_flag(self, monkeypatch):
        monkeypatch.delenv("USE_LLM_EXTRACTION")
        assert extract_ideas_llm(POST) == []

    def test_requests_structured_output_schema(self):
        client = _mock_client(_ideas())
        with patch("anthropic.Anthropic", return_value=client):
            extract_ideas_llm(POST)
        kwargs = client.messages.parse.call_args.kwargs
        assert kwargs["output_format"] is LLMIdeas
        assert kwargs["model"] == "claude-haiku-4-5"
        client.messages.create.assert_not_called()

    def test_maps_parsed_ideas_and_filters_low_confidence(self):
        parsed = _ideas(
            {
                "problem_statement": "Track plant watering",
                "target_user": "plant owners",
                "urgency": "high",
                "confidence": 0.9,
                "evidence_quote": "tracked my houseplant watering schedule",
            },
            {
                "problem_statement": "Vague gripe",
                "target_user": "anyone",
                "urgency": "low",
                "confidence": 0.3,
                "evidence_quote": "I really wish",
            },
        )
        with patch("anthropic.Anthropic", return_value=_mock_client(parsed)):
            result = extract_ideas_llm(POST)
        assert result == [
            {
                "problem_statement": "Track plant watering",
                "target_user": "plant owners",
                "urgency": "high",
                "confidence": 0.9,
                "evidence_quote": "tracked my houseplant watering schedule",
                "source": "llm",
            }
        ]

    def test_drops_ideas_whose_quote_is_not_in_the_post(self, caplog):
        parsed = _ideas(
            {
                "problem_statement": "Track plant watering",
                "target_user": "plant owners",
                "urgency": "high",
                "confidence": 0.9,
                "evidence_quote": "I  really WISH there was an app",
            },
            {
                "problem_statement": "Invented budgeting app",
                "target_user": "students",
                "urgency": "medium",
                "confidence": 0.8,
                "evidence_quote": "I need a budgeting app for college",
            },
            {
                "problem_statement": "Empty quote",
                "target_user": "anyone",
                "urgency": "low",
                "confidence": 0.9,
                "evidence_quote": "   ",
            },
        )
        with (
            caplog.at_level("INFO"),
            patch("anthropic.Anthropic", return_value=_mock_client(parsed)),
        ):
            result = extract_ideas_llm(POST)
        assert [i["problem_statement"] for i in result] == ["Track plant watering"]
        assert "LLM quote check dropped 2 of 3 ideas" in caplog.text

    def test_refusal_returns_empty(self):
        client = _mock_client(None, stop_reason="refusal")
        with patch("anthropic.Anthropic", return_value=client):
            assert extract_ideas_llm(POST) == []

    def test_api_error_returns_empty(self):
        client = MagicMock()
        client.messages.parse.side_effect = RuntimeError("boom")
        with patch("anthropic.Anthropic", return_value=client):
            assert extract_ideas_llm(POST) == []

    def test_counts_calls_against_quota(self):
        with patch("anthropic.Anthropic", return_value=_mock_client(_ideas())):
            extract_ideas_llm(POST)
        assert nlp._llm_call_count == 1


def test_quote_match_ignores_trailing_punctuation_and_curly_apostrophes():
    from packages.core.nlp import _quote_in_text

    post = "I can't find an app that tracks watering, so plants keep dying"
    assert _quote_in_text("I can’t find an app that tracks watering.", post)
    assert _quote_in_text("so plants keep dying!", post)
    assert not _quote_in_text("I can't find a budgeting app.", post)
    assert not _quote_in_text(" ... ", post)
