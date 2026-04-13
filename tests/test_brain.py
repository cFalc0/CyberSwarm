"""
tests/test_brain.py — Unit tests for brain/client.py and brain/parser.py.

Tests run without a live Ollama instance by mocking the HTTP layer.
"""

from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from brain.parser import parse_llm_response, _extract_json, _validate
from strategy.tree import Decision


# ---------------------------------------------------------------------------
# parser tests
# ---------------------------------------------------------------------------

class TestExtractJson:
    def test_clean_json(self):
        raw = '{"decision": "drone", "priority": 3, "reason": "need workers"}'
        result = _extract_json(raw)
        assert result == {"decision": "drone", "priority": 3, "reason": "need workers"}

    def test_json_wrapped_in_prose(self):
        raw = 'Sure! Here is my answer: {"decision": "expand", "priority": 2, "reason": "saturated"}'
        result = _extract_json(raw)
        assert result is not None
        assert result["decision"] == "expand"

    def test_garbage_returns_none(self):
        assert _extract_json("no json here at all") is None

    def test_malformed_json_returns_none(self):
        assert _extract_json('{"decision": }') is None


class TestValidate:
    def test_valid_decision(self):
        data = {"decision": "rush", "priority": 4, "reason": "timing attack"}
        d = _validate(data)
        assert d is not None
        assert d.decision == "rush"
        assert d.priority == 4

    def test_priority_clamped_high(self):
        data = {"decision": "defend", "priority": 99, "reason": "test"}
        d = _validate(data)
        assert d.priority == 5

    def test_priority_clamped_low(self):
        data = {"decision": "drone", "priority": -3, "reason": "test"}
        d = _validate(data)
        assert d.priority == 1

    def test_invalid_decision_defaults_to_drone(self):
        data = {"decision": "cheese", "priority": 2, "reason": "unknown"}
        d = _validate(data)
        assert d.decision == "drone"

    def test_reason_truncated(self):
        data = {"decision": "tech", "priority": 1, "reason": "x" * 200}
        d = _validate(data)
        assert len(d.reason) <= 80


class TestParseLlmResponse:
    def test_full_valid_response(self):
        raw = '{"decision": "expand", "priority": 3, "reason": "bases saturated"}'
        d = parse_llm_response(raw)
        assert d is not None
        assert d.decision == "expand"
        assert d.source == "llm"

    def test_empty_string_returns_none(self):
        assert parse_llm_response("") is None

    def test_non_json_returns_none(self):
        assert parse_llm_response("I think you should expand your base.") is None


# ---------------------------------------------------------------------------
# OllamaClient tests (mocked HTTP)
# ---------------------------------------------------------------------------

class TestOllamaClient:
    @pytest.mark.asyncio
    async def test_query_returns_content(self):
        """query() should return the model's message content string."""
        from brain.client import OllamaClient

        mock_response_data = {
            "message": {"content": '{"decision": "drone", "priority": 2, "reason": "eco"}'}
        }

        client = OllamaClient()
        mock_resp = AsyncMock()
        mock_resp.json = AsyncMock(return_value=mock_response_data)
        mock_resp.raise_for_status = MagicMock()
        mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_resp.__aexit__ = AsyncMock(return_value=False)

        mock_session = MagicMock()
        mock_session.post = MagicMock(return_value=mock_resp)
        mock_session.closed = False

        client._session = mock_session

        dummy_state = {
            "minerals": 300, "vespene": 0, "supply_used": 20, "supply_cap": 22,
            "drones": 14, "zerglings": 4, "queens": 2, "base_count": 2,
            "hatchery_locations": [], "enemy_race": "Terran",
            "scouted_units": [], "enemy_base_location": None,
            "game_time": "02:30", "phase": "early",
        }

        result = await client.query(dummy_state)
        assert "drone" in result

    @pytest.mark.asyncio
    async def test_malformed_response_raises(self):
        """_extract_content should raise ValueError on unexpected shape."""
        from brain.client import OllamaClient
        with pytest.raises(ValueError):
            OllamaClient._extract_content({"unexpected": "shape"})
