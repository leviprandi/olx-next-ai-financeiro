"""Limites configuráveis do agente (D22). Centralizados, validados e imutáveis em execução.

Os tetos são rígidos: nem configuração nem LLM podem ampliar o orçamento além deles ou
desligar controles críticos (não há campo para isso).
"""

from typing import Annotated

from pydantic import Field

from olx_finance.contracts.interpretation import Contract


class AgentLimits(Contract):
    interpretation_corrections: Annotated[int, Field(ge=0, le=1)] = 1
    investigation_turns: Annotated[int, Field(ge=0, le=4)] = 4
    tool_attempts: Annotated[int, Field(ge=0, le=4)] = 4
    tools_per_turn: Annotated[int, Field(ge=1, le=2)] = 1
    max_idle_turns: Annotated[int, Field(ge=1, le=2)] = 2
    summaries_per_return: Annotated[int, Field(ge=1, le=20)] = 20
    concurrency: Annotated[int, Field(ge=1, le=4)] = 1
