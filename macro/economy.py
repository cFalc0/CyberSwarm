"""
macro/economy.py — Ongoing economy, tech, upgrade, and army management.

Runs every game step after the opener completes.  Implements the Zerg
economic doctrine:
  1. Worker saturation across all bases
  2. Supply management (Overlords)
  3. Gas extraction
  4. Tech progression: Metabolic Boost → Lair → +1/+1 → Spire → Hive → +2/+2 → +3/+3
  5. Minimal army (defensive lings, mutas at Lair, ultras at Hive)

The philosophy: growth is the win condition — become uncontainable.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId
from sc2.ids.ability_id import AbilityId

from bot.state import get_phase

if TYPE_CHECKING:
    from bot.bot import CyberSwarm

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tuning constants
# ---------------------------------------------------------------------------
MAX_WORKERS_PER_BASE:      int = 16
GAS_WORKERS_PER_EXTRACTOR: int = 3
OVERLORD_BUFFER:           int = 4   # build Overlord when supply_left ≤ this

# Minimum lings to keep for base defense by phase
MIN_LINGS: dict[str, int] = {"early": 6, "mid": 12, "late": 20}

# Maximum mutas to produce (gas-intensive — cap to keep drones funded)
MAX_MUTAS: int = 12


class EconomyManager:
    """Manages worker production, supply, gas, tech, upgrades, and light army.

    Attributes:
        bot: Reference to the running CyberSwarm instance.
    """

    def __init__(self, bot: "CyberSwarm") -> None:
        self.bot: "CyberSwarm" = bot

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def on_step(self) -> None:
        """Economy tick — called every game step."""
        await self._manage_supply()
        await self._manage_workers()
        await self._manage_gas()
        await self._manage_expansion()
        await self._manage_queens()
        await self._manage_tech_buildings()
        self._manage_upgrades()
        await self._manage_army()

    # ------------------------------------------------------------------
    # Supply
    # ------------------------------------------------------------------

    async def _manage_supply(self) -> None:
        """Build Overlords proactively to avoid supply blocks."""
        if self.bot.supply_cap >= 200:
            return
        supply_left = self.bot.supply_cap - self.bot.supply_used
        if supply_left <= OVERLORD_BUFFER:
            if self.bot.can_afford(UnitTypeId.OVERLORD):
                self.bot.train(UnitTypeId.OVERLORD)

    # ------------------------------------------------------------------
    # Workers
    # ------------------------------------------------------------------

    async def _manage_workers(self) -> None:
        """Produce drones up to ideal saturation across all bases.

        Doctrine: drone until 3 bases are saturated; never sacrifice all
        supply to army — always leave room for drones.
        """
        current_workers = self.bot.workers.amount
        hatcheries = (
            self.bot.structures(UnitTypeId.HATCHERY).ready
            | self.bot.structures(UnitTypeId.LAIR).ready
            | self.bot.structures(UnitTypeId.HIVE).ready
        )
        ideal_workers = hatcheries.amount * MAX_WORKERS_PER_BASE

        if current_workers < ideal_workers:
            if self.bot.can_afford(UnitTypeId.DRONE):
                self.bot.train(UnitTypeId.DRONE)

    # ------------------------------------------------------------------
    # Expansion
    # ------------------------------------------------------------------

    async def _manage_expansion(self) -> None:
        """Build new hatcheries based on saturation and Artosis +1 doctrine.

        Triggers:
          1. Saturation  — drones ≥ 85 % of current ideal capacity.
          2. Artosis     — we have ≤ enemy base count (always want +1).

        Caps by phase: early=2, mid=4, late=6 (hard ceiling).
        Does not build if a hatchery is already pending (includes morphing).
        """
        phase = get_phase(self.bot.time)
        max_bases = {"early": 2, "mid": 4, "late": 6}[phase]

        hatcheries = (
            self.bot.structures(UnitTypeId.HATCHERY)
            | self.bot.structures(UnitTypeId.LAIR)
            | self.bot.structures(UnitTypeId.HIVE)
        )
        base_count = hatcheries.amount

        if base_count >= max_bases:
            return

        # Avoid queuing a second hatchery while one is already being built
        if self.bot.already_pending(UnitTypeId.HATCHERY):
            return

        # Trigger 1: saturation
        ideal_drones = base_count * MAX_WORKERS_PER_BASE
        saturated = ideal_drones > 0 and self.bot.workers.amount >= ideal_drones * 0.85

        # Trigger 2: Artosis +1 doctrine
        enemy_bases  = getattr(self.bot, "enemy_expansion_count", 1)
        need_artosis = base_count <= enemy_bases

        if not (saturated or need_artosis):
            return

        if not self.bot.can_afford(UnitTypeId.HATCHERY):
            return

        location = await self.bot.get_next_expansion()
        if location is None:
            logger.warning("No expansion location found — skipping expand")
            return

        await self.bot.build(UnitTypeId.HATCHERY, near=location)
        pct = int(self.bot.workers.amount / ideal_drones * 100) if ideal_drones else 0
        logger.info(
            "Expanding to %s | base_count=%d→%d | sat=%d%% | enemy_bases=%d",
            location, base_count, base_count + 1, pct, enemy_bases,
        )

    # ------------------------------------------------------------------
    # Queens
    # ------------------------------------------------------------------

    async def _manage_queens(self) -> None:
        """Ensure one queen per hatchery/lair/hive is being produced.

        Trains a new queen whenever:
          - There are fewer queens (alive + pending) than bases.
          - A spawning pool and at least one hatchery are ready.
          - We can afford a queen.

        Queens are trained from the hatchery with the most energy (likely
        idle and ready to inject).
        """
        pool_exists = self.bot.structures(UnitTypeId.SPAWNINGPOOL).ready.exists
        if not pool_exists:
            return

        hatcheries = (
            self.bot.structures(UnitTypeId.HATCHERY).ready
            | self.bot.structures(UnitTypeId.LAIR).ready
            | self.bot.structures(UnitTypeId.HIVE).ready
        )
        if not hatcheries:
            return

        base_count    = hatcheries.amount
        queens_total  = (
            self.bot.units(UnitTypeId.QUEEN).amount
            + self.bot.already_pending(UnitTypeId.QUEEN)
        )

        if queens_total >= base_count:
            return

        if not self.bot.can_afford(UnitTypeId.QUEEN):
            return

        # Train from the hatchery with the most available energy
        hatch = max(hatcheries, key=lambda h: h.energy)
        hatch.train(UnitTypeId.QUEEN)
        logger.info(
            "Training Queen at %s (queens=%d, bases=%d)",
            hatch.position, queens_total + 1, base_count,
        )

    # ------------------------------------------------------------------
    # Gas
    # ------------------------------------------------------------------

    async def _manage_gas(self) -> None:
        """Build extractors and keep them staffed.

        Gas cap by phase prevents over-extracting early:
          early → 1 extractor total  (enough for Metabolic Boost)
          mid   → 2 extractors       (main + natural geyser)
          late  → all geysers

        Limiting early gas means fewer drones pulled off minerals while
        Metabolic Boost research is in progress.
        """
        pool_exists = self.bot.structures(UnitTypeId.SPAWNINGPOOL).exists
        if not pool_exists:
            return

        phase = get_phase(self.bot.time)
        max_extractors = {"early": 1, "mid": 2, "late": 999}[phase]

        # Count total gas buildings (gas_buildings includes under-construction ones)
        current_count = self.bot.gas_buildings.amount

        if current_count < max_extractors:
            hatcheries = (
                self.bot.structures(UnitTypeId.HATCHERY).ready
                | self.bot.structures(UnitTypeId.LAIR).ready
                | self.bot.structures(UnitTypeId.HIVE).ready
            )
            for hatch in hatcheries:
                geysers_nearby = self.bot.vespene_geyser.closer_than(12, hatch)
                for geyser in geysers_nearby:
                    if self.bot.gas_buildings.closer_than(2, geyser).exists:
                        continue
                    if self.bot.can_afford(UnitTypeId.EXTRACTOR):
                        await self.bot.build(UnitTypeId.EXTRACTOR, geyser)
                        logger.info(
                            "Building Extractor near %s (phase=%s, count=%d/%d)",
                            hatch.position, phase, current_count + 1, max_extractors,
                        )
                        return  # one at a time

        # Staff existing extractors
        for extractor in self.bot.gas_buildings.ready:
            if extractor.assigned_harvesters < GAS_WORKERS_PER_EXTRACTOR:
                workers_nearby = self.bot.workers.closer_than(15, extractor)
                if workers_nearby:
                    workers_nearby.random.gather(extractor)

    # ------------------------------------------------------------------
    # Tech buildings
    # ------------------------------------------------------------------

    async def _manage_tech_buildings(self) -> None:
        """Progress through the tech tree in priority order.

        Priority:
          1. Metabolic Boost available → already handled via upgrades
          2. Lair: when 3 bases + metabolic boost done
          3. Evolution Chamber x2: when Lair is building/done
          4. Spire: when Lair is done
          5. Infestation Pit: when 4 bases
          6. Hive: when Infestation Pit done + +1 upgrades researched
          7. Ultralisk Cavern: when Hive done
        """
        metabolic_done = UpgradeId.ZERGLINGMOVEMENTSPEED in self.bot.state.upgrades
        base_count = (
            self.bot.structures(UnitTypeId.HATCHERY)
            | self.bot.structures(UnitTypeId.LAIR)
            | self.bot.structures(UnitTypeId.HIVE)
        ).amount

        # --- Lair ---
        has_lair_or_hive = (
            self.bot.structures(UnitTypeId.LAIR).exists
            or self.bot.structures(UnitTypeId.HIVE).exists
        )
        if not has_lair_or_hive and metabolic_done and base_count >= 3:
            if self.bot.can_afford(UnitTypeId.LAIR):
                hatch = self.bot.structures(UnitTypeId.HATCHERY).ready
                if hatch:
                    hatch.first(AbilityId.UPGRADETOLAIR_LAIR)
                    logger.info("Morphing Hatchery → Lair")
                    return

        # --- Evolution Chambers (×2 for parallel +1/+1) ---
        evo_count = self.bot.structures(UnitTypeId.EVOLUTIONCHAMBER).amount
        lair_exists = self.bot.structures(UnitTypeId.LAIR).exists or self.bot.structures(UnitTypeId.HIVE).exists
        if lair_exists and evo_count < 2:
            if self.bot.can_afford(UnitTypeId.EVOLUTIONCHAMBER):
                await self.bot.build(
                    UnitTypeId.EVOLUTIONCHAMBER,
                    near=self.bot.start_location,
                )
                logger.info("Building Evolution Chamber (%d/2)", evo_count + 1)
                return

        # --- Spire ---
        has_spire = (
            self.bot.structures(UnitTypeId.SPIRE).exists
            or self.bot.structures(UnitTypeId.GREATERSPIRE).exists
        )
        lair_ready = (
            self.bot.structures(UnitTypeId.LAIR).ready.exists
            or self.bot.structures(UnitTypeId.HIVE).ready.exists
        )
        if lair_ready and not has_spire:
            if self.bot.can_afford(UnitTypeId.SPIRE):
                await self.bot.build(UnitTypeId.SPIRE, near=self.bot.start_location)
                logger.info("Building Spire for Mutalisk transition")
                return

        # --- Infestation Pit (Hive prerequisite) ---
        has_inf_pit = self.bot.structures(UnitTypeId.INFESTATIONPIT).exists
        if lair_ready and not has_inf_pit and base_count >= 4:
            if self.bot.can_afford(UnitTypeId.INFESTATIONPIT):
                await self.bot.build(
                    UnitTypeId.INFESTATIONPIT,
                    near=self.bot.start_location,
                )
                logger.info("Building Infestation Pit for Hive transition")
                return

        # --- Hive ---
        has_hive = self.bot.structures(UnitTypeId.HIVE).exists
        inf_pit_ready = self.bot.structures(UnitTypeId.INFESTATIONPIT).ready.exists
        melee1_done = UpgradeId.ZERGMELEEWEAPONSLEVEL1 in self.bot.state.upgrades
        if inf_pit_ready and not has_hive and melee1_done:
            if self.bot.can_afford(UnitTypeId.HIVE):
                lair = self.bot.structures(UnitTypeId.LAIR).ready
                if lair:
                    lair.first(AbilityId.UPGRADETOHIVE_HIVE)
                    logger.info("Morphing Lair → Hive")
                    return

        # --- Ultralisk Cavern ---
        hive_ready  = self.bot.structures(UnitTypeId.HIVE).ready.exists
        has_ultra_c = self.bot.structures(UnitTypeId.ULTRALISKCAVERN).exists
        if hive_ready and not has_ultra_c:
            if self.bot.can_afford(UnitTypeId.ULTRALISKCAVERN):
                await self.bot.build(
                    UnitTypeId.ULTRALISKCAVERN,
                    near=self.bot.start_location,
                )
                logger.info("Building Ultralisk Cavern")

    # ------------------------------------------------------------------
    # Upgrades
    # ------------------------------------------------------------------

    def _manage_upgrades(self) -> None:
        """Research upgrades in doctrine priority order.

        Priority:
          1. Metabolic Boost  (first gas ever spent)
          2. +1 Melee + +1 Armor simultaneously
          3. +2 Melee + +2 Armor
          4. Adrenal Glands (Hive)
          5. +3 Melee + +3 Armor
        """
        upgrades = self.bot.state.upgrades

        # 1. Metabolic Boost — absolute first priority once pool + gas ready
        if UpgradeId.ZERGLINGMOVEMENTSPEED not in upgrades:
            if self.bot.already_pending_upgrade(UpgradeId.ZERGLINGMOVEMENTSPEED) == 0:
                self.bot.research(UpgradeId.ZERGLINGMOVEMENTSPEED)
                return

        evo_chambers = self.bot.structures(UnitTypeId.EVOLUTIONCHAMBER).ready.idle
        if not evo_chambers:
            return

        # 2. +1 Melee
        if UpgradeId.ZERGMELEEWEAPONSLEVEL1 not in upgrades:
            if self.bot.already_pending_upgrade(UpgradeId.ZERGMELEEWEAPONSLEVEL1) == 0:
                self.bot.research(UpgradeId.ZERGMELEEWEAPONSLEVEL1)

        # 2b. +1 Armor (parallel if 2nd evo chamber)
        if UpgradeId.ZERGGROUNDARMORSLEVEL1 not in upgrades:
            if self.bot.already_pending_upgrade(UpgradeId.ZERGGROUNDARMORSLEVEL1) == 0:
                self.bot.research(UpgradeId.ZERGGROUNDARMORSLEVEL1)
                return

        # 3. +2 Melee
        if UpgradeId.ZERGMELEEWEAPONSLEVEL2 not in upgrades:
            if self.bot.already_pending_upgrade(UpgradeId.ZERGMELEEWEAPONSLEVEL2) == 0:
                self.bot.research(UpgradeId.ZERGMELEEWEAPONSLEVEL2)

        # 3b. +2 Armor
        if UpgradeId.ZERGGROUNDARMORSLEVEL2 not in upgrades:
            if self.bot.already_pending_upgrade(UpgradeId.ZERGGROUNDARMORSLEVEL2) == 0:
                self.bot.research(UpgradeId.ZERGGROUNDARMORSLEVEL2)
                return

        # 4. Adrenal Glands (requires Hive)
        hive_ready = self.bot.structures(UnitTypeId.HIVE).ready.exists
        if hive_ready and UpgradeId.ZERGLINGATTACKSPEED not in upgrades:
            if self.bot.already_pending_upgrade(UpgradeId.ZERGLINGATTACKSPEED) == 0:
                self.bot.research(UpgradeId.ZERGLINGATTACKSPEED)

        # 5. +3 Melee
        if UpgradeId.ZERGMELEEWEAPONSLEVEL3 not in upgrades:
            if self.bot.already_pending_upgrade(UpgradeId.ZERGMELEEWEAPONSLEVEL3) == 0:
                self.bot.research(UpgradeId.ZERGMELEEWEAPONSLEVEL3)

        # 5b. +3 Armor
        if UpgradeId.ZERGGROUNDARMORSLEVEL3 not in upgrades:
            if self.bot.already_pending_upgrade(UpgradeId.ZERGGROUNDARMORSLEVEL3) == 0:
                self.bot.research(UpgradeId.ZERGGROUNDARMORSLEVEL3)

    # ------------------------------------------------------------------
    # Army production
    # ------------------------------------------------------------------

    async def _manage_army(self) -> None:
        """Produce a light army in the background while keeping economy first.

        Doctrine: drones always take priority over army.
        Only produce combat units when bases are ≥ 80% saturated.

        Army composition:
          Early  → minimum lings for defense only
          Mid    → lings + mutalisks (gas-funded)
          Late   → lings + mutalisks + ultralisks
        """
        phase     = get_phase(self.bot.time)
        zerglings = self.bot.units(UnitTypeId.ZERGLING).amount
        mutalisks = self.bot.units(UnitTypeId.MUTALISK).amount

        # --- Drone priority gate ---
        # Never train army units if drones are below 80% of base saturation.
        hatcheries = (
            self.bot.structures(UnitTypeId.HATCHERY).ready
            | self.bot.structures(UnitTypeId.LAIR).ready
            | self.bot.structures(UnitTypeId.HIVE).ready
        )
        ideal_drones = hatcheries.amount * MAX_WORKERS_PER_BASE
        if self.bot.workers.amount < ideal_drones * 0.80:
            return  # still droning — economy first

        min_lings = MIN_LINGS[phase]

        # Maintain minimum ling count for defense
        if zerglings < min_lings:
            if self.bot.can_afford(UnitTypeId.ZERGLING):
                self.bot.train(UnitTypeId.ZERGLING)
            return

        # Mutalisks once Spire is ready — mid/late only
        spire_ready = self.bot.structures(UnitTypeId.SPIRE).ready.exists
        if spire_ready and phase in ("mid", "late") and mutalisks < MAX_MUTAS:
            if self.bot.can_afford(UnitTypeId.MUTALISK):
                self.bot.train(UnitTypeId.MUTALISK)
                return

        # Ultralisks once Cavern is ready — late game finisher
        ultra_cavern_ready = self.bot.structures(UnitTypeId.ULTRALISKCAVERN).ready.exists
        if ultra_cavern_ready and phase == "late":
            if self.bot.can_afford(UnitTypeId.ULTRALISK):
                self.bot.train(UnitTypeId.ULTRALISK)
