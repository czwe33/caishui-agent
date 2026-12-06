from sqlalchemy import Boolean, Double, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class AgentDefinition(Base):
    __tablename__ = "agent_definitions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(String(500), default="")
    system_prompt: Mapped[str] = mapped_column(Text, default="")
    model_profile: Mapped[str] = mapped_column(String(40), default="default")
    temperature: Mapped[float | None] = mapped_column(Double)
    max_tool_calls: Mapped[int | None] = mapped_column(Integer)
    read_max_retries: Mapped[int | None] = mapped_column(Integer)
    kb_search_strategy: Mapped[str | None] = mapped_column(String(12))
    recursion_limit: Mapped[int | None] = mapped_column(Integer)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    admin_only: Mapped[bool] = mapped_column(Boolean, default=False)
    read_only: Mapped[bool] = mapped_column(Boolean, default=True)
    capability_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    delegate_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    revision: Mapped[int] = mapped_column(Integer, default=1)


class AgentDefinitionRevision(Base):
    __tablename__ = "agent_definition_revisions"

    agent_id: Mapped[str] = mapped_column(ForeignKey("agent_definitions.id", ondelete="CASCADE"), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    config: Mapped[dict] = mapped_column(JSON, nullable=False)


class AgentCapability(Base):
    __tablename__ = "agent_capabilities"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(12))
    name: Mapped[str] = mapped_column(String(80))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    config: Mapped[dict] = mapped_column(JSON, default=dict)


class AgentCapabilityRevision(Base):
    __tablename__ = "agent_capability_revisions"

    capability_id: Mapped[str] = mapped_column(ForeignKey("agent_capabilities.id", ondelete="CASCADE"), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    enabled: Mapped[bool] = mapped_column(Boolean)
    config: Mapped[dict] = mapped_column(JSON)
