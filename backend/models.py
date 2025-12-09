from typing import List, Optional, Any, Dict
from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    session_id: Optional[str] = Field(
        default=None,
        description="If omitted, backend will generate a new session id",
    )
    message: str


class Message(BaseModel):
    role: str
    content: str
    event_time: Optional[str] = None


class ChatResponse(BaseModel):
    session_id: str
    messages: List[Message]


class SessionInfo(BaseModel):
    session_id: str
    first_event: str
    last_event: str
    message_count: int


class SessionsResponse(BaseModel):
    sessions: List[SessionInfo]


class ErrorResponse(BaseModel):
    detail: str
    extra: Optional[Dict[str, Any]] = None
