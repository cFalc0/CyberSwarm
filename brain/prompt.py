"""
brain/prompt.py — Prompt construction for Ollama requests.

Builds the system prompt and user message that are sent to the LLM.
Keeping prompts in their own module makes them easy to tune without
touching the HTTP client.
"""

from __future__ import annotations

import json
from typing import Any

# ---------------------------------------------------------------------------
# System prompt — injected once per session (or per call if stateless)
# ---------------------------------------------------------------------------

SYSTEM_PROMPT: str = (
    "You are a StarCraft II Zerg strategist AI assistant. "
    "You receive a JSON snapshot of the current game state and must return "
    "ONLY a single-line JSON object — no prose, no markdown, no explanation. "
    "Response format (strict): "
    '{"decision": "<drone|rush|expand|tech|defend>", '
    '"priority": <1-5>, '
    '"reason": "<max 10 words>"} '
    "Higher priority = more urgent. "
    "Base your decision on Zerg macro/micro principles. "
    "Never return anything except the JSON object."
)


def build_user_message(state: dict[str, Any]) -> str:
    """Construct the user-turn message from a game state snapshot.

    Args:
        state: Dict produced by ``bot.state.snapshot()``.

    Returns:
        A compact JSON string describing the current game situation.
    """
    # Only send fields the LLM actually needs; trim noise
    payload = {
        "minerals":       state["minerals"],
        "vespene":        state["vespene"],
        "supply":         f"{state['supply_used']}/{state['supply_cap']}",
        "drones":         state["drones"],
        "zerglings":      state["zerglings"],
        "bases":          state["base_count"],
        "enemy_race":     state["enemy_race"],
        "scouted_units":  state["scouted_units"][:10],  # cap list length
        "game_time":      state["game_time"],
        "phase":          state["phase"],
    }
    return json.dumps(payload, separators=(",", ":"))


def build_messages(state: dict[str, Any]) -> list[dict[str, str]]:
    """Build the full Ollama ``messages`` array for a chat request.

    Args:
        state: Current game state snapshot.

    Returns:
        List of ``{"role": ..., "content": ...}`` dicts.
    """
    return [
        {"role": "system",  "content": SYSTEM_PROMPT},
        {"role": "user",    "content": build_user_message(state)},
    ]
