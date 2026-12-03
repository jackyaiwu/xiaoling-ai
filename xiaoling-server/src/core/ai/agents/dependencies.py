from __future__ import annotations

from typing import Annotated
from fastapi import Depends

from core.dependencies import DbConnDep
from core.ai.agents.repository import AgentRepository


def get_agent_repo(conn: DbConnDep) -> AgentRepository:
    return AgentRepository(conn)


AgentRepoDep = Annotated[AgentRepository, Depends(get_agent_repo)]
