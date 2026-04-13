"""
strategy/tree.py — Deterministic decision tree.

Rules encode the Zerg strategic philosophy:
  - Scout before every decision; if blind, assume worst case.
  - Always maintain +1 base vs enemy — enemy expanding = safe to grow.
  - Drone until 3 bases are saturated; army is secondary.
  - Upgrade priority: metabolic boost → +1/+1 → Lair → +2/+2 → Hive → +3/+3.
  - Army composition: lings early → lings + mutas mid → lings + mutas + ultras late.

Rules are evaluated top-to-bottom; the first matching rule wins.
None means the situation is anomalous → escalate to LLM.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


# ---------------------------------------------------------------------------
# Decision data class
# ---------------------------------------------------------------------------

@dataclass
class Decision:
    """A strategic decision produced by the tree or the LLM.

    Attributes:
        decision: Action keyword — ``drone | rush | expand | tech | defend``.
        priority: Urgency level 1 (low) – 5 (critical).
        reason:   Short human-readable justification (≤ 10 words).
        source:   ``"tree"`` or ``"llm"`` — set by the dispatcher.
    """
    decision: str
    priority: int
    reason:   str
    source:   str = "tree"

    def to_dict(self) -> dict[str, Any]:
        """Serialise to a plain dict for logging/JSON."""
        return {
            "decision": self.decision,
            "priority": self.priority,
            "reason":   self.reason,
            "source":   self.source,
        }


Rule = Callable[[dict[str, Any]], "Decision | None"]


# ---------------------------------------------------------------------------
# Rules — defensive / emergency
# ---------------------------------------------------------------------------

def _rule_defend_early_rush(state: dict[str, Any]) -> Decision | None:
    """Defend when enemy units appear near base in early game."""
    if state["phase"] == "early" and len(state["scouted_units"]) > 8:
        return Decision("defend", 5, "early aggression detected, defend base")
    return None


def _rule_supply_block(state: dict[str, Any]) -> Decision | None:
    """Emergency: supply block imminent."""
    supply_left = state["supply_cap"] - state["supply_used"]
    if supply_left <= 2 and state["supply_cap"] < 200:
        return Decision("drone", 5, "supply block imminent, build overlord")
    return None


# ---------------------------------------------------------------------------
# Rules — expansion (core doctrine: +1 base vs enemy)
# ---------------------------------------------------------------------------

def _rule_expand_vs_enemy(state: dict[str, Any]) -> Decision | None:
    """Zerg always wants 1 more base than the enemy.

    Enemy expands = no push coming = safe to take next base.
    """
    our_bases   = state["base_count"]
    enemy_bases = state["enemy_base_count"]

    # We need at least as many bases as enemy + 1
    if our_bases <= enemy_bases and state["minerals"] >= 300:
        return Decision("expand", 4, f"enemy has {enemy_bases} base(s), take +1")
    return None


def _rule_expand_saturated(state: dict[str, Any]) -> Decision | None:
    """Expand when current bases approach saturation (85% of ideal workers)."""
    ideal_workers = state["base_count"] * 16
    if state["drones"] >= ideal_workers * 0.85 and state["base_count"] < 4:
        return Decision("expand", 3, "bases near saturation, add hatchery")
    return None


def _rule_third_before_army(state: dict[str, Any]) -> Decision | None:
    """Target 3 operational bases before committing to army production."""
    if state["base_count"] < 3 and state["phase"] == "mid":
        if state["minerals"] >= 300:
            return Decision("expand", 4, "need 3 bases before army investment")
    return None


# ---------------------------------------------------------------------------
# Rules — economy (drone priority)
# ---------------------------------------------------------------------------

def _rule_drone_undersaturated(state: dict[str, Any]) -> Decision | None:
    """Make drones when bases are below 75% saturation."""
    ideal = state["base_count"] * 16
    if state["drones"] < ideal * 0.75:
        return Decision("drone", 3, "drone up to base saturation")
    return None


def _rule_late_drone(state: dict[str, Any]) -> Decision | None:
    """Keep droning in late game to stay economically uncontainable."""
    if state["phase"] == "late" and state["drones"] < 70:
        return Decision("drone", 2, "late game drone count low, keep droning")
    return None


# ---------------------------------------------------------------------------
# Rules — tech / upgrades (priority order from doctrine)
# ---------------------------------------------------------------------------

def _rule_metabolic_boost(state: dict[str, Any]) -> Decision | None:
    """First gas always goes to Metabolic Boost (zergling speed)."""
    if not state["upgrades"].get("metabolic_boost") and state["vespene"] >= 100:
        return Decision("tech", 4, "research metabolic boost, first gas priority")
    return None


def _rule_lair_timing(state: dict[str, Any]) -> Decision | None:
    """Build Lair once 3 bases are established and metabolic boost is done."""
    upgrades_done = state["upgrades"].get("metabolic_boost", False)
    if not state["has_lair"] and state["base_count"] >= 3 and upgrades_done:
        if state["minerals"] >= 150 and state["vespene"] >= 100:
            return Decision("tech", 3, "lair timing, 3 bases established")
    return None


def _rule_upgrades_plus_one(state: dict[str, Any]) -> Decision | None:
    """Start +1/+1 melee + armor at Lair timing."""
    if state["has_lair"] and not state["upgrades"].get("melee_1"):
        if state["vespene"] >= 100:
            return Decision("tech", 3, "start +1/+1 melee and armor upgrades")
    return None


def _rule_spire_for_mutas(state: dict[str, Any]) -> Decision | None:
    """Build Spire for Mutalisk transition at Lair."""
    if state["has_lair"] and not state["has_spire"]:
        if state["minerals"] >= 200 and state["vespene"] >= 200:
            return Decision("tech", 3, "build spire for muta transition")
    return None


def _rule_hive_transition(state: dict[str, Any]) -> Decision | None:
    """Transition to Hive for +2/+2 and Adrenal Glands."""
    if state["has_lair"] and not state["has_hive"]:
        if state["upgrades"].get("melee_1") and state["base_count"] >= 4:
            if state["minerals"] >= 200 and state["vespene"] >= 150:
                return Decision("tech", 2, "hive transition, +2/+2 and adrenal glands")
    return None


# ---------------------------------------------------------------------------
# Rules — Artosis Triangle
# When enemy attacks  → defend
# When enemy defends  → expand (safe to grow)
# When enemy expands  → attack/pressure (punish the investment)
# ---------------------------------------------------------------------------

def _rule_artosis_enemy_expanding(state: dict[str, Any]) -> Decision | None:
    """Enemy expanding = opportunity to apply pressure.

    If the enemy has taken a new base but we have an army ready, attack.
    """
    if state["enemy_base_count"] >= 2 and state["phase"] != "early":
        army_size = state["zerglings"] + state["mutalisks"] * 2
        if army_size >= 16:
            return Decision("rush", 3, "enemy expanding, apply pressure now")
    return None


def _rule_artosis_enemy_turtling(state: dict[str, Any]) -> Decision | None:
    """Enemy not expanding = they're building defences = safe to drone up."""
    if state["enemy_base_count"] == 1 and state["phase"] in ("mid", "late"):
        if state["base_count"] < 4:
            return Decision("expand", 3, "enemy turtling, safe to drone and expand")
    return None


# ---------------------------------------------------------------------------
# Rules — army composition
# ---------------------------------------------------------------------------

def _rule_muta_production(state: dict[str, Any]) -> Decision | None:
    """Produce Mutalisks once Spire is ready — mid game harassment."""
    if state["has_spire"] and state["phase"] in ("mid", "late"):
        if state["vespene"] >= 100 and state["mutalisks"] < 12:
            return Decision("rush", 3, "produce mutalisks for mid-game harassment")
    return None


def _rule_spend_minerals(state: dict[str, Any]) -> Decision | None:
    """Spend heavily banked minerals — either expand or produce lings."""
    if state["minerals"] > 800:
        if state["base_count"] < 5:
            return Decision("expand", 2, "heavily banked minerals, expand now")
        return Decision("rush", 2, "banked minerals, spend on army")
    return None


# ---------------------------------------------------------------------------
# Rule registry (evaluated top-to-bottom; first match wins)
# ---------------------------------------------------------------------------

_RULES: list[Rule] = [
    # Emergency
    _rule_defend_early_rush,
    _rule_supply_block,
    # Artosis Triangle
    _rule_artosis_enemy_expanding,
    _rule_artosis_enemy_turtling,
    # Expansion doctrine
    _rule_expand_vs_enemy,
    _rule_third_before_army,
    _rule_expand_saturated,
    # Economy
    _rule_drone_undersaturated,
    _rule_late_drone,
    # Tech priority (in order)
    _rule_metabolic_boost,
    _rule_lair_timing,
    _rule_upgrades_plus_one,
    _rule_spire_for_mutas,
    _rule_hive_transition,
    # Army
    _rule_muta_production,
    _rule_spend_minerals,
]


def evaluate(state: dict[str, Any]) -> Decision | None:
    """Run all rules against ``state`` and return the first match.

    Args:
        state: Game state dict produced by ``bot.state.snapshot()``.

    Returns:
        A ``Decision`` if any rule matches, or ``None`` if the situation
        is anomalous and should be escalated to the LLM.
    """
    for rule in _RULES:
        result = rule(state)
        if result is not None:
            return result
    return None
