import uuid
from datetime import datetime, timezone
from sqlalchemy import String, DateTime, Uuid
from sqlalchemy.orm import Mapped, mapped_column
from .database import Base
class Agent(Base):
    __tablename__ = "agents"

    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid.uuid4
    )

    name: Mapped[str] = mapped_column(String)
    description: Mapped[str] = mapped_column(String)
    framework: Mapped[str] = mapped_column(String)

    created_at : Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc)
    )

    last_seen_at: Mapped[datetime|None] = mapped_column(
        DateTime,
        nullable=True
    )


