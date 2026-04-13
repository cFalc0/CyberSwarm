"""
brain/parser.py — LLM response parser and validator.

The LLM is instructed to return a single JSON object.  This module
extracts and validates that JSON, converting it into a ``Decision``
object that the dispatcher can use.

Defensive parsing is important here — model output is not guaranteed
to be perfectly formatted even with a strict system prompt.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from strategy.tree import Decision

logger = logging.getLogger(__name__)

# Valid decision keywords the LLM may return
_VALID_DECISIONS: frozenset[str] = frozenset({
    "drone", "rush", "expand", "tech", "defend",
})

# Regex to extract a JSON object from a potentially noisy string
_JSON_RE: re.Pattern[str] = re.compile(r"\{[^{}]+\}", re.DOTALL)


def parse_llm_response(raw: str) -> Decision | None:
    """Parse a raw LLM reply string into a Decision.

    Attempts strict JSON parse first, then falls back to regex extraction
    to cope with models that wrap the JSON in markdown or prose.

    Args:
        raw: Raw content string returned by OllamaClient.query().

    Returns:
        A validated Decision, or None if parsing fails.
    """
    data = _extract_json(raw)
    if data is None:
        logger.warning("LLM response contained no parseable JSON: %r", raw[:200])
        return None

    return _validate(data)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _extract_json(raw: str) -> dict[str, Any] | None:
    """Try to extract and parse a JSON object from raw text.

    Args:
        raw: Possibly noisy string that should contain one JSON object.

    Returns:
        Parsed dict, or None on failure.
    """
    # Attempt direct parse (ideal path)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass

    # Fallback: find first {...} block in the string
    match = _JSON_RE.search(raw)
    if match:
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            pass

    return None


def _validate(data: dict[str, Any]) -> Decision | None:
    """Validate required fields and coerce types.

    Args:
        data: Parsed dict from LLM response.

    Returns:
        Decision if valid, None if required fields are missing/invalid.
    """
    decision_str = data.get("decision", "")
    priority_raw = data.get("priority", 1)
    reason       = str(data.get("reason", "no reason given"))[:80]

    if decision_str not in _VALID_DECISIONS:
        logger.warning(
            "LLM returned unknown decision '%s'; valid=%s",
            decision_str,
            _VALID_DECISIONS,
        )
        # Graceful degradation: default to "drone"
        decision_str = "drone"

    try:
        priority = max(1, min(5, int(priority_raw)))
    except (TypeError, ValueError):
        priority = 1

    return Decision(
        decision=decision_str,
        priority=priority,
        reason=reason,
        source="llm",
    )
