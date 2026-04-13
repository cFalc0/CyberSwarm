"""
brain/client.py — Async Ollama HTTP client.

Sends game-state snapshots to a locally running Ollama instance and
returns the raw model reply string.  Uses aiohttp for non-blocking I/O
so the SC2 game loop is never stalled waiting for the LLM.

Target response time: 300–500 ms (qwen3:8b with think=False).
"""

from __future__ import annotations

import json
import logging
from typing import Any

import aiohttp

import config
from brain.prompt import build_messages

logger = logging.getLogger(__name__)


class OllamaClient:
    """Async HTTP client for the Ollama chat API.

    A single instance is shared for the lifetime of the game so the
    underlying TCP connection can be reused across multiple queries.

    Attributes:
        url:     Full Ollama endpoint URL from config.
        model:   Model name string (e.g. ``"qwen3:8b"``).
        think:   Whether to enable the model's thinking/reasoning mode.
        timeout: aiohttp ClientTimeout in seconds.
    """

    def __init__(self) -> None:
        self.url:     str   = config.OLLAMA_URL
        self.model:   str   = config.OLLAMA_MODEL
        self.think:   bool  = config.THINK_MODE
        self.timeout: float = config.LLM_TIMEOUT
        self._session: aiohttp.ClientSession | None = None

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    async def _get_session(self) -> aiohttp.ClientSession:
        """Return (or lazily create) the shared aiohttp ClientSession."""
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=self.timeout)
            self._session = aiohttp.ClientSession(timeout=timeout)
        return self._session

    async def close(self) -> None:
        """Close the underlying HTTP session.  Call on game end."""
        if self._session and not self._session.closed:
            await self._session.close()

    # ------------------------------------------------------------------
    # Public query method
    # ------------------------------------------------------------------

    async def query(self, state: dict[str, Any]) -> str:
        """Send a game-state snapshot to Ollama and return the reply text.

        Args:
            state: Game state dict from ``bot.state.snapshot()``.

        Returns:
            Raw content string from the model's first reply message.

        Raises:
            aiohttp.ClientError: On HTTP or connection failures.
            asyncio.TimeoutError: If the request exceeds ``self.timeout``.
            ValueError: If the response JSON is malformed.
        """
        messages = build_messages(state)
        payload  = self._build_payload(messages)

        session = await self._get_session()
        async with session.post(self.url, json=payload) as resp:
            resp.raise_for_status()
            data = await resp.json(content_type=None)

        content = self._extract_content(data)
        logger.debug("LLM raw reply: %s", content[:120])
        return content

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _build_payload(self, messages: list[dict[str, str]]) -> dict[str, Any]:
        """Construct the Ollama /api/chat request body.

        Args:
            messages: List of role/content message dicts.

        Returns:
            JSON-serialisable request payload.
        """
        payload: dict[str, Any] = {
            "model":      self.model,
            "messages":   messages,
            "stream":     False,
            "keep_alive": -1,          # keep model loaded in VRAM indefinitely
            "options": {
                "temperature": 0.2,   # low randomness for consistent JSON
                "num_predict": 80,    # cap tokens — we expect a tiny JSON object
            },
        }
        # Disable thinking mode if supported by the model
        if not self.think:
            payload["think"] = False
        return payload

    @staticmethod
    def _extract_content(data: dict[str, Any]) -> str:
        """Pull the assistant message content from an Ollama response.

        Args:
            data: Parsed JSON response from Ollama.

        Returns:
            Content string of the first assistant message.

        Raises:
            ValueError: If the expected keys are absent.
        """
        try:
            return data["message"]["content"].strip()
        except (KeyError, TypeError) as exc:
            raise ValueError(f"Unexpected Ollama response shape: {data}") from exc
