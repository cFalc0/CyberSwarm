"""
bot/scout.py — Scouting management: Overlord routes + drone ground scout.

Overlord routing (Zerg doctrine):
  OL1 -> own natural first (detect cannon/proxy rushes) -> enemy natural
  OL2 -> enemy third base / back of enemy main (tech + army scouting)

Drone scout dispatched post-Spawning Pool to identify enemy race.

Enemy expansion count is tracked here and written to bot.enemy_expansion_count
so the strategy tree can apply the «+1 base vs enemy» expansion rule.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2
from sc2.unit import Unit

if TYPE_CHECKING:
    from bot.bot import CyberSwarm

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Unit-type sets for race identification and expansion detection
# ---------------------------------------------------------------------------

_EXPANSION_STRUCTURES: frozenset[UnitTypeId] = frozenset({
    UnitTypeId.HATCHERY, UnitTypeId.LAIR, UnitTypeId.HIVE,
    UnitTypeId.COMMANDCENTER, UnitTypeId.ORBITALCOMMAND,
    UnitTypeId.PLANETARYFORTRESS, UnitTypeId.NEXUS,
})

_TERRAN_MARKERS: frozenset[UnitTypeId] = frozenset({
    UnitTypeId.SUPPLYDEPOT, UnitTypeId.BARRACKS,
    UnitTypeId.COMMANDCENTER, UnitTypeId.REFINERY, UnitTypeId.ORBITALCOMMAND,
})
_ZERG_MARKERS: frozenset[UnitTypeId] = frozenset({
    UnitTypeId.SPAWNINGPOOL, UnitTypeId.HATCHERY, UnitTypeId.EXTRACTOR,
})
_PROTOSS_MARKERS: frozenset[UnitTypeId] = frozenset({
    UnitTypeId.PYLON, UnitTypeId.GATEWAY,
    UnitTypeId.NEXUS, UnitTypeId.ASSIMILATOR,
})


class ScoutManager:
    """Manages all scouting: Overlord waypoints and drone ground scout.

    Attributes:
        bot:                      CyberSwarm reference.
        scout_tag:                Drone scout unit tag (None if unassigned).
        drone_scouting:           Whether drone scout mission is active.
        drone_done:               Whether drone scout has finished.
        _ol_routes_set:           Whether OL waypoints have been issued.
        _ol1_reached_natural:     Whether OL1 has reached own natural.
        _enemy_expansions_seen:   Set of position keys for confirmed enemy expansions.
        _own_natural:             Cached own-natural position.
        _enemy_natural:           Cached enemy-natural position.
        _enemy_third:             Cached enemy-third position.
    """

    def __init__(self, bot: "CyberSwarm") -> None:
        self.bot:                    "CyberSwarm"  = bot
        self.scout_tag:              int | None    = None
        self.drone_scouting:         bool          = False
        self.drone_done:             bool          = False
        # OL1 routing state
        self._ol1_route_set:         bool          = False
        self._ol1_reached_natural:   bool          = False
        # OL2 routing state
        self._ol2_route_set:         bool          = False
        self._ol2_reached_own_third: bool          = False
        # Expansion positions
        self._enemy_expansions_seen: set[str]      = set()
        self._own_natural:           Point2 | None = None
        self._own_third:             Point2 | None = None
        self._enemy_natural:         Point2 | None = None
        self._enemy_third:           Point2 | None = None

    # ------------------------------------------------------------------
    # Public tick
    # ------------------------------------------------------------------

    async def on_step(self) -> None:
        """Tick: update OL routes, spread overlords, track enemy expansions, run drone scout."""
        self._cache_expansion_positions()
        self._detect_enemy_race()
        await self._route_overlords()
        self._spread_extra_overlords()
        self._update_enemy_expansion_count()
        self._check_enemy_rush()

        spawning_pool_ready = self.bot.structures(UnitTypeId.SPAWNINGPOOL).ready.exists
        if not self.drone_done and spawning_pool_ready:
            if not self.drone_scouting:
                await self._assign_drone_scout()
            else:
                await self._execute_drone_scout()

    # ------------------------------------------------------------------
    # Expansion position caching
    # ------------------------------------------------------------------

    def _cache_expansion_positions(self) -> None:
        """Compute and cache natural/third positions once on first call."""
        if self._own_natural is not None:
            return
        if not self.bot.expansion_locations:
            logger.debug("expansion_locations not yet available — deferring OL routes")
            return

        all_locs = list(self.bot.expansion_locations.keys())
        own_sorted    = sorted(all_locs, key=lambda p: p.distance_to(self.bot.start_location))
        enemy_sorted  = sorted(all_locs, key=lambda p: p.distance_to(self.bot.enemy_start_locations[0]))

        self._own_natural   = own_sorted[1]   if len(own_sorted)   > 1 else None
        self._own_third     = own_sorted[2]   if len(own_sorted)   > 2 else None
        self._enemy_natural = enemy_sorted[1]  if len(enemy_sorted) > 1 else None
        self._enemy_third   = enemy_sorted[2]  if len(enemy_sorted) > 2 else None

        logger.info(
            "Expansion positions cached | own_nat=%s | own_3rd=%s | enemy_nat=%s | enemy_3rd=%s",
            self._own_natural, self._own_third, self._enemy_natural, self._enemy_third,
        )

    # ------------------------------------------------------------------
    # Overlord routing
    # ------------------------------------------------------------------

    def _safe_ol_pos(self, expansion: Point2, danger: Point2, offset: float = 5.0) -> Point2:
        """Return a vision position near ``expansion`` that is offset away from ``danger``.

        Overlords parked directly on an enemy expansion are easy targets for
        queens patrolling the ramp.  Pushing the OL ``offset`` tiles in the
        direction away from the enemy main keeps it within scouting range while
        staying outside the typical queen patrol path.

        Args:
            expansion: Target expansion position to watch.
            danger:    The reference "dangerous" point (usually enemy start).
            offset:    How many tiles to step away from ``danger`` (default 5).

        Returns:
            A Point2 close to ``expansion`` but offset away from ``danger``.
        """
        dx = expansion.x - danger.x
        dy = expansion.y - danger.y
        dist = (dx * dx + dy * dy) ** 0.5
        if dist < 0.1:
            return expansion
        return Point2((
            expansion.x + (dx / dist) * offset,
            expansion.y + (dy / dist) * offset,
        ))

    async def _route_overlords(self) -> None:
        """Issue and update Overlord waypoints according to Zerg doctrine.

        OL1: own natural → enemy natural (cannon-rush check + expansion timing).
        OL2: own third   → enemy third   (tech scouting + forward vision).

        OL1 is dispatched as soon as expansion positions are cached — no need
        to wait for OL2.  OL2 is dispatched once it spawns.  Each receives a
        follow-up order when it arrives at its first waypoint.

        At enemy destinations OLs are parked at a safe offset position away
        from the enemy main so queens don't immediately chase them down.
        """
        if self._own_natural is None:
            return

        overlords = self.bot.units(UnitTypeId.OVERLORD).sorted(lambda u: u.tag)
        if not overlords:
            return

        enemy_start = self.bot.enemy_start_locations[0]

        # --- OL1: own natural → enemy natural (safe offset) ---
        ol1 = overlords[0]
        if not self._ol1_route_set:
            ol1.move(self._own_natural)
            self._ol1_route_set = True
            logger.info("OL1 -> own natural %s", self._own_natural)
        elif not self._ol1_reached_natural:
            if ol1.distance_to(self._own_natural) < 6:
                self._ol1_reached_natural = True
                if self._enemy_natural:
                    dest = self._safe_ol_pos(self._enemy_natural, enemy_start)
                    ol1.move(dest)
                    logger.info("OL1 at own natural -> enemy natural (safe pos %s)", dest)

        # --- OL2: own third → enemy third (safe offset) ---
        if len(overlords) < 2:
            return
        ol2 = overlords[1]
        if not self._ol2_route_set:
            target = self._own_third or self._enemy_third or enemy_start
            ol2.move(target)
            self._ol2_route_set = True
            logger.info("OL2 -> own third %s", target)
        elif self._own_third and not self._ol2_reached_own_third:
            if ol2.distance_to(self._own_third) < 6:
                self._ol2_reached_own_third = True
                raw_dest = self._enemy_third or enemy_start
                dest = self._safe_ol_pos(raw_dest, enemy_start)
                ol2.move(dest)
                logger.info("OL2 at own third -> enemy third (safe pos %s)", dest)

    # ------------------------------------------------------------------
    # Overlord spreading (OL3+)
    # ------------------------------------------------------------------

    def _spread_extra_overlords(self) -> None:
        """Assign overlords #3+ to expansion locations for map vision.

        Doctrine:
          OL1 -> own natural -> enemy natural        (handled by _route_overlords)
          OL2 -> enemy third / back of main         (handled by _route_overlords)
          OL3+ -> our own expansions in order, then map watch positions

        This gives drop detection on every base and creep-highway coverage.
        Only moves idle overlords to avoid interrupting OL1/OL2 routes.
        """
        if self._own_natural is None:
            return

        all_locs = list(self.bot.expansion_locations.keys())
        # Sort by distance from own start: main, natural, third, fourth…
        own_side = sorted(all_locs, key=lambda p: p.distance_to(self.bot.start_location))

        # Positions for OL3+ (skip index 0 = main base, assign from natural onward)
        # OL1 covers enemy natural, OL2 covers enemy third — so OL3+ cover our side
        watch_positions = own_side  # includes main, natural, third, fourth…

        overlords = self.bot.units(UnitTypeId.OVERLORD).sorted(lambda u: u.tag)

        # The first 2 overlords are handled by _route_overlords
        extra_overlords = list(overlords)[2:]

        for i, ol in enumerate(extra_overlords):
            # Only touch overlords that are idle (sitting still)
            if not ol.is_idle:
                continue
            if i < len(watch_positions):
                target = watch_positions[i]
                # Only issue the move if the overlord isn't already there
                if ol.distance_to(target) > 8:
                    ol.move(target)
                    logger.debug(
                        "OL%d -> watch position %s (drop defense)", i + 3, target
                    )

    # ------------------------------------------------------------------
    # Enemy expansion tracking
    # ------------------------------------------------------------------

    def _update_enemy_expansion_count(self) -> None:
        """Estimate how many bases the enemy has from scouted structures.

        Writes result to ``bot.enemy_expansion_count`` every tick.
        """
        enemy_main = self.bot.enemy_start_locations[0]
        count = 1  # enemy always has at least their main

        for unit in self.bot.enemy_structures:
            if unit.type_id not in _EXPANSION_STRUCTURES:
                continue
            # Exclude the main base (within 12 of enemy start)
            if unit.distance_to(enemy_main) < 12:
                continue
            loc_key = f"{round(unit.position.x)},{round(unit.position.y)}"
            if loc_key not in self._enemy_expansions_seen:
                self._enemy_expansions_seen.add(loc_key)
                logger.info("Enemy expansion detected at %s (total: %d)", unit.position, count + 1)

        self.bot.enemy_expansion_count = count + len(self._enemy_expansions_seen)

    # ------------------------------------------------------------------
    # Passive race detection
    # ------------------------------------------------------------------

    def _detect_enemy_race(self) -> None:
        """Identify enemy race from ANY visible unit or structure each tick.

        This runs unconditionally so the bot learns the race even when the
        enemy scouts our base before our drone scout is dispatched.
        """
        if self.bot.enemy_race != "Unknown":
            return
        for unit in self.bot.enemy_units | self.bot.enemy_structures:
            uid = unit.type_id
            if uid in _TERRAN_MARKERS:
                self.bot.enemy_race = "Terran"
                logger.info("Enemy race identified: Terran (passive scan)")
                return
            if uid in _ZERG_MARKERS:
                self.bot.enemy_race = "Zerg"
                logger.info("Enemy race identified: Zerg (passive scan)")
                return
            if uid in _PROTOSS_MARKERS:
                self.bot.enemy_race = "Protoss"
                logger.info("Enemy race identified: Protoss (passive scan)")
                return

    def _check_enemy_rush(self) -> None:
        """Flag bot.enemy_rushing when the enemy natural is visible but empty.

        If we have line-of-sight on the enemy natural position after 2 minutes
        and see no expansion structure there, the enemy is likely doing a
        1-base all-in.  Downstream logic (expansion, army) can read this flag.
        """
        if self.bot.enemy_rushing:
            return
        if self.bot.time < 120:
            return
        if self._enemy_natural is None:
            return
        if not self.bot.is_visible(self._enemy_natural):
            return
        expansion_there = self.bot.enemy_structures.filter(
            lambda s: s.type_id in _EXPANSION_STRUCTURES
                      and s.distance_to(self._enemy_natural) < 6
        )
        if not expansion_there:
            self.bot.enemy_rushing = True
            logger.warning(
                "Enemy natural empty at %.0fs — flagging rush", self.bot.time
            )

    # ------------------------------------------------------------------
    # Drone scout
    # ------------------------------------------------------------------

    async def _assign_drone_scout(self) -> None:
        """Detach one drone and send it to the enemy start location."""
        drones = self.bot.units(UnitTypeId.DRONE)
        if not drones:
            return
        scout = drones.closest_to(self.bot.start_location)
        self.scout_tag      = scout.tag
        self.drone_scouting = True
        scout.move(self.bot.enemy_start_locations[0])
        logger.info("Drone scout %d dispatched", scout.tag)

    async def _execute_drone_scout(self) -> None:
        """Continue drone scouting; update race + enemy base location."""
        scout = self.bot.units.find_by_tag(self.scout_tag)
        if scout is None:
            logger.info("Drone scout destroyed; scouting ended.")
            self.drone_scouting = False
            self.drone_done     = True
            return

        # Collect enemy unit intel (race detection handled by _detect_enemy_race)
        for unit in self.bot.enemy_units | self.bot.enemy_structures:
            tag_str = str(unit.type_id)
            if tag_str not in self.bot.scouted_units:
                self.bot.scouted_units.append(tag_str)

        # Record enemy base location once scout is close
        if self.bot.enemy_base_location is None:
            enemy_start = self.bot.enemy_start_locations[0]
            if scout.distance_to(enemy_start) < 20:
                self.bot.enemy_base_location = {
                    "x": round(enemy_start.x, 1),
                    "y": round(enemy_start.y, 1),
                }
                logger.info("Enemy base confirmed at %s", self.bot.enemy_base_location)

        # Recall when race known or 3-minute timeout
        if self.bot.enemy_race != "Unknown" or self.bot.time > 180:
            await self._recall_drone_scout(scout)

    async def _recall_drone_scout(self, scout: Unit) -> None:
        """Send drone back to nearest hatchery for mining."""
        hatcheries = (
            self.bot.structures(UnitTypeId.HATCHERY)
            | self.bot.structures(UnitTypeId.LAIR)
            | self.bot.structures(UnitTypeId.HIVE)
        )
        if hatcheries:
            scout.move(hatcheries.closest_to(scout).position)
        self.drone_scouting = False
        self.drone_done     = True
        logger.info("Drone scout recalled | race=%s", self.bot.enemy_race)
