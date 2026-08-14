from typing import Optional, Dict, Any, List
from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str
    language: str = "en"
    user_role: str = Field(default="student")
    requester_student_id: Optional[str] = None
    requester_advisor_id: Optional[str] = None
    session_id: Optional[str] = None


class ChatMessage(BaseModel):
    role: str
    content: str
    created_at: Optional[str] = None


class ChatResponse(BaseModel):
    success: bool = True
    ai_response: str
    answer: Optional[str] = None
    session_id: str
    selected_agent: Optional[str] = None
    selected_tool: Optional[str] = None
    tool_arguments: Dict[str, Any] = {}
    planner_warning: Optional[str] = None
    mcp_result: Dict[str, Any] = {}
    history: List[ChatMessage] = []
