"""
macro/zvz.py — ZvZ-specific composition: Lings/Banes early → Roach/Ravager mid/late.

Called from EconomyManager.on_step() only when enemy_race == "Zerg".

EconomyManager continues to own:
  workers, supply, gas, expansion, queens, Lair, Evo Chambers x2, InfPit, Hive.

ZvZManager owns:
  Baneling Nest, Roach Warren, all upgrades (including Metabolic Boost),
  and all army production.

Composition doctrine (priority pyramid, highest to lowest):
  Ultralisks  — late game finisher if Cavern is available
  Ravagers    — morph from idle Roaches to maintain 25% ratio
  Roaches     — bread and butter of ZvZ; always prioritized when Warren is up
  Banelings   — morph from surplus lings in all phases
  Zerglings   — filler / while Warren is building

Philosophy: infinite swarm — reach max supply and stay there.
Bank minerals + larva so the next army is ready the moment the current one falls.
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

# Defensive ling floor — ZvZ rushes come early; need more lings than generic
MIN_LINGS_ZVZ: dict[str, int] = {"early": 14, "mid": 20, "late": 28}

# Baneling targets by phase
BANE_TARGET: dict[str, int] = {"early": 4, "mid": 8, "late": 8}

# Hard cap on Roach + Ravager combined
MAX_ROACH_RAVAGER: int = 40

# Fraction of the roach/ravager army to morph into Ravagers
RAVAGER_TARGET_RATIO: float = 0.25


class ZvZManager:
    """Manages ZvZ-specific tech buildings, upgrades, and army production.

    Instantiated and called by EconomyManager whenever enemy_race is "Zerg".
    General economy (workers, expansion, queens, Lair, Hive) is untouched.

    Attributes:
        bot: Reference to the running CyberSwarm instance.
    """

    def __init__(self, bot: "CyberSwarm") -> None:
        self.bot: "CyberSwarm" = bot
        self._tech_build_times: dict[UnitTypeId, float] = {}
        # Research cooldowns: already_pending_upgrade() is unreliable for the
        # first several frames after issuing a research command — this prevents
        # issuing the same research command every tick.
        self._research_times: dict[UpgradeId, float] = {}

    # ------------------------------------------------------------------
    # Cooldown helpers (mirrors EconomyManager pattern)
    # ------------------------------------------------------------------

    def _tech_on_cooldown(self, uid: UnitTypeId, cooldown: float = 30.0) -> bool:
        return self.bot.time - self._tech_build_times.get(uid, -cooldown) < cooldown

    def _mark_tech(self, uid: UnitTypeId) -> None:
        self._tech_build_times[uid] = self.bot.time

    def _research_on_cooldown(self, uid: UpgradeId, cooldown: float = 120.0) -> bool:
        return self.bot.time - self._research_times.get(uid, -cooldown) < cooldown

    def _mark_research(self, uid: UpgradeId) -> None:
        self._research_times[uid] = self.bot.time

    # ------------------------------------------------------------------
    # Public tick
    # ------------------------------------------------------------------

    async def on_step(self) -> None:
        """ZvZ tick — only called when enemy_race == 'Zerg'."""
        await self._manage_tech()
        self._manage_upgrades()
        await self._manage_army()

    # ------------------------------------------------------------------
    # ZvZ tech buildings
    # ------------------------------------------------------------------

    async def _manage_tech(self) -> None:
        """Build ZvZ-specific tech in priority order.

        Priority:
          1. Baneling Nest  — as soon as Pool is ready (answers ling floods)
          2. Roach Warren   — as soon as Pool is ready and affordable; NO
                              metabolic gate so Roaches come at ~3.5 game min
          3. Spine Crawlers — only after Warren is ordered; static defense
                              without stealing minerals from Roach production
        """
        pool_ready = self.bot.structures(UnitTypeId.SPAWNINGPOOL).ready.exists
        if not pool_ready:
            return

        # --- 1. Baneling Nest ---
        # 120s cooldown guards against double-build while drone walks to site.
        has_bane_nest = self.bot.structures(UnitTypeId.BANELINGNEST).exists
        if not has_bane_nest:
            if not self._tech_on_cooldown(UnitTypeId.BANELINGNEST, cooldown=120.0):
                if self.bot.can_afford(UnitTypeId.BANELINGNEST):
                    await self.bot.build(
                        UnitTypeId.BANELINGNEST,
                        near=self.bot.start_location,
                    )
                    self._mark_tech(UnitTypeId.BANELINGNEST)
                    logger.info("ZvZ: Building Baneling Nest")
                    return

        # --- 2. Roach Warren ---
        # No metabolic gate — start as soon as pool is ready and we can afford
        # it.  Pushes first Roach online at ~3.5 min instead of ~5.5 min.
        has_roach_warren = self.bot.structures(UnitTypeId.ROACHWARREN).exists
        if not has_roach_warren:
            if not self._tech_on_cooldown(UnitTypeId.ROACHWARREN, cooldown=120.0):
                if self.bot.can_afford(UnitTypeId.ROACHWARREN):
                    await self.bot.build(
                        UnitTypeId.ROACHWARREN,
                        near=self.bot.start_location,
                    )
                    self._mark_tech(UnitTypeId.ROACHWARREN)
                    logger.info("ZvZ: Building Roach Warren")
                    return

        # --- 3. Spine Crawlers --- (only after Warren is in progress)
        # 2 Spine Crawlers for static defense.  Gated behind Warren so
        # minerals go to Roach production first.
        if self.bot.structures(UnitTypeId.ROACHWARREN).exists:
            spine_count = self.bot.structures(UnitTypeId.SPINECRAWLER).amount
            if spine_count < 2:
                if not self._tech_on_cooldown(UnitTypeId.SPINECRAWLER, cooldown=60.0):
                    if self.bot.can_afford(UnitTypeId.SPINECRAWLER):
                        await self.bot.build(
                            UnitTypeId.SPINECRAWLER,
                            near=self.bot.start_location,
                        )
                        self._mark_tech(UnitTypeId.SPINECRAWLER)
                        logger.info("ZvZ: Building Spine Crawler (%d/2)", spine_count + 1)
                        return

    # ------------------------------------------------------------------
    # ZvZ upgrades
    # ------------------------------------------------------------------

    def _manage_upgrades(self) -> None:
        """Research ZvZ-priority upgrades.

        Priority order:
          1. Metabolic Boost      — ling speed, always first
          2. +1 Missile Attacks   — Roach/Ravager damage
          2b. +1 Carapace          — Roach survivability (parallel evo)
          3. Glial Reconstitution — Roach speed (from Roach Warren + Lair)
          4. +2 Missile / +2 Carapace
        """
        upgrades = self.bot.state.upgrades

        # 1. Metabolic Boost — absolute first, gates everything.
        # Only issue research() — and mark the cooldown — when the pool is ready
        # AND we can afford it.  Marking the cooldown on a failed call (no pool,
        # or insufficient resources) would delay the real research by 120s.
        pool_ready = self.bot.structures(UnitTypeId.SPAWNINGPOOL).ready.exists
        if UpgradeId.ZERGLINGMOVEMENTSPEED not in upgrades:
            affordable = self.bot.minerals >= 100 and self.bot.vespene >= 100
            if pool_ready and affordable:
                if not self._research_on_cooldown(UpgradeId.ZERGLINGMOVEMENTSPEED):
                    self.bot.research(UpgradeId.ZERGLINGMOVEMENTSPEED)
                    self._mark_research(UpgradeId.ZERGLINGMOVEMENTSPEED)
                    logger.info("ZvZ: Metabolic Boost research started")
            return  # nothing else until speed lings are online

        # 2 / 2b. Ground upgrades from idle Evo Chambers.
        # Cooldowns prevent repeat calls while already_pending_upgrade() lags.
        evo_idle = self.bot.structures(UnitTypeId.EVOLUTIONCHAMBER).ready.idle
        if evo_idle:
            if UpgradeId.ZERGMISSILEWEAPONSLEVEL1 not in upgrades:
                if not self._research_on_cooldown(UpgradeId.ZERGMISSILEWEAPONSLEVEL1):
                    self.bot.research(UpgradeId.ZERGMISSILEWEAPONSLEVEL1)
                    self._mark_research(UpgradeId.ZERGMISSILEWEAPONSLEVEL1)

            if UpgradeId.ZERGGROUNDARMORSLEVEL1 not in upgrades:
                if not self._research_on_cooldown(UpgradeId.ZERGGROUNDARMORSLEVEL1):
                    self.bot.research(UpgradeId.ZERGGROUNDARMORSLEVEL1)
                    self._mark_research(UpgradeId.ZERGGROUNDARMORSLEVEL1)

            if UpgradeId.ZERGMISSILEWEAPONSLEVEL2 not in upgrades:
                if not self._research_on_cooldown(UpgradeId.ZERGMISSILEWEAPONSLEVEL2):
                    self.bot.research(UpgradeId.ZERGMISSILEWEAPONSLEVEL2)
                    self._mark_research(UpgradeId.ZERGMISSILEWEAPONSLEVEL2)

            if UpgradeId.ZERGGROUNDARMORSLEVEL2 not in upgrades:
                if not self._research_on_cooldown(UpgradeId.ZERGGROUNDARMORSLEVEL2):
                    self.bot.research(UpgradeId.ZERGGROUNDARMORSLEVEL2)
                    self._mark_research(UpgradeId.ZERGGROUNDARMORSLEVEL2)

        # 3. Glial Reconstitution — Roach Warren + Lair required
        lair_ready = (
            self.bot.structures(UnitTypeId.LAIR).ready.exists
            or self.bot.structures(UnitTypeId.HIVE).ready.exists
        )
        roach_warren_ready = self.bot.structures(UnitTypeId.ROACHWARREN).ready.exists
        if lair_ready and roach_warren_ready:
            if UpgradeId.GLIALRECONSTITUTION not in upgrades:
                if not self._research_on_cooldown(UpgradeId.GLIALRECONSTITUTION):
                    self.bot.research(UpgradeId.GLIALRECONSTITUTION)
                    self._mark_research(UpgradeId.GLIALRECONSTITUTION)
                    logger.info("ZvZ: Researching Glial Reconstitution")

    # ------------------------------------------------------------------
    # ZvZ army production
    # ------------------------------------------------------------------

    async def _manage_army(self) -> None:
        """Produce units following the ZvZ priority pyramid.

        Roaches are the bread and butter of ZvZ — always prioritized once the
        Warren is up.  Banelings morph from surplus lings in all phases.
        Ultralisks are the late-game finisher if a Cavern is available.

        Priority pyramid (highest to lowest):
          1. Minimum defensive lings  — always, no gate
          2. [drone gate / swarm mode check]
          3. Ultralisks               — late, if Cavern ready
          4. Ravagers                 — morph idle Roaches to maintain 25% ratio
          5. Roaches                  — up to MAX_ROACH_RAVAGER cap
          6. Banelings                — morph surplus lings (all phases)
          7. Zerglings                — filler / while Warren is building
        """
        phase = get_phase(self.bot.time)

        zerglings  = self.bot.units(UnitTypeId.ZERGLING).amount
        banelings  = self.bot.units(UnitTypeId.BANELING).amount
        roaches    = self.bot.units(UnitTypeId.ROACH).amount
        ravagers   = self.bot.units(UnitTypeId.RAVAGER).amount

        pool_ready         = self.bot.structures(UnitTypeId.SPAWNINGPOOL).ready.exists
        bane_nest_ready    = self.bot.structures(UnitTypeId.BANELINGNEST).ready.exists
        roach_warren_rdy   = self.bot.structures(UnitTypeId.ROACHWARREN).ready.exists
        ultra_cavern_ready = self.bot.structures(UnitTypeId.ULTRALISKCAVERN).ready.exists

        min_lings = MIN_LINGS_ZVZ[phase]

        # --- Priority 1: Minimum defensive lings (unconditional) ---
        if zerglings < min_lings and pool_ready:
            if self.bot.can_afford(UnitTypeId.ZERGLING):
                self.bot.train(UnitTypeId.ZERGLING)
            return

        # --- Drone gate ---
        # Bypassed in swarm mode: late game near max supply → fill army, not drones.
        hatcheries = (
            self.bot.structures(UnitTypeId.HATCHERY).ready
            | self.bot.structures(UnitTypeId.LAIR).ready
            | self.bot.structures(UnitTypeId.HIVE).ready
        )
        ideal_drones = hatcheries.amount * 16
        swarm_mode = phase == "late" and self.bot.supply_used >= 170
        if not swarm_mode:
            gate_pct = 0.60 if phase == "late" else 0.70
            if self.bot.workers.amount < ideal_drones * gate_pct:
                return

        # --- Priority 2: Ultralisks — late game finisher ---
        if ultra_cavern_ready and phase == "late":
            if self.bot.can_afford(UnitTypeId.ULTRALISK):
                self.bot.train(UnitTypeId.ULTRALISK)
                return

        # --- Priority 3: Ravagers — maintain 25% ratio of Roach+Ravager army ---
        total_rr = roaches + ravagers
        if roach_warren_rdy and total_rr > 0:
            if ravagers / total_rr < RAVAGER_TARGET_RATIO:
                idle_roaches = self.bot.units(UnitTypeId.ROACH).idle
                if idle_roaches and self.bot.can_afford(UnitTypeId.RAVAGER):
                    idle_roaches.first(AbilityId.MORPHTORAVAGER_RAVAGER)
                    return

        # --- Priority 4: Roaches — bread and butter of ZvZ ---
        if roach_warren_rdy and total_rr < MAX_ROACH_RAVAGER:
            if self.bot.can_afford(UnitTypeId.ROACH):
                self.bot.train(UnitTypeId.ROACH)
                return

        # --- Priority 5: Banelings — morph surplus lings (all phases) ---
        if bane_nest_ready:
            bane_target = BANE_TARGET[phase]
            spare_lings = zerglings - min_lings
            if banelings < bane_target and spare_lings >= 2:
                candidates = self.bot.units(UnitTypeId.ZERGLING).idle
                if not candidates:
                    candidates = self.bot.units(UnitTypeId.ZERGLING)
                if candidates and self.bot.can_afford(UnitTypeId.BANELING):
                    candidates.first(AbilityId.MORPHZERGLINGTOBANELING_BANELING)
                    return

        # --- Priority 6: Zerglings — filler toward max supply ---
        if pool_ready and self.bot.can_afford(UnitTypeId.ZERGLING):
            self.bot.train(UnitTypeId.ZERGLING)
