"""
run.py — Entry point for CyberSwarm.

Launches a StarCraft II game against the built-in AI using python-sc2.
Configuration (race, difficulty, realtime) is read from config.py.

Usage:
    python run.py
"""

import logging
import sys

from sc2 import maps
from sc2.main import run_game
from sc2.player import Bot, Computer
from sc2.data import Race, Difficulty

import config
from bot.bot import CyberSwarm

# ---------------------------------------------------------------------------
# Logging — show CyberSwarm decisions in the terminal, suppress sc2 noise
# ---------------------------------------------------------------------------

def _setup_logging() -> None:
    """Configure logging: CyberSwarm modules at INFO, sc2 engine at WARNING."""
    fmt = "%(asctime)s [%(levelname)s] %(name)s — %(message)s"
    datefmt = "%H:%M:%S"

    # Force UTF-8 on Windows (default is cp1252, which can't encode → etc.)
    stream = open(sys.stdout.fileno(), mode="w", encoding="utf-8", buffering=1, closefd=False)
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter(fmt, datefmt=datefmt))

    # Our modules: INFO level
    for module in ("bot", "macro", "micro", "strategy", "brain"):
        log = logging.getLogger(module)
        log.setLevel(logging.INFO)
        log.addHandler(handler)
        log.propagate = False

    # Suppress verbose sc2 engine output
    logging.getLogger("sc2").setLevel(logging.WARNING)

# ---------------------------------------------------------------------------
# Race / difficulty mapping helpers
# ---------------------------------------------------------------------------

_RACE_MAP: dict[str, Race] = {
    "Terran":  Race.Terran,
    "Zerg":    Race.Zerg,
    "Protoss": Race.Protoss,
    "Random":  Race.Random,
}

_DIFF_MAP: dict[str, Difficulty] = {
    "VeryEasy":   Difficulty.VeryEasy,
    "Easy":       Difficulty.Easy,
    "Medium":     Difficulty.Medium,
    "MediumHard": Difficulty.MediumHard,
    "Hard":       Difficulty.Hard,
    "Harder":     Difficulty.Harder,
    "VeryHard":   Difficulty.VeryHard,
    "CheatVision":Difficulty.CheatVision,
    "CheatMoney": Difficulty.CheatMoney,
    "CheatInsane":Difficulty.CheatInsane,
}


def main() -> None:
    """Configure and launch a single game of SC2 vs built-in AI."""
    _setup_logging()
    opponent_race = _RACE_MAP.get(config.OPPONENT_RACE, Race.Random)
    difficulty    = _DIFF_MAP.get(config.DIFFICULTY, Difficulty.VeryHard)

    run_game(
        maps.get("MagannathaAIE"),
        [
            Bot(Race.Zerg, CyberSwarm()),
            Computer(opponent_race, difficulty),
        ],
        realtime=config.REALTIME,
    )


if __name__ == "__main__":
    main()
