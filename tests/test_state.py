"""
tests/test_state.py — Unit tests for bot/state.py helper functions.

Tests are isolated from the SC2 engine — they exercise the pure helper
functions (get_phase, format_game_time) and the structure of snapshot().
The snapshot() test uses a lightweight mock of BotAI to avoid importing sc2.
"""

from __future__ import annotations

import pytest
from unittest.mock import MagicMock, PropertyMock

from bot.state import get_phase, format_game_time


# ---------------------------------------------------------------------------
# get_phase
# ---------------------------------------------------------------------------

class TestGetPhase:
    @pytest.mark.parametrize("seconds,expected", [
        (0,    "early"),
        (60,   "early"),
        (179,  "early"),
        (180,  "mid"),     # exactly 3:00
        (300,  "mid"),
        (479,  "mid"),
        (480,  "late"),    # exactly 8:00
        (600,  "late"),
        (3600, "late"),
    ])
    def test_phase_boundaries(self, seconds: float, expected: str):
        assert get_phase(seconds) == expected


# ---------------------------------------------------------------------------
# format_game_time
# ---------------------------------------------------------------------------

class TestFormatGameTime:
    @pytest.mark.parametrize("seconds,expected", [
        (0,    "00:00"),
        (59,   "00:59"),
        (60,   "01:00"),
        (90,   "01:30"),
        (272,  "04:32"),
        (3600, "60:00"),
    ])
    def test_format(self, seconds: float, expected: str):
        assert format_game_time(seconds) == expected

    def test_returns_string(self):
        assert isinstance(format_game_time(120.7), str)

    def test_truncates_fractional_seconds(self):
        # 61.9 seconds → 01:01 (truncated, not rounded)
        assert format_game_time(61.9) == "01:01"


# ---------------------------------------------------------------------------
# snapshot — structure validation with mock bot
# ---------------------------------------------------------------------------

class TestSnapshot:
    def _make_mock_bot(self) -> MagicMock:
        """Build a minimal BotAI mock sufficient to run snapshot()."""
        from sc2.ids.unit_typeid import UnitTypeId

        bot = MagicMock()
        bot.time        = 120.0
        bot.minerals    = 350
        bot.vespene     = 50
        bot.supply_used = 22
        bot.supply_cap  = 28

        # Unit collections
        def make_units(amount):
            col = MagicMock()
            col.amount = amount
            return col

        def units_side_effect(uid):
            mapping = {
                UnitTypeId.DRONE:     make_units(14),
                UnitTypeId.ZERGLING:  make_units(6),
                UnitTypeId.QUEEN:     make_units(2),
            }
            return mapping.get(uid, make_units(0))

        bot.units.side_effect = units_side_effect

        # Structure collections — returns empty collection for LAIR/HIVE
        hatch_col        = MagicMock()
        hatch_col.amount = 2
        hatch_col.__iter__ = lambda s: iter([])
        hatch_col.__or__  = lambda s, o: s  # merge operator

        # Ensure .ready.exists returns bool (not MagicMock) so json.dumps succeeds
        hatch_col.ready        = MagicMock()
        hatch_col.ready.exists = False
        hatch_col.ready.amount = 2
        hatch_col.ready.__iter__ = lambda s: iter([])
        hatch_col.exists = False

        bot.structures.return_value = hatch_col

        # bot.state.upgrades must support `x in upgrades` returning a bool
        bot.state.upgrades = set()

        bot.scouted_units          = ["UnitTypeId.BARRACKS"]
        bot.enemy_race             = "Terran"
        bot.enemy_base_location    = {"x": 100.0, "y": 50.0}
        bot.enemy_expansion_count  = 1

        return bot

    def test_snapshot_returns_dict(self):
        from bot.state import snapshot
        bot  = self._make_mock_bot()
        snap = snapshot(bot)
        assert isinstance(snap, dict)

    def test_snapshot_has_required_keys(self):
        from bot.state import snapshot
        required = {
            "minerals", "vespene", "supply_used", "supply_cap",
            "drones", "zerglings", "queens",
            "base_count", "hatchery_locations",
            "enemy_race", "scouted_units", "enemy_base_location",
            "game_time", "phase",
        }
        bot  = self._make_mock_bot()
        snap = snapshot(bot)
        assert required.issubset(snap.keys())

    def test_snapshot_phase_correct(self):
        from bot.state import snapshot
        bot  = self._make_mock_bot()
        snap = snapshot(bot)
        assert snap["phase"] == "early"  # 120s = 2 min → early

    def test_snapshot_game_time_format(self):
        from bot.state import snapshot
        bot  = self._make_mock_bot()
        snap = snapshot(bot)
        # 120 seconds → "02:00"
        assert snap["game_time"] == "02:00"

    def test_snapshot_all_values_json_serialisable(self):
        import json
        from bot.state import snapshot
        bot  = self._make_mock_bot()
        snap = snapshot(bot)
        # Should not raise
        json.dumps(snap)
