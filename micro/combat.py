"""
micro/combat.py — Combat unit micro-management.

Two behaviours every tick, in priority order:
  1. Defend  — rally army to any hatchery where enemy units are detected
               within DEFENSE_RADIUS.
  2. Attack  — attack-move toward enemy base once army value exceeds the
               phase threshold.  If the strategy Dispatcher says "rush",
               the threshold is halved so the army moves out sooner.

Army value (zergling=1, mutalisk=2, ultralisk=4) is used instead of raw
unit count so mixed compositions are handled correctly.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from bot.state import get_phase

if TYPE_CHECKING:
    from bot.bot import CyberSwarm

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tuning constants
# ---------------------------------------------------------------------------

# Minimum army value required to initiate an attack by phase.
# "rush" decision from the strategy tree halves these thresholds.
_ATTACK_THRESHOLD: dict[str, int] = {
    "early": 999,   # never self-initiate in early game
    "mid":   20,    # ≈ 20 lings  or  10 mutas  or  mixed
    "late":  20,    # same bar in late — min_lings=36 ensures we always hit it
}

# Enemy unit within this radius of a hatchery triggers full defense rally
_DEFENSE_RADIUS: float = 30.0

# Minimum game-seconds between re-issuing attack orders
# (prevents order-spam; SC2 engine already queues/cancels gracefully)
_ORDER_COOLDOWN_SECS: float = 2.0


class CombatManager:
    """Handles real-time micro for Zerg combat units.

    Attributes:
        bot:                  CyberSwarm reference.
        _defending:           Whether we're currently in defense mode.
        _last_order_time:     Game-time (seconds) of last issued orders.
    """

    def __init__(self, bot: "CyberSwarm") -> None:
        self.bot:              "CyberSwarm" = bot
        self._defending:       bool         = False
        self._last_order_time: float        = -_ORDER_COOLDOWN_SECS

    # ------------------------------------------------------------------
    # Public tick
    # ------------------------------------------------------------------

    async def on_step(self) -> None:
        """Per-frame combat tick: defend if threatened, else attack if ready."""
        if await self._defend_if_needed():
            return
        await self._attack_if_ready()

    # ------------------------------------------------------------------
    # Defence
    # ------------------------------------------------------------------

    async def _defend_if_needed(self) -> bool:
        """Rally all army units to any hatchery with nearby enemies.

        Returns:
            True if defense mode is active this frame (caller should skip attack).
        """
        hatcheries = (
            self.bot.structures(UnitTypeId.HATCHERY).ready
            | self.bot.structures(UnitTypeId.LAIR).ready
            | self.bot.structures(UnitTypeId.HIVE).ready
        )
        if not hatcheries:
            return False

        # Scan for ground threats near any base
        threat_point: Point2 | None = None
        for hatch in hatcheries:
            enemies = self.bot.enemy_units.filter(
                lambda u: not u.is_flying
            ).closer_than(_DEFENSE_RADIUS, hatch)
            if enemies:
                threat_point = hatch.position
                break

        if threat_point is None:
            self._defending = False
            return False

        if not self._defending:
            logger.info("Defense mode activated — rallying to %s", threat_point)
            self._defending = True

        # Rally on cooldown to avoid order spam — include queens for base defense
        if self.bot.time - self._last_order_time >= _ORDER_COOLDOWN_SECS:
            for unit in self._get_army(include_queens=True):
                unit.attack(threat_point)
            self._last_order_time = self.bot.time

        return True

    # ------------------------------------------------------------------
    # Attack
    # ------------------------------------------------------------------

    async def _attack_if_ready(self) -> None:
        """Send idle army toward enemy base once the army value threshold is met."""
        phase     = get_phase(self.bot.time)
        threshold = _ATTACK_THRESHOLD[phase]

        # Consult the strategy dispatcher — "rush" lowers the bar.
        # In ZvZ, skip the halving: premature attacks with 16 lings lose the
        # fight and leave the base open to a counter.
        is_zvz = getattr(self.bot, "enemy_race", "Unknown") == "Zerg"
        last_decision = getattr(self.bot._dispatcher, "_last_decision", None)
        if not is_zvz and last_decision is not None and last_decision.decision == "rush":
            threshold = max(6, threshold // 2)

        # Compute weighted army value
        army_value = (
            self.bot.units(UnitTypeId.ZERGLING).amount
            + self.bot.units(UnitTypeId.BANELING).amount
            + self.bot.units(UnitTypeId.ROACH).amount * 2
            + self.bot.units(UnitTypeId.RAVAGER).amount * 3
            + self.bot.units(UnitTypeId.MUTALISK).amount * 2
            + self.bot.units(UnitTypeId.ULTRALISK).amount * 4
        )

        if army_value < threshold:
            return

        target = self._get_attack_target()
        if target is None:
            return

        # Only re-issue on cooldown
        if self.bot.time - self._last_order_time < _ORDER_COOLDOWN_SECS:
            return

        # Only command idle units (don't interrupt units already fighting)
        idle_army = [u for u in self._get_army() if u.is_idle]
        if not idle_army:
            return

        for unit in idle_army:
            unit.attack(target)
        self._last_order_time = self.bot.time

        logger.info(
            "Attack — value=%d/%d | target=%s | units=%d",
            army_value, threshold, target, len(idle_army),
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _get_army(self, include_queens: bool = False):
        """Return all combat units as a single collection.

        Args:
            include_queens: When True, queens are included (used for base
                            defence only — queens should not leave the base).
        """
        units = (
            self.bot.units(UnitTypeId.ZERGLING)
            | self.bot.units(UnitTypeId.BANELING)
            | self.bot.units(UnitTypeId.ROACH)
            | self.bot.units(UnitTypeId.RAVAGER)
            | self.bot.units(UnitTypeId.MUTALISK)
            | self.bot.units(UnitTypeId.ULTRALISK)
        )
        if include_queens:
            units = units | self.bot.units(UnitTypeId.QUEEN)
        return units

    def _get_attack_target(self) -> Point2 | None:
        """Pick the best attack target.

        Priority:
          1. Closest visible enemy structure to own start location.
          2. Scouted enemy base location (stored by ScoutManager).
          3. Known enemy start location (always available).
        """
        if self.bot.enemy_structures:
            return self.bot.enemy_structures.closest_to(
                self.bot.start_location
            ).position

        if self.bot.enemy_base_location:
            return Point2((
                self.bot.enemy_base_location["x"],
                self.bot.enemy_base_location["y"],
            ))

        if self.bot.enemy_start_locations:
            return self.bot.enemy_start_locations[0]

        return None
