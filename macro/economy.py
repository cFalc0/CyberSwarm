"""
macro/economy.py — Ongoing economy, tech, upgrade, and army management.

Runs every game step after the opener completes.  Implements the Zerg
economic doctrine:
  1. Worker saturation across all bases (with automatic redistribution)
  2. Supply management (Overlords)
  3. Gas extraction
  4. Tech progression: Metabolic Boost -> Lair -> +1/+1 -> Spire -> Hive
                       -> +2/+2 -> Adrenal -> +3/+3 -> air upgrades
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
OVERLORD_BUFFER:           int = 10  # build Overlord when supply_left ≤ this
# Mineral floor reserved for opener build steps while opener is still active.
# Prevents drone training from starving Pool (200) / Hatchery (300) production.
OPENER_MINERAL_FLOOR:      int = 200

# Minimum lings to keep for base defense by phase
MIN_LINGS: dict[str, int] = {"early": 6, "mid": 20, "late": 36}

# Maximum mutas to produce (gas-intensive — cap to keep drones funded)
MAX_MUTAS: int = 24

# Maximum queens to train (1 per base up to this cap; 8 covers 8 bases)
MAX_QUEENS: int = 8

# Minimum queens to always maintain for defense, regardless of base count.
# 4 = 2 injectors (main + natural) + 2 dedicated defense/creep queens.
MIN_QUEENS_DEFENSE: int = 4


class EconomyManager:
    """Manages worker production, supply, gas, tech, upgrades, and light army.

    Attributes:
        bot: Reference to the running CyberSwarm instance.
    """

    def __init__(self, bot: "CyberSwarm") -> None:
        self.bot:                "CyberSwarm" = bot
        # Per-type cooldowns: track last time a build order was issued.
        # already_pending() for structures is unreliable in burnysc2 —
        # it doesn't detect the drone while it's walking to the build site.
        self._last_extractor_time:  float = -20.0
        self._last_hatchery_time:   float = -60.0
        self._last_queen_time:      float = -30.0
        self._last_distribute_time: float = 0.0
        self._tech_build_times:     dict[UnitTypeId, float] = {}
        self._research_times:       dict[UpgradeId, float]  = {}

    # ------------------------------------------------------------------
    # Cooldown helpers
    # ------------------------------------------------------------------

    def _tech_on_cooldown(self, uid: UnitTypeId, cooldown: float = 30.0) -> bool:
        """Return True if a build order for uid was issued within the last
        ``cooldown`` seconds (prevents duplicate structures)."""
        return self.bot.time - self._tech_build_times.get(uid, -cooldown) < cooldown

    def _mark_tech_ordered(self, uid: UnitTypeId) -> None:
        self._tech_build_times[uid] = self.bot.time

    def _research_on_cooldown(self, uid: UpgradeId, cooldown: float = 120.0) -> bool:
        """Return True if a research command for uid was issued within ``cooldown`` seconds."""
        return self.bot.time - self._research_times.get(uid, -cooldown) < cooldown

    def _mark_research(self, uid: UpgradeId) -> None:
        self._research_times[uid] = self.bot.time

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

        # ZvZ: upgrades and army are handled by ZvZManager (see bot.py).
        # Generic upgrades and army only run in non-ZvZ matchups.
        if getattr(self.bot, "enemy_race", "Unknown") != "Zerg":
            self._manage_upgrades()
            await self._manage_army()

    # ------------------------------------------------------------------
    # Supply
    # ------------------------------------------------------------------

    async def _manage_supply(self) -> None:
        """Build Overlords proactively to avoid supply blocks.

        Allows up to 2 overlords in flight simultaneously when supply is
        critically low (supply_left ≤ 2) — necessary because queen inject
        can consume 4+ supply in a single burst, faster than one overlord
        can replenish.
        """
        if self.bot.supply_cap >= 200:
            return
        supply_left = self.bot.supply_cap - self.bot.supply_used
        if supply_left <= OVERLORD_BUFFER:
            pending = self.bot.already_pending(UnitTypeId.OVERLORD)
            if pending >= 3:
                return  # 3 in flight is enough for any burst
            if pending >= 2 and supply_left > 2:
                return  # 2 pending is fine unless critically blocked
            if pending >= 1 and supply_left > 4:
                return  # 1 pending ok when supply isn't too tight
            if self.bot.can_afford(UnitTypeId.OVERLORD):
                self.bot.train(UnitTypeId.OVERLORD)

    # ------------------------------------------------------------------
    # Workers
    # ------------------------------------------------------------------

    async def _manage_workers(self) -> None:
        """Produce drones up to ideal saturation across all bases, and
        redistribute existing drones from depleted/saturated bases to
        bases that need more workers.

        Doctrine: drone until 3 bases are saturated; never sacrifice all
        supply to army — always leave room for drones.

        While the opener is still active, hold off training drones when
        minerals are below OPENER_MINERAL_FLOOR.  This ensures expensive
        opener steps (Spawning Pool=200, Hatchery=300) are never starved
        by continuous drone spending.
        """
        # Redistribute workers every 5 game-seconds.  This moves drones
        # from over-saturated or depleted bases to under-saturated ones,
        # preventing the common failure mode of 30+ drones piled at a mined-
        # out main while new expansions sit empty.
        if self.bot.time - self._last_distribute_time >= 5.0:
            await self.bot.distribute_workers()
            self._last_distribute_time = self.bot.time

        if not self.bot._opener.done and self.bot.minerals < OPENER_MINERAL_FLOOR:
            return

        # Swarm mode: late game near max supply — stop droning, fill army instead.
        # Philosophy: reach 200 supply of army, bank resources for immediate replenishment.
        if get_phase(self.bot.time) == "late" and self.bot.supply_used >= 170:
            return

        # After opener, reserve minerals for Metabolic Boost if it hasn't started.
        # Without this, worker training continuously drains minerals to 0 and the
        # research (100 min + 100 gas) can never accumulate enough to fire.
        metabolic_started = (
            UpgradeId.ZERGLINGMOVEMENTSPEED in self.bot.state.upgrades
            or self.bot.already_pending_upgrade(UpgradeId.ZERGLINGMOVEMENTSPEED) > 0
        )
        if not metabolic_started and self.bot.vespene >= 100 and self.bot.minerals < 150:
            return  # save minerals for the 100-min research cost

        # Reserve minerals + gas for Hive morph (200+200) when InfPit is ready
        # but Hive hasn't started yet.  Without this, muta/ling/drone spending
        # drains resources every tick and the Hive command silently fails.
        inf_pit_ready = self.bot.structures(UnitTypeId.INFESTATIONPIT).ready.exists
        hive_exists   = self.bot.structures(UnitTypeId.HIVE).exists
        lair_exists   = self.bot.structures(UnitTypeId.LAIR).exists
        if inf_pit_ready and not hive_exists and lair_exists:
            if self.bot.vespene >= 200 and self.bot.minerals < 250:
                return  # hold back drones so Hive can be afforded

        # Reserve minerals for Mutalisks when Spire is ready and gas is available.
        # Without this reservation, ling/drone training drains minerals to 0 every tick,
        # and mutas (100 min + 100 gas) can never be afforded — causing gas to float to
        # thousands while the army stays as slow lings.
        phase = get_phase(self.bot.time)
        spire_ready = self.bot.structures(UnitTypeId.SPIRE).ready.exists
        mutas_total = (
            self.bot.units(UnitTypeId.MUTALISK).amount
            + self.bot.already_pending(UnitTypeId.MUTALISK)
        )
        if (spire_ready and phase in ("mid", "late")
                and mutas_total < MAX_MUTAS
                and self.bot.vespene >= 100
                and self.bot.minerals < 150):
            return  # save minerals for muta production (100 min + 100 gas)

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
        """Build new hatcheries based on saturation, Artosis doctrine, and
        mineral-float.

        Triggers:
          1. Saturation    — drones >= 70% of current ideal capacity.
          2. Artosis       — we have <= enemy base count (always want +1).
          3. Mineral float — >500 minerals banked with room to expand.

        Caps by phase: early=2, mid=4, late=8 (hard ceiling).
        Does not build if a hatchery is already pending (includes morphing).
        """
        phase = get_phase(self.bot.time)
        max_bases = {"early": 2, "mid": 4, "late": 8}[phase]

        hatcheries = (
            self.bot.structures(UnitTypeId.HATCHERY)
            | self.bot.structures(UnitTypeId.LAIR)
            | self.bot.structures(UnitTypeId.HIVE)
        )
        base_count = hatcheries.amount

        if base_count >= max_bases:
            return

        # Avoid queuing a second hatchery while one is already being built.
        # already_pending(HATCHERY) is unreliable while the drone is walking to
        # the build site, so use a timestamp cooldown as a fallback.
        # In late game the cooldown is halved — income is high enough to chain
        # expansions faster without over-committing.
        if self.bot.already_pending(UnitTypeId.HATCHERY):
            return
        hatch_cooldown = 30.0 if phase == "late" else 60.0
        if self.bot.time - self._last_hatchery_time < hatch_cooldown:
            return

        # Trigger 1: saturation (lowered from 85% to 70% — matches drone gate)
        ideal_drones = base_count * MAX_WORKERS_PER_BASE
        saturated = ideal_drones > 0 and self.bot.workers.amount >= ideal_drones * 0.70

        # Trigger 2: Artosis +1 doctrine
        enemy_bases  = getattr(self.bot, "enemy_expansion_count", 1)
        need_artosis = base_count <= enemy_bases

        # Trigger 3: mineral float — don't bank >500 minerals when we can expand.
        # Only applies when we have at least 2 stable bases (not a crisis rebuild).
        mineral_float = self.bot.minerals > 500 and base_count >= 2 and base_count < max_bases

        if not (saturated or need_artosis or mineral_float):
            return

        if not self.bot.can_afford(UnitTypeId.HATCHERY):
            return

        location = await self.bot.get_next_expansion()
        if location is None:
            logger.warning("No expansion location found — skipping expand")
            return

        await self.bot.build(UnitTypeId.HATCHERY, near=location)
        self._last_hatchery_time = self.bot.time
        pct = int(self.bot.workers.amount / ideal_drones * 100) if ideal_drones else 0
        logger.info(
            "Expanding to %s | base_count=%d->%d | sat=%d%% | enemy_bases=%d",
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

        # Always maintain at least MIN_QUEENS_DEFENSE (4) for defense and
        # creep spread, then scale 1-per-base beyond that.
        target_queens = min(max(MIN_QUEENS_DEFENSE, base_count), MAX_QUEENS)
        if queens_total >= target_queens:
            return

        if not self.bot.can_afford(UnitTypeId.QUEEN):
            return

        # already_pending(QUEEN) is unreliable — the pending count lags by
        # several frames while the hatchery starts training.  Without a cooldown
        # the bot fires multiple train() calls in the same "window" and produces
        # 3-4 queens simultaneously for a 2-base setup.  40 s is slightly longer
        # than the queen hatch time (~36 game-seconds), so by the time the
        # cooldown expires the previous queen will be visible as an existing unit.
        _QUEEN_COOLDOWN = 40.0
        if self.bot.time - self._last_queen_time < _QUEEN_COOLDOWN:
            return

        # Train from the hatchery with the most available energy
        hatch = max(hatcheries, key=lambda h: h.energy)
        hatch.train(UnitTypeId.QUEEN)
        self._last_queen_time = self.bot.time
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
        # When Spire exists (or is building), ramp gas aggressively so
        # Mutalisks are never gas-starved at transition.
        spire_exists = (
            self.bot.structures(UnitTypeId.SPIRE).exists
            or self.bot.structures(UnitTypeId.GREATERSPIRE).exists
        )
        if spire_exists:
            max_extractors = {"early": 4, "mid": 4, "late": 999}[phase]
        else:
            max_extractors = {"early": 1, "mid": 2, "late": 999}[phase]

        # Count built + pending extractors (drone may be walking to geyser but
        # the structure hasn't appeared in gas_buildings yet)
        current_count = self.bot.gas_buildings.amount + self.bot.already_pending(UnitTypeId.EXTRACTOR)

        # Cooldown prevents spam while a drone is walking to the geyser —
        # already_pending(EXTRACTOR) is unreliable before the foundation appears.
        if current_count < max_extractors:
            _EXTRACTOR_COOLDOWN = 30.0  # seconds; covers drone walk + build start
            if self.bot.time - self._last_extractor_time >= _EXTRACTOR_COOLDOWN:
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
                            self._last_extractor_time = self.bot.time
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
        if not has_lair_or_hive and metabolic_done and base_count >= 2:
            # 120s cooldown: burnysc2 may not include a morphing Lair in
            # structures(LAIR) immediately, so the .exists check is unreliable
            # for the first ~1 observation after the morph command is issued.
            if not self._tech_on_cooldown(UnitTypeId.LAIR, cooldown=120.0):
                if self.bot.can_afford(UnitTypeId.LAIR):
                    hatch = self.bot.structures(UnitTypeId.HATCHERY).ready
                    if hatch:
                        # Always morph the main-base hatchery, not the natural
                        main_hatch = hatch.closest_to(self.bot.start_location)
                        main_hatch(AbilityId.UPGRADETOLAIR_LAIR)
                        self._mark_tech_ordered(UnitTypeId.LAIR)
                        logger.info("Morphing Hatchery -> Lair (main base)")
                        return

        # --- Evolution Chambers (×2 for parallel +1/+1) ---
        # Use cooldown instead of already_pending — burnysc2 doesn't reliably
        # detect a drone walking to a build site.
        evo_count  = self.bot.structures(UnitTypeId.EVOLUTIONCHAMBER).amount
        lair_exists = self.bot.structures(UnitTypeId.LAIR).exists or self.bot.structures(UnitTypeId.HIVE).exists
        if lair_exists and evo_count < 2 and not self._tech_on_cooldown(UnitTypeId.EVOLUTIONCHAMBER):
            if self.bot.can_afford(UnitTypeId.EVOLUTIONCHAMBER):
                await self.bot.build(
                    UnitTypeId.EVOLUTIONCHAMBER,
                    near=self.bot.start_location,
                )
                self._mark_tech_ordered(UnitTypeId.EVOLUTIONCHAMBER)
                logger.info("Building Evolution Chamber (%d/2)", evo_count + 1)
                return

        # --- Spire (skipped in ZvZ — Roach/Ravager replaces Muta tech) ---
        has_spire = (
            self.bot.structures(UnitTypeId.SPIRE).exists
            or self.bot.structures(UnitTypeId.GREATERSPIRE).exists
        )
        lair_ready = (
            self.bot.structures(UnitTypeId.LAIR).ready.exists
            or self.bot.structures(UnitTypeId.HIVE).ready.exists
        )
        is_zvz = getattr(self.bot, "enemy_race", "Unknown") == "Zerg"
        if lair_ready and not has_spire and not is_zvz and not self._tech_on_cooldown(UnitTypeId.SPIRE):
            if self.bot.can_afford(UnitTypeId.SPIRE):
                await self.bot.build(UnitTypeId.SPIRE, near=self.bot.start_location)
                self._mark_tech_ordered(UnitTypeId.SPIRE)
                logger.info("Building Spire for Mutalisk transition")
                return

        # --- Infestation Pit (Hive prerequisite) ---
        # Gate lowered from 4 to 3 bases: InfPit can start while expanding to
        # 4th base, rather than waiting until the 4th is already complete.
        has_inf_pit = self.bot.structures(UnitTypeId.INFESTATIONPIT).exists
        if lair_ready and not has_inf_pit and base_count >= 3:
            if not self._tech_on_cooldown(UnitTypeId.INFESTATIONPIT, cooldown=180.0):
                if self.bot.can_afford(UnitTypeId.INFESTATIONPIT):
                    await self.bot.build(
                        UnitTypeId.INFESTATIONPIT,
                        near=self.bot.start_location,
                    )
                    self._mark_tech_ordered(UnitTypeId.INFESTATIONPIT)
                    logger.info("Building Infestation Pit for Hive transition")
                    return

        # --- Hive ---
        # Removed melee1_done gate — upgrades are nice but should not block
        # the Hive morph.  Hive fires as soon as InfPit is complete and we can
        # afford it.  120s cooldown guards against the morphing-unit detection
        # lag same as Lair.
        has_hive = self.bot.structures(UnitTypeId.HIVE).exists
        inf_pit_ready = self.bot.structures(UnitTypeId.INFESTATIONPIT).ready.exists
        if inf_pit_ready and not has_hive:
            if not self._tech_on_cooldown(UnitTypeId.HIVE, cooldown=120.0):
                if self.bot.can_afford(UnitTypeId.HIVE):
                    lair = self.bot.structures(UnitTypeId.LAIR).ready
                    if lair:
                        lair.first(AbilityId.UPGRADETOHIVE_HIVE)
                        self._mark_tech_ordered(UnitTypeId.HIVE)
                        logger.info("Morphing Lair -> Hive")
                        return

        # --- Ultralisk Cavern ---
        hive_ready  = self.bot.structures(UnitTypeId.HIVE).ready.exists
        has_ultra_c = self.bot.structures(UnitTypeId.ULTRALISKCAVERN).exists
        if hive_ready and not has_ultra_c and not self._tech_on_cooldown(UnitTypeId.ULTRALISKCAVERN):
            if self.bot.can_afford(UnitTypeId.ULTRALISKCAVERN):
                await self.bot.build(
                    UnitTypeId.ULTRALISKCAVERN,
                    near=self.bot.start_location,
                )
                self._mark_tech_ordered(UnitTypeId.ULTRALISKCAVERN)
                logger.info("Building Ultralisk Cavern")

    # ------------------------------------------------------------------
    # Upgrades
    # ------------------------------------------------------------------

    def _manage_upgrades(self) -> None:
        """Research upgrades in doctrine priority order.

        Ground upgrades (Evo Chamber):
          1. Metabolic Boost  (first gas ever spent)
          2. +1 Melee + +1 Armor simultaneously
          3. +2 Melee + +2 Armor
          4. Adrenal Glands (Hive)
          5. +3 Melee + +3 Armor

        Air upgrades (Spire / Greater Spire):
          6. +1 Flyer Attack + +1 Flyer Armor (parallel if two spires)
        """
        upgrades = self.bot.state.upgrades

        # 1. Metabolic Boost — absolute first priority once pool + gas ready.
        # Cooldown prevents spamming research() when already_pending_upgrade() lags.
        if UpgradeId.ZERGLINGMOVEMENTSPEED not in upgrades:
            pool_ready = self.bot.structures(UnitTypeId.SPAWNINGPOOL).ready.exists
            affordable = self.bot.minerals >= 100 and self.bot.vespene >= 100
            if pool_ready and affordable:
                if not self._research_on_cooldown(UpgradeId.ZERGLINGMOVEMENTSPEED):
                    self.bot.research(UpgradeId.ZERGLINGMOVEMENTSPEED)
                    self._mark_research(UpgradeId.ZERGLINGMOVEMENTSPEED)
                    logger.info(
                        "Metabolic Boost research started (%.0fs | min=%d gas=%d)",
                        self.bot.time, self.bot.minerals, self.bot.vespene,
                    )
            return

        # Ground upgrades — require idle Evo Chamber.
        # Cooldowns ensure each level chains immediately once the previous finishes,
        # even when already_pending_upgrade() lags by several frames.
        evo_chambers = self.bot.structures(UnitTypeId.EVOLUTIONCHAMBER).ready.idle
        if evo_chambers:
            # 2. +1 Melee
            if UpgradeId.ZERGMELEEWEAPONSLEVEL1 not in upgrades:
                if not self._research_on_cooldown(UpgradeId.ZERGMELEEWEAPONSLEVEL1):
                    self.bot.research(UpgradeId.ZERGMELEEWEAPONSLEVEL1)
                    self._mark_research(UpgradeId.ZERGMELEEWEAPONSLEVEL1)

            # 2b. +1 Armor (parallel if 2nd evo chamber available)
            if UpgradeId.ZERGGROUNDARMORSLEVEL1 not in upgrades:
                if not self._research_on_cooldown(UpgradeId.ZERGGROUNDARMORSLEVEL1):
                    self.bot.research(UpgradeId.ZERGGROUNDARMORSLEVEL1)
                    self._mark_research(UpgradeId.ZERGGROUNDARMORSLEVEL1)

            # 3. +2 Melee (chains immediately after +1 finishes)
            if UpgradeId.ZERGMELEEWEAPONSLEVEL2 not in upgrades:
                if not self._research_on_cooldown(UpgradeId.ZERGMELEEWEAPONSLEVEL2):
                    self.bot.research(UpgradeId.ZERGMELEEWEAPONSLEVEL2)
                    self._mark_research(UpgradeId.ZERGMELEEWEAPONSLEVEL2)

            # 3b. +2 Armor
            if UpgradeId.ZERGGROUNDARMORSLEVEL2 not in upgrades:
                if not self._research_on_cooldown(UpgradeId.ZERGGROUNDARMORSLEVEL2):
                    self.bot.research(UpgradeId.ZERGGROUNDARMORSLEVEL2)
                    self._mark_research(UpgradeId.ZERGGROUNDARMORSLEVEL2)

            # 4. Adrenal Glands (requires Hive)
            hive_ready = self.bot.structures(UnitTypeId.HIVE).ready.exists
            if hive_ready and UpgradeId.ZERGLINGATTACKSPEED not in upgrades:
                if not self._research_on_cooldown(UpgradeId.ZERGLINGATTACKSPEED):
                    self.bot.research(UpgradeId.ZERGLINGATTACKSPEED)
                    self._mark_research(UpgradeId.ZERGLINGATTACKSPEED)

            # 5. +3 Melee
            if UpgradeId.ZERGMELEEWEAPONSLEVEL3 not in upgrades:
                if not self._research_on_cooldown(UpgradeId.ZERGMELEEWEAPONSLEVEL3):
                    self.bot.research(UpgradeId.ZERGMELEEWEAPONSLEVEL3)
                    self._mark_research(UpgradeId.ZERGMELEEWEAPONSLEVEL3)

            # 5b. +3 Armor
            if UpgradeId.ZERGGROUNDARMORSLEVEL3 not in upgrades:
                if not self._research_on_cooldown(UpgradeId.ZERGGROUNDARMORSLEVEL3):
                    self.bot.research(UpgradeId.ZERGGROUNDARMORSLEVEL3)
                    self._mark_research(UpgradeId.ZERGGROUNDARMORSLEVEL3)

        # Air upgrades — researched from idle Spire or Greater Spire.
        # Sequential order: Carapace 1 → Weapons 1 → Carapace 2 → Weapons 2.
        # Carapace first (survivability) then Weapons (damage), up to level 2.
        spire_idle = (
            self.bot.structures(UnitTypeId.SPIRE).ready.idle
            | self.bot.structures(UnitTypeId.GREATERSPIRE).ready.idle
        )
        if spire_idle:
            if UpgradeId.ZERGFLYERARMORSLEVEL1 not in upgrades:
                if not self._research_on_cooldown(UpgradeId.ZERGFLYERARMORSLEVEL1):
                    self.bot.research(UpgradeId.ZERGFLYERARMORSLEVEL1)
                    self._mark_research(UpgradeId.ZERGFLYERARMORSLEVEL1)
            elif UpgradeId.ZERGFLYERWEAPONSLEVEL1 not in upgrades:
                if not self._research_on_cooldown(UpgradeId.ZERGFLYERWEAPONSLEVEL1):
                    self.bot.research(UpgradeId.ZERGFLYERWEAPONSLEVEL1)
                    self._mark_research(UpgradeId.ZERGFLYERWEAPONSLEVEL1)
            elif UpgradeId.ZERGFLYERARMORSLEVEL2 not in upgrades:
                if not self._research_on_cooldown(UpgradeId.ZERGFLYERARMORSLEVEL2):
                    self.bot.research(UpgradeId.ZERGFLYERARMORSLEVEL2)
                    self._mark_research(UpgradeId.ZERGFLYERARMORSLEVEL2)
            elif UpgradeId.ZERGFLYERWEAPONSLEVEL2 not in upgrades:
                if not self._research_on_cooldown(UpgradeId.ZERGFLYERWEAPONSLEVEL2):
                    self.bot.research(UpgradeId.ZERGFLYERWEAPONSLEVEL2)
                    self._mark_research(UpgradeId.ZERGFLYERWEAPONSLEVEL2)

    # ------------------------------------------------------------------
    # Army production
    # ------------------------------------------------------------------

    async def _manage_army(self) -> None:
        """Produce army following a priority pyramid, economy first.

        Minimum defensive lings are trained UNCONDITIONALLY.
        Beyond that, production waits for 70% drone saturation (60% in late).
        In swarm mode (late, supply >= 170) the drone gate is bypassed —
        the goal is to fill to 200 supply and stay there.

        Priority pyramid (highest to lowest):
          1. Minimum defensive lings  — always, no gate
          2. [drone gate / swarm mode check]
          3. Ultralisks               — late, if Cavern ready
          4. Mutalisks                — mid/late, if Spire ready, up to cap
          5. Zerglings                — filler to max supply
        """
        phase     = get_phase(self.bot.time)
        zerglings = self.bot.units(UnitTypeId.ZERGLING).amount
        mutalisks = self.bot.units(UnitTypeId.MUTALISK).amount
        pool_ready  = self.bot.structures(UnitTypeId.SPAWNINGPOOL).ready.exists
        spire_ready = self.bot.structures(UnitTypeId.SPIRE).ready.exists
        ultra_cavern_ready = self.bot.structures(UnitTypeId.ULTRALISKCAVERN).ready.exists

        # --- Priority 1: Minimum defensive lings (unconditional) ---
        min_lings = MIN_LINGS[phase]
        if zerglings < min_lings:
            if pool_ready and self.bot.can_afford(UnitTypeId.ZERGLING):
                self.bot.train(UnitTypeId.ZERGLING)
            return

        # --- Drone gate ---
        # Bypassed in swarm mode: late game near max supply → fill army, not drones.
        swarm_mode = phase == "late" and self.bot.supply_used >= 170
        if not swarm_mode:
            hatcheries = (
                self.bot.structures(UnitTypeId.HATCHERY).ready
                | self.bot.structures(UnitTypeId.LAIR).ready
                | self.bot.structures(UnitTypeId.HIVE).ready
            )
            ideal_drones = hatcheries.amount * MAX_WORKERS_PER_BASE
            gate_pct = 0.60 if phase == "late" else 0.70
            if self.bot.workers.amount < ideal_drones * gate_pct:
                return

        # --- Priority 2: Ultralisks — highest tier, late only ---
        if ultra_cavern_ready and phase == "late":
            if self.bot.can_afford(UnitTypeId.ULTRALISK):
                self.bot.train(UnitTypeId.ULTRALISK)
                return

        # --- Priority 3: Mutalisks — mid/late, up to cap ---
        if spire_ready and phase in ("mid", "late") and mutalisks < MAX_MUTAS:
            if self.bot.can_afford(UnitTypeId.MUTALISK):
                self.bot.train(UnitTypeId.MUTALISK)
                return

        # --- Priority 4: Zerglings — filler toward max supply ---
        if pool_ready and self.bot.can_afford(UnitTypeId.ZERGLING):
            self.bot.train(UnitTypeId.ZERGLING)
