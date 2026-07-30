"""Internal endpoint used by voice workers to execute configured partner tools."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import verify_api_key
from app.services import agent_service
from app.services.agent_tools import AgentToolError, execute_tool


router = APIRouter(prefix="/agent-tools", tags=["agent-tools"])


class ToolExecutionRequest(BaseModel):
    tool_name: str = Field(..., min_length=1, max_length=64)
    arguments: Dict[str, Any] = Field(default_factory=dict)


@router.post("/{agent_id}/execute")
def execute_agent_tool(
    agent_id: str,
    request: ToolExecutionRequest,
    _: bool = Depends(verify_api_key),
) -> Dict[str, Any]:
    """Run one tool for an agent using the server-held partner credentials."""
    agent = agent_service.fetch_agent_config_by_id(agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    config = dict(agent.get("agent_config") or {})
    config["org_id"] = agent.get("org_id")
    config["agent_type"] = agent.get("agent_type")
    try:
        return execute_tool(config, request.tool_name, request.arguments)
    except AgentToolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
