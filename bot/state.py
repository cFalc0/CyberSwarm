"""
bot/state.py — Game-state serialisation.

Produces a plain dictionary snapshot of the current game state that can be
passed to the LLM prompt builder or logged to disk.  All values are JSON-
serialisable primitives so the dict can be written directly with json.dumps.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sc2.ids.upgrade_id import UpgradeId

if TYPE_CHECKING:
    from bot.bot import CyberSwarm


# ---------------------------------------------------------------------------
# Phase thresholds (in real-time minutes)
# ---------------------------------------------------------------------------
_EARLY_MAX: float = 3.0   # 0 – 3 min  → "early"
_MID_MAX:   float = 8.0   # 3 – 8 min  → "mid"
                           # 8+ min     → "late"

# Upgrades we track in the snapshot for LLM context
_TRACKED_UPGRADES: dict[str, UpgradeId] = {
    "metabolic_boost": UpgradeId.ZERGLINGMOVEMENTSPEED,
    "melee_1":         UpgradeId.ZERGMELEEWEAPONSLEVEL1,
    "melee_2":         UpgradeId.ZERGMELEEWEAPONSLEVEL2,
    "melee_3":         UpgradeId.ZERGMELEEWEAPONSLEVEL3,
    "armor_1":         UpgradeId.ZERGGROUNDARMORSLEVEL1,
    "armor_2":         UpgradeId.ZERGGROUNDARMORSLEVEL2,
    "armor_3":         UpgradeId.ZERGGROUNDARMORSLEVEL3,
    "adrenal_glands":  UpgradeId.ZERGLINGATTACKSPEED,
}


def get_phase(game_time_seconds: float) -> str:
    """Return the game phase string based on elapsed real-time seconds.

    Args:
        game_time_seconds: Elapsed game time in seconds (``bot.time``).

    Returns:
        One of ``"early"``, ``"mid"``, or ``"late"``.
    """
    minutes = game_time_seconds / 60.0
    if minutes < _EARLY_MAX:
        return "early"
    if minutes < _MID_MAX:
        return "mid"
    return "late"


def format_game_time(game_time_seconds: float) -> str:
    """Convert raw seconds to a ``MM:SS`` display string.

    Args:
        game_time_seconds: Elapsed game time in seconds.

    Returns:
        Formatted string, e.g. ``"04:32"``.
    """
    total_seconds = int(game_time_seconds)
    minutes, seconds = divmod(total_seconds, 60)
    return f"{minutes:02d}:{seconds:02d}"


def snapshot(bot: "CyberSwarm") -> dict[str, Any]:
    """Build a JSON-serialisable snapshot of the current game state.

    This is the canonical representation passed to the LLM and stored in logs.

    Args:
        bot: The running ``CyberSwarm`` instance.

    Returns:
        A flat dictionary with all fields described in the architecture spec.
    """
    from sc2.ids.unit_typeid import UnitTypeId

    game_time_secs = bot.time
    phase          = get_phase(game_time_secs)

    # Unit counts
    drones     = bot.units(UnitTypeId.DRONE).amount
    zerglings  = bot.units(UnitTypeId.ZERGLING).amount
    queens     = bot.units(UnitTypeId.QUEEN).amount
    mutalisks  = bot.units(UnitTypeId.MUTALISK).amount
    ultralisks = bot.units(UnitTypeId.ULTRALISK).amount

    # Base / hatchery info
    hatcheries = (
        bot.structures(UnitTypeId.HATCHERY)
        | bot.structures(UnitTypeId.LAIR)
        | bot.structures(UnitTypeId.HIVE)
    )
    base_count = hatcheries.amount
    hatch_locs = [
        {"x": round(h.position.x, 1), "y": round(h.position.y, 1)}
        for h in hatcheries
    ]

    # Tech structures present
    has_lair      = bot.structures(UnitTypeId.LAIR).ready.exists or bot.structures(UnitTypeId.HIVE).ready.exists
    has_hive      = bot.structures(UnitTypeId.HIVE).ready.exists
    has_spire     = bot.structures(UnitTypeId.SPIRE).ready.exists
    has_evo_chamber = bot.structures(UnitTypeId.EVOLUTIONCHAMBER).ready.exists

    # Completed upgrades
    completed_upgrades = {
        name: (upgrade_id in bot.state.upgrades)
        for name, upgrade_id in _TRACKED_UPGRADES.items()
    }

    # Enemy intelligence gathered by scout module
    scouted_units:     list[str]  = getattr(bot, "scouted_units", [])
    enemy_race:        str        = getattr(bot, "enemy_race", "Unknown")
    enemy_base_loc:    dict | None = getattr(bot, "enemy_base_location", None)
    enemy_base_count:  int        = getattr(bot, "enemy_expansion_count", 1)

    return {
        # Economy
        "minerals":    bot.minerals,
        "vespene":     bot.vespene,
        "supply_used": bot.supply_used,
        "supply_cap":  bot.supply_cap,
        # Army
        "drones":      drones,
        "zerglings":   zerglings,
        "queens":      queens,
        "mutalisks":   mutalisks,
        "ultralisks":  ultralisks,
        # Bases
        "base_count":           base_count,
        "hatchery_locations":   hatch_locs,
        # Tech
        "has_lair":             has_lair,
        "has_hive":             has_hive,
        "has_spire":            has_spire,
        "has_evo_chamber":      has_evo_chamber,
        "upgrades":             completed_upgrades,
        # Intelligence
        "enemy_race":            enemy_race,
        "enemy_base_count":      enemy_base_count,
        "scouted_units":         scouted_units,
        "enemy_base_location":   enemy_base_loc,
        # Time / phase
        "game_time": format_game_time(game_time_secs),
        "phase":     phase,
    }
