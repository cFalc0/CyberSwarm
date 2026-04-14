"""
macro/opener.py — Hardcoded ZvX safe opener execution.

Reads the active build order from build_order.py and executes each step
when the supply threshold is met.  Steps that require structures (e.g.
Spawning Pool) block progress until the prerequisite completes.

The opener is considered «done» once all steps in the build order have
been issued.  After that, economy.py takes over worker/building production.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId

import config
from macro.build_order import get_build_order, BuildStep

if TYPE_CHECKING:
    from bot.bot import CyberSwarm

logger = logging.getLogger(__name__)


class OpenerManager:
    """Executes the configured opening build order step-by-step.

    Attributes:
        bot:        Reference to the main CyberSwarm instance.
        steps:      Remaining build-order steps to execute.
        done:       True when every step has been issued.
    """

    def __init__(self, bot: "CyberSwarm") -> None:
        self.bot:   "CyberSwarm"      = bot
        self.steps: list[BuildStep]  = list(get_build_order(config.BUILD_MODE))
        self.done:  bool             = False

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def on_step(self) -> None:
        """Attempt to execute the next pending build-order step."""
        if self.done:
            return

        if not self.steps:
            self.done = True
            logger.info("Opener complete — handing off to economy manager.")
            return

        step = self.steps[0]

        if not await self._try_execute(step):
            return  # Not ready yet; retry next frame

        # Step issued successfully
        self.steps.pop(0)
        logger.info(
            "[%.1fs] Opener step executed: %s (supply=%d)",
            self.bot.time, step.label, self.bot.supply_used,
        )

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    async def _try_execute(self, step: BuildStep) -> bool:
        """Try to issue a single build step.

        Args:
            step: The BuildStep to attempt.

        Returns:
            True if the action was successfully issued, False if conditions
            are not met yet (supply, resources, etc.).
        """
        # Wait until supply threshold reached
        if self.bot.supply_used < step.supply:
            return False

        action = step.action

        # --- Unit / structure production ---
        if isinstance(action, UnitTypeId):
            return await self._build_unit(action, step)

        # --- Research / upgrade ---
        if isinstance(action, UpgradeId):
            return await self._research_upgrade(action, step)

        return False

    async def _build_unit(self, uid: UnitTypeId, step: BuildStep) -> bool:
        """Attempt to train or construct a unit/building.

        Args:
            uid:  UnitTypeId to produce.
            step: The originating BuildStep (for logging).

        Returns:
            True if the command was issued.
        """
        if uid == UnitTypeId.OVERLORD:
            # Produced from larva
            if self.bot.can_afford(UnitTypeId.OVERLORD):
                self.bot.train(UnitTypeId.OVERLORD)
                return True
            return False

        if uid == UnitTypeId.HATCHERY:
            if not self.bot.can_afford(UnitTypeId.HATCHERY):
                return False
            # Expand to next available expansion
            location = await self.bot.get_next_expansion()
            if location is None:
                logger.warning("No expansion location found for Hatchery.")
                return step.optional  # skip if optional
            await self.bot.build(UnitTypeId.HATCHERY, near=location)
            return True

        if uid == UnitTypeId.SPAWNINGPOOL:
            if not self.bot.can_afford(UnitTypeId.SPAWNINGPOOL):
                return False
            if self.bot.structures(UnitTypeId.SPAWNINGPOOL).exists:
                return True  # already built
            drone = self.bot.units(UnitTypeId.DRONE)
            if not drone:
                return False
            await self.bot.build(
                UnitTypeId.SPAWNINGPOOL,
                near=self.bot.start_location,
            )
            return True

        if uid == UnitTypeId.EXTRACTOR:
            if not self.bot.can_afford(UnitTypeId.EXTRACTOR):
                return False
            geysers = self.bot.vespene_geyser.closer_than(
                10, self.bot.start_location
            )
            if not geysers:
                return False
            await self.bot.build(UnitTypeId.EXTRACTOR, geysers.first)
            return True

        if uid == UnitTypeId.QUEEN:
            # Pool must be READY — without it train() silently fails in SC2
            if not self.bot.structures(UnitTypeId.SPAWNINGPOOL).ready.exists:
                return False
            hatch = (
                self.bot.structures(UnitTypeId.HATCHERY).ready
                | self.bot.structures(UnitTypeId.LAIR).ready
                | self.bot.structures(UnitTypeId.HIVE).ready
            )
            if not hatch:
                return False
            # Skip if economy already covered this slot (avoids 3-queen overshoot)
            queens_total = (
                self.bot.units(UnitTypeId.QUEEN).amount
                + self.bot.already_pending(UnitTypeId.QUEEN)
            )
            if queens_total >= hatch.amount:
                return True  # already enough — consider step done
            if not self.bot.can_afford(UnitTypeId.QUEEN):
                return False
            hatch.first.train(UnitTypeId.QUEEN)
            return True

        if uid == UnitTypeId.ZERGLING:
            # Pool must be READY — zerglings require spawning pool
            if not self.bot.structures(UnitTypeId.SPAWNINGPOOL).ready.exists:
                return False
            if not self.bot.can_afford(UnitTypeId.ZERGLING):
                return False
            self.bot.train(UnitTypeId.ZERGLING)
            return True

        # Generic fallback for other units
        if self.bot.can_afford(uid):
            self.bot.train(uid)
            return True
        return False

    async def _research_upgrade(self, upgrade: UpgradeId, step: BuildStep) -> bool:
        """Attempt to research an upgrade.

        Args:
            upgrade: The UpgradeId to research.
            step:    The originating BuildStep.

        Returns:
            True if the research command was issued.
        """
        # TODO: implement upgrade research dispatch
        logger.debug("Research stub called for %s", upgrade)
        return False
