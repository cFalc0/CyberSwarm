"""
bot/bot.py — Main CyberSwarm class.

Inherits from sc2.BotAI and wires together every subsystem:
  - macro:    opener + build order + economy
  - micro:    combat + queens
  - strategy: dispatcher (tree + LLM fallback)
  - scouting: ScoutManager

``on_step`` is called by the engine every game tick.  Heavy logic is
gated behind per-frame or per-interval guards to keep the bot responsive.
"""

from __future__ import annotations

import logging

from sc2.bot_ai import BotAI
from sc2.ids.unit_typeid import UnitTypeId

from bot.scout import ScoutManager
from macro.opener import OpenerManager
from macro.economy import EconomyManager
from macro.build_order import get_build_order
from macro.zvz import ZvZManager
from micro.combat import CombatManager
from micro.queens import QueenManager
from strategy.dispatcher import Dispatcher
import config

logger = logging.getLogger(__name__)


class CyberSwarm(BotAI):
    """Top-level Zerg bot that coordinates all subsystems.

    Attributes:
        enemy_race:             Detected enemy race string (starts as ``"Unknown"``).
        scouted_units:          Running list of enemy unit type-id strings observed.
        enemy_base_location:    Dict with ``x``/``y`` keys once located, else None.
        enemy_expansion_count:  Estimated number of enemy bases (updated by ScoutManager).
        build_mode:             Active build mode string from config.
    """

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def on_start(self) -> None:
        """Initialise subsystems once the game begins."""
        # Intelligence state written by ScoutManager
        self.enemy_race:            str         = "Unknown"
        self.enemy_rushing:         bool        = False  # True when enemy natural seen empty
        self.scouted_units:         list[str]   = []
        self.enemy_base_location:   dict | None = None
        self.enemy_expansion_count: int         = 1  # assume at least main base

        self.build_mode: str = config.BUILD_MODE

        # Subsystem instances
        self._scout      = ScoutManager(self)
        self._opener     = OpenerManager(self)
        self._economy    = EconomyManager(self)
        self._zvz        = ZvZManager(self)
        self._combat     = CombatManager(self)
        self._queens     = QueenManager(self)
        self._dispatcher = Dispatcher(self)

        self._step_counter: int = 0

        logger.info(
            "CyberSwarm started | map=%s | build_mode=%s",
            self.game_info.map_name,
            self.build_mode,
        )

    async def on_step(self, iteration: int) -> None:
        """Called every game tick.

        Args:
            iteration: Engine-provided step counter (0-indexed).
        """
        self._step_counter = iteration

        # 1. Scouting — OL routing + drone scout + enemy expansion tracking
        await self._scout.on_step()

        # 2. Macro — opener then economy/build-order management
        await self._opener.on_step()
        await self._economy.on_step()

        # 3. Micro — runs every frame (hardcoded, no LLM involvement)
        await self._combat.on_step()
        await self._queens.on_step()

        # 3b. ZvZ-specific tech + army — only active when race is confirmed Zerg
        if self.enemy_race == "Zerg":
            await self._zvz.on_step()

        # 4. Strategy dispatcher — queries tree / LLM on an interval
        await self._dispatcher.on_step()

    # ------------------------------------------------------------------
    # Event hooks
    # ------------------------------------------------------------------

    async def on_unit_created(self, unit) -> None:
        """Log newly created units for debug purposes."""
        logger.debug("Unit created: %s tag=%d", unit.type_id, unit.tag)

    async def on_building_construction_complete(self, unit) -> None:
        """React to structures finishing."""
        logger.debug("Building complete: %s", unit.type_id)

    async def on_end(self, game_result) -> None:
        """Log the game outcome and flush decision logs."""
        logger.info("Game ended — result: %s", game_result)
        self._dispatcher.flush_logs()
