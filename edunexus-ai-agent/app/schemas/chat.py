from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field


class ChatRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    question: str = Field(min_length=1, max_length=4000)
    session_id: str = Field(alias="sessionId", min_length=1, max_length=64)


class ChatEvent(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    event_data: Any | None = Field(default=None, alias="eventData")
    event_type: int = Field(alias="eventType")


class RouteResult(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    agent: Literal["recommend", "consult", "knowledge", "buy", "general"] = Field(
        validation_alias=AliasChoices("agent", "selectedAgent", "selected_agent")
    )
    reason: str = ""


AgentRoute = Literal["recommend", "consult", "knowledge", "buy", "general"]


class ToolResult(BaseModel):
    name: str
    data: Any
