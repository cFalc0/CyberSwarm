"""
micro/combat.py — Combat unit micro-management (STUB).

This module will handle per-frame micro for Zerglings, Roaches, and other
combat units.  Runs every game tick — never queries the LLM.

Current status: STUBBED — all methods are no-ops.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from bot.bot import CyberSwarm

logger = logging.getLogger(__name__)


class CombatManager:
    """Handles real-time micro for Zerg combat units.

    Attributes:
        bot: Reference to the running CyberSwarm instance.
    """

    def __init__(self, bot: "CyberSwarm") -> None:
        self.bot: "CyberSwarm" = bot

    async def on_step(self) -> None:
        """Per-frame combat micro tick.

        TODO: Implement zergling surround logic.
        TODO: Implement roach kiting vs Terran bio.
        TODO: Implement retreat logic when army health < 30%.
        TODO: Implement attack-move toward enemy base when supply >= 100.
        """
        pass

    async def attack_move(self, target) -> None:
        """Issue attack-move order to all idle combat units.

        Args:
            target: Target position or unit.

        TODO: Implement attack-move dispatch.
        """
        pass

    async def defend_base(self) -> None:
        """Rally combat units to defend the main/natural base.

        TODO: Implement base-defence logic.
        """
        pass

    async def micro_lings(self) -> None:
        """Micro individual Zerglings (surround, runby, etc.).

        TODO: Implement per-zergling surround targeting.
        """
        pass
