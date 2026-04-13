"""
macro/build_order.py — Named build-order definitions.

Each build order is a list of ``BuildStep`` named-tuples describing what to
build/research and the supply threshold (or timing gate) at which to act.

Only ``ZVX_OPENER`` is active.  ``YOLO_LING_FLOOD`` is defined but
commented-out; activate it by setting ``BUILD_MODE = "yolo_ling_flood"``
in config.py.
"""

from __future__ import annotations

from typing import NamedTuple

from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

class BuildStep(NamedTuple):
    """A single step in a build order.

    Attributes:
        supply:    Supply count at which to execute this step.
        action:    What to build/research.  Either a UnitTypeId or UpgradeId.
        label:     Human-readable description used in logs.
        optional:  If True, skip this step rather than blocking the queue.
    """
    supply:   int
    action:   UnitTypeId | UpgradeId
    label:    str
    optional: bool = False


# ---------------------------------------------------------------------------
# ZVX_OPENER — Generic safe opener (active)
# ---------------------------------------------------------------------------

ZVX_OPENER: list[BuildStep] = [
    BuildStep(13, UnitTypeId.OVERLORD,      "13 Overlord"),
    BuildStep(16, UnitTypeId.HATCHERY,      "16 Hatchery (natural)"),
    BuildStep(18, UnitTypeId.SPAWNINGPOOL,  "18 Spawning Pool"),
    BuildStep(18, UnitTypeId.OVERLORD,      "18 Overlord"),
    BuildStep(20, UnitTypeId.QUEEN,         "20 Queen #1"),
    BuildStep(22, UnitTypeId.QUEEN,         "20 Queen #2"),
    BuildStep(22, UnitTypeId.ZERGLING,      "Zerglings (scout pair)"),
    BuildStep(22, UnitTypeId.ZERGLING,      "Zerglings (scout pair)"),
]

# ---------------------------------------------------------------------------
# YOLO_LING_FLOOD — Max-ling all-in (inactive — enable via config.BUILD_MODE)
# ---------------------------------------------------------------------------
# Strategy:
#   - Max zerglings + ling speed from 3 bases
#   - Drone cap: 16 workers total
#   - Single extractor (100 gas for Metabolic Boost only)
#   - Attack move at 80 zerglings, keep producing behind
#   - Timing: ~5:00–5:30 attack; 200/200 by ~5:30
#
# YOLO_LING_FLOOD: list[BuildStep] = [
#     BuildStep(13, UnitTypeId.OVERLORD,          "13 Overlord"),
#     BuildStep(16, UnitTypeId.HATCHERY,          "16 Hatchery (natural)"),
#     BuildStep(17, UnitTypeId.SPAWNINGPOOL,      "17 Spawning Pool"),
#     BuildStep(17, UnitTypeId.EXTRACTOR,         "17 Extractor (gas for speed)"),
#     BuildStep(17, UnitTypeId.OVERLORD,          "17 Overlord"),
#     BuildStep(20, UnitTypeId.QUEEN,             "20 Queen"),
#     BuildStep(20, UnitTypeId.HATCHERY,          "20 3rd Hatch"),
#     BuildStep(22, UpgradeId.ZERGLINGMOVEMENTSPEED, "Metabolic Boost"),
#     # From here: spam ZERGLING until 80+; stop droning at 16
# ]

# ---------------------------------------------------------------------------
# Registry — maps config.BUILD_MODE → build order list
# ---------------------------------------------------------------------------

_BUILD_REGISTRY: dict[str, list[BuildStep]] = {
    "zvx_opener":     ZVX_OPENER,
    # "yolo_ling_flood": YOLO_LING_FLOOD,
}


def get_build_order(mode: str) -> list[BuildStep]:
    """Return the build order list for the given mode.

    Args:
        mode: Value of ``config.BUILD_MODE``.

    Returns:
        List of ``BuildStep`` objects for the requested mode.

    Raises:
        KeyError: If ``mode`` is not registered.
    """
    if mode not in _BUILD_REGISTRY:
        raise KeyError(
            f"Unknown BUILD_MODE '{mode}'. "
            f"Valid options: {list(_BUILD_REGISTRY.keys())}"
        )
    return _BUILD_REGISTRY[mode]
