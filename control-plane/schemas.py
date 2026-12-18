from pydantic import BaseModel, ConfigDict
from typing_extensions import TypedDict
from datetime import datetime
from uuid import UUID

class AgentCreate(BaseModel):
    name: str
    description: str
    framework: str

class AgentUpdate(TypedDict, total=False):
    name: str
    description: str
    framework: str

class AgentResponse(AgentCreate):
    agent_id : UUID
    created_at : datetime
    last_seen_at: datetime| None = None
    model_config = ConfigDict(from_attributes=True)
