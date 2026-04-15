"""
run.py — Entry point for CyberSwarm.

Launches a StarCraft II game against the built-in AI using python-sc2.
Configuration (race, difficulty, realtime) is read from config.py.
CLI flags override config.py values for the current run only.

Usage:
    python run.py                              # Random race, VeryHard, realtime, random map
    python run.py --race Zerg                  # ZvZ, VeryHard, realtime, random map
    python run.py --difficulty Hard            # Random race, Hard, realtime, random map
    python run.py --map MagannathaAIE          # specific map
    python run.py --fast                       # Random race, VeryHard, no realtime
    python run.py --race Zerg --difficulty Hard --fast
"""

import argparse
import logging
import random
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

_AIE_MAPS: list[str] = [
    "IncorporealAIE",
    "LastFantasyAIE",
    "LeyLinesAIE",
    "MagannathaAIE",
    "PersephoneAIE",
    "PylonAIE",
    "TorchesAIE",
    "UltraloveAIE",
]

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


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run CyberSwarm vs SC2 built-in AI.")
    parser.add_argument(
        "--race",
        choices=list(_RACE_MAP.keys()),
        default=None,
        help=f"Opponent race (default: {config.OPPONENT_RACE})",
    )
    parser.add_argument(
        "--difficulty",
        choices=list(_DIFF_MAP.keys()),
        default=None,
        help=f"AI difficulty (default: {config.DIFFICULTY})",
    )
    parser.add_argument(
        "--map",
        choices=_AIE_MAPS,
        default=None,
        help="Map to play on (default: random AIE map)",
    )
    parser.add_argument(
        "--fast",
        action="store_true",
        default=False,
        help="Disable realtime mode (runs as fast as possible, useful for debugging)",
    )
    return parser.parse_args()


def main() -> None:
    """Configure and launch a single game of SC2 vs built-in AI."""
    _setup_logging()
    args = _parse_args()

    race_str  = args.race       or config.OPPONENT_RACE
    diff_str  = args.difficulty or config.DIFFICULTY
    map_name  = args.map        or random.choice(_AIE_MAPS)
    realtime  = config.REALTIME and not args.fast

    opponent_race = _RACE_MAP.get(race_str, Race.Random)
    difficulty    = _DIFF_MAP.get(diff_str, Difficulty.VeryHard)

    logging.getLogger("bot").info("Map: %s", map_name)

    run_game(
        maps.get(map_name),
        [
            Bot(Race.Zerg, CyberSwarm()),
            Computer(opponent_race, difficulty),
        ],
        realtime=realtime,
    )


if __name__ == "__main__":
    main()
