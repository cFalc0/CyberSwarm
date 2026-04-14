"""
strategy/dispatcher.py — Strategic decision dispatcher.

Coordinates the two-layer decision system:
  1. Evaluates the deterministic rule tree (strategy/tree.py) first.
  2. Falls back to the Ollama LLM (brain/client.py) when the tree returns
     None (anomalous / unknown situation).

Decisions are throttled: only logged when they change or every 5 game-seconds,
so the log stays readable instead of flooding with 6 identical entries/second.
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import TYPE_CHECKING, Any

import config
from bot.state import snapshot
from strategy.tree import evaluate, Decision
from brain.client import OllamaClient
from brain.parser import parse_llm_response

if TYPE_CHECKING:
    from bot.bot import CyberSwarm

logger = logging.getLogger(__name__)

# Only write a log entry when decision changes OR this many game-seconds pass
_LOG_THROTTLE_SECS: float = 5.0


class Dispatcher:
    """Orchestrates tree → LLM decision pipeline with throttled logging.

    Attributes:
        bot:                  CyberSwarm reference.
        _client:              Shared OllamaClient instance.
        _last_llm_time:       Wall-clock time of last LLM call.
        _last_decision:       Most recent Decision object.
        _last_logged_key:     (decision, reason) of last written log entry.
        _last_log_game_time:  Game-time (seconds) of last written log entry.
        _log_buffer:          Decision dicts pending flush to disk.
    """

    def __init__(self, bot: "CyberSwarm") -> None:
        self.bot:                 "CyberSwarm"        = bot
        self._client:             OllamaClient       = OllamaClient()
        self._last_llm_time:      float              = 0.0
        self._last_decision:      Decision | None    = None
        self._last_logged_key:    tuple | None       = None
        self._last_log_game_time: float              = -_LOG_THROTTLE_SECS
        self._log_buffer:         list[dict[str, Any]] = []

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def on_step(self) -> None:
        """Called each game step; evaluates tree then optionally queries LLM."""
        state = snapshot(self.bot)
        now   = time.monotonic()

        decision = evaluate(state)

        if decision is not None:
            decision.source = "tree"
            self._maybe_record(state, decision)
            self._last_decision = decision
            return

        # --- Anomalous: try LLM if enabled and interval elapsed ---
        if not config.USE_LLM:
            return

        interval = config.LLM_INTERVAL[state["phase"]]
        if (now - self._last_llm_time) < interval:
            return

        self._last_llm_time = now
        llm_decision = await self._query_llm(state)
        if llm_decision:
            llm_decision.source = "llm"
            self._maybe_record(state, llm_decision)
            self._last_decision = llm_decision

    def flush_logs(self) -> None:
        """Write all buffered decisions to a JSONL file in data/logs/."""
        if not self._log_buffer:
            return
        os.makedirs(config.LOG_DIR, exist_ok=True)
        log_path = os.path.join(config.LOG_DIR, f"decisions_{int(time.time())}.jsonl")
        with open(log_path, "w", encoding="utf-8") as fh:
            for entry in self._log_buffer:
                fh.write(json.dumps(entry) + "\n")
        logger.info("Decision log: %s (%d entries)", log_path, len(self._log_buffer))
        self._log_buffer.clear()

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _maybe_record(self, state: dict[str, Any], decision: Decision) -> None:
        """Record decision only when it changes or enough game-time has passed."""
        current_key   = (decision.decision, decision.reason)
        game_time_sec = self.bot.time

        changed  = current_key != self._last_logged_key
        throttle = (game_time_sec - self._last_log_game_time) >= _LOG_THROTTLE_SECS

        if not (changed or throttle):
            return

        self._last_logged_key    = current_key
        self._last_log_game_time = game_time_sec

        entry = {
            "game_time": state["game_time"],
            "phase":     state["phase"],
            "source":    decision.source,
            "decision":  decision.decision,
            "priority":  decision.priority,
            "reason":    decision.reason,
            # economy snapshot for debugging
            "minerals":  state["minerals"],
            "vespene":   state["vespene"],
            "drones":    state["drones"],
            "bases":     state["base_count"],
            "enemy_bases": state["enemy_base_count"],
        }
        self._log_buffer.append(entry)

        logger.info(
            "[%s] %-8s (%s) p=%d — %s",
            state["game_time"], decision.decision,
            decision.source, decision.priority, decision.reason,
        )

        if len(self._log_buffer) >= 200:
            self.flush_logs()

    async def _query_llm(self, state: dict[str, Any]) -> Decision | None:
        try:
            raw = await self._client.query(state)
            return parse_llm_response(raw)
        except Exception as exc:
            logger.warning("LLM query failed: %s", exc)
            return None
