"""
micro/queens.py — Queen micro: inject larvae and spread creep.

Doctrine:
  - Inject all hatcheries — critical, non-negotiable.
    A missed inject cycle is a significant larvae loss.
  - Target 8+ queens by mid game (one per base + extras for creep).
  - Mid/late game: extra queens dedicated to creep spread only.
  - Creep highway connecting all bases; target 50%+ map coverage.

Runs every game tick — no LLM involvement.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId

if TYPE_CHECKING:
    from bot.bot import CyberSwarm

logger = logging.getLogger(__name__)

# Energy costs
INJECT_ENERGY_COST:       int = 25
CREEP_TUMOR_ENERGY_COST:  int = 25

# Queens produce enough energy for one inject per ~30s at ~1 energy/sec
# So we check every step but gate on energy threshold.


class QueenManager:
    """Manages Queen abilities: inject larvae and spread creep tumours.

    Attributes:
        bot: Reference to the running CyberSwarm instance.
    """

    def __init__(self, bot: "CyberSwarm") -> None:
        self.bot: "CyberSwarm" = bot

    async def on_step(self) -> None:
        """Per-frame Queen management tick.

        Priority order:
          1. Inject hatcheries that need larvae (critical)
          2. Spread creep tumours with remaining queens
        """
        await self.inject_all()
        await self.spread_creep()

    # ------------------------------------------------------------------
    # Inject larvae — critical priority
    # ------------------------------------------------------------------

    async def inject_all(self) -> None:
        """Assign each ready queen to inject its nearest hatchery.

        A hatchery needs an inject when it does not have the
        ``QUEENSPAWNLARVATIMER`` buff active.
        """
        queens = self.bot.units(UnitTypeId.QUEEN).ready

        # All hatcheries that currently need an inject
        hatcheries = (
            self.bot.structures(UnitTypeId.HATCHERY).ready
            | self.bot.structures(UnitTypeId.LAIR).ready
            | self.bot.structures(UnitTypeId.HIVE).ready
        )
        needs_inject = hatcheries.filter(
            lambda h: not h.has_buff(BuffId.QUEENSPAWNLARVATIMER)
        )

        if not needs_inject:
            return

        for queen in queens:
            if queen.energy < INJECT_ENERGY_COST:
                continue
            # Find the closest hatch that still needs inject
            target_hatch = needs_inject.closest_to(queen)
            if target_hatch is None:
                break
            queen(AbilityId.EFFECT_INJECTLARVA, target_hatch)
            logger.debug(
                "Queen %d injecting hatch at %s", queen.tag, target_hatch.position
            )
            # Remove from the local set so two queens don't double-inject
            needs_inject = needs_inject.filter(lambda h: h.tag != target_hatch.tag)
            if not needs_inject:
                break

    # ------------------------------------------------------------------
    # Creep spread
    # ------------------------------------------------------------------

    async def spread_creep(self) -> None:
        """Queens with surplus energy drop creep tumours to extend the highway.

        Strategy: spread along the path between bases first (connect all
        hatcheries), then push outward toward the enemy side of the map.
        """
        # Only spread creep mid-game onward — early queens are defensive
        if self.bot.time < 180:  # before 3 minutes
            return

        queens = self.bot.units(UnitTypeId.QUEEN).ready.filter(
            lambda q: q.energy >= CREEP_TUMOR_ENERGY_COST
        )
        if not queens:
            return

        for queen in queens:
            # Don't spread if the queen is needed for inject
            # (she still has inject priority — this only fires if no inject target)
            hatcheries = (
                self.bot.structures(UnitTypeId.HATCHERY).ready
                | self.bot.structures(UnitTypeId.LAIR).ready
                | self.bot.structures(UnitTypeId.HIVE).ready
            )
            needs_inject = hatcheries.filter(
                lambda h: not h.has_buff(BuffId.QUEENSPAWNLARVATIMER)
            )
            if needs_inject and queen.energy >= INJECT_ENERGY_COST:
                continue  # inject is higher priority

            # Find a position forward from this queen to place a tumour
            target = self._find_creep_spread_position(queen)
            if target is None:
                continue

            queen(AbilityId.BUILD_CREEPTUMOR_QUEEN, target)
            logger.debug("Queen %d dropping creep tumor at %s", queen.tag, target)

    def _find_creep_spread_position(self, queen) -> "Point2 | None":
        """Find a valid position ahead of the queen to place a creep tumour.

        Tries to extend creep 10 units in the direction of the enemy start.
        Falls back to a position between our bases if no creep is reachable.

        TODO: Add smarter pathfinding along creep frontier for full highway.
        """
        from sc2.position import Point2

        enemy_dir = (
            self.bot.enemy_start_locations[0] - queen.position
        ).normalized

        # Try positions stepping toward enemy
        for distance in (10, 8, 6):
            candidate: Point2 = queen.position + enemy_dir * distance
            # Must be on creep to place a tumor
            if self.bot.has_creep(candidate):
                return candidate

        return None
