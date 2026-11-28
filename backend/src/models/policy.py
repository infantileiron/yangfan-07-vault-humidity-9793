from datetime import datetime

from sqlalchemy import JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, new_id, utcnow


class SelectionPolicy(Base):
    """Latest forecast choice produced by a shift backfill comparison."""

    __tablename__ = "selection_policies"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    method_key: Mapped[str] = mapped_column(String(20))
    method: Mapped[str] = mapped_column(String(60))
    rationale: Mapped[str] = mapped_column(Text)
    source_run_id: Mapped[str] = mapped_column(String(36), index=True)
    evidence: Mapped[dict] = mapped_column(JSON)
    actor: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
