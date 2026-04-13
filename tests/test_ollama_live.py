"""
tests/test_ollama_live.py — Live connectivity test for the Ollama integration.

Runs WITHOUT StarCraft II.  Sends a synthetic game state to Ollama and
prints the raw reply, the parsed Decision, and the round-trip latency.

Usage (from the CyberSwarm/ directory):
    python tests/test_ollama_live.py
"""

import asyncio
import sys
import time
import os

# Ensure project root is on the path when run directly
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from brain.client import OllamaClient
from brain.parser import parse_llm_response


# ---------------------------------------------------------------------------
# Synthetic game state snapshots
# ---------------------------------------------------------------------------

EARLY_STATE = {
    "minerals": 250, "vespene": 0,
    "supply": "17/22", "drones": 14, "zerglings": 0,
    "bases": 1, "enemy_race": "Unknown",
    "scouted_units": [], "game_time": "01:45", "phase": "early",
}

MID_STATE = {
    "minerals": 480, "vespene": 120,
    "supply": "48/60", "drones": 32, "zerglings": 8,
    "bases": 3, "enemy_race": "Terran",
    "scouted_units": ["UnitTypeId.BARRACKS", "UnitTypeId.FACTORY"],
    "game_time": "05:20", "phase": "mid",
}

ANOMALOUS_STATE = {
    "minerals": 850, "vespene": 600,
    "supply": "180/200", "drones": 70, "zerglings": 80,
    "bases": 6, "enemy_race": "Protoss",
    "scouted_units": ["UnitTypeId.NEXUS", "UnitTypeId.COLLOSSUS", "UnitTypeId.CARRIER"],
    "game_time": "14:00", "phase": "late",
}

STATES = [
    ("Early game (drone phase)",    EARLY_STATE),
    ("Mid game (Terran pressure)",  MID_STATE),
    ("Late game (Protoss tech)",    ANOMALOUS_STATE),
]


async def run_tests() -> None:
    client = OllamaClient()
    print(f"\n{'='*60}")
    print(f"  Ollama Live Test — model: {client.model}")
    print(f"  URL: {client.url}")
    print(f"{'='*60}\n")

    all_passed = True

    for label, state in STATES:
        print(f"── {label} ──")
        try:
            t0  = time.monotonic()
            raw = await client.query(state)
            ms  = (time.monotonic() - t0) * 1000

            decision = parse_llm_response(raw)

            print(f"  Raw reply  : {raw[:120]}")
            if decision:
                print(f"  Decision   : {decision.decision}")
                print(f"  Priority   : {decision.priority}/5")
                print(f"  Reason     : {decision.reason}")
            else:
                print("  ⚠  Parser returned None — check raw reply above")
                all_passed = False
            print(f"  Latency    : {ms:.0f} ms\n")

        except Exception as exc:
            print(f"  ✗ FAILED: {exc}\n")
            all_passed = False

    await client.close()

    print("="*60)
    if all_passed:
        print("  All tests passed — Ollama integration is working.")
    else:
        print("  Some tests failed — check Ollama is running and model is pulled.")
    print("="*60)


if __name__ == "__main__":
    asyncio.run(run_tests())
