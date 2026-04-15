"""
config.py — Global configuration for CyberSwarm.

Centralises every tuneable constant so run.py and all modules
import from one place.  Change BUILD_MODE here to switch strategies
without touching any other file.
"""

import os

_BASE_DIR: str = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------------------
# Ollama / LLM settings
# ---------------------------------------------------------------------------
OLLAMA_URL: str   = "http://localhost:11434/api/chat"
OLLAMA_MODEL: str = "qwen3.5:9b"
THINK_MODE: bool  = False          # set True to enable chain-of-thought (slower)
LLM_TIMEOUT: float = 2.0           # aiohttp total timeout in seconds per request
USE_LLM: bool     = False          # set True to enable Ollama fallback

# How often (in real seconds) the dispatcher may query the LLM per game phase.
LLM_INTERVAL: dict[str, int] = {
    "early": 30,   # 0–3 min
    "mid":   15,   # 3–8 min
    "late":  20,   # 8+ min
}

# ---------------------------------------------------------------------------
# SC2 launch settings
# ---------------------------------------------------------------------------
OPPONENT_RACE: str = "Zerg"        # "Terran" | "Zerg" | "Protoss" | "Random"
DIFFICULTY: str    = "VeryHard"   # SC2 AI difficulty string
REALTIME: bool     = True         # True → game runs at human speed

# ---------------------------------------------------------------------------
# Build / strategy selection
# ---------------------------------------------------------------------------
BUILD_MODE: str = "zvx_opener"    # "zvx_opener" | "yolo_ling_flood"

# ---------------------------------------------------------------------------
# Logging — absolute paths so logs always go inside CyberSwarm/data/
# ---------------------------------------------------------------------------
LOG_DIR: str   = os.path.join(_BASE_DIR, "data", "logs")
STATS_DIR: str = os.path.join(_BASE_DIR, "data", "stats")
