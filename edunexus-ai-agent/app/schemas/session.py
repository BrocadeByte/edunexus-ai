from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Example(BaseModel):
    title: str
    describe: str


class SessionResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    session_id: str = Field(alias="sessionId")
    title: str
    describe: str
    examples: list[Example]


class SessionSummary(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    session_id: str = Field(alias="sessionId")
    title: str
    update_time: datetime = Field(alias="updateTime")


class MessageResponse(BaseModel):
    type: Literal["USER", "ASSISTANT"]
    content: str
    params: dict[str, Any] | None = None


class TemplateResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    associational_word: str = Field(alias="associationalWord")
    helped_write: str = Field(alias="helpedWrite")
    continued_write: str = Field(alias="continuedWrite")
    polish: str
    streamline: str


class MessagePage(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    items: list[MessageResponse]
    next_before: int | None = Field(alias="nextBefore")
