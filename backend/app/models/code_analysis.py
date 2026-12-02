"""CodeAnalysis ORM model tracking analysis runs on a Project."""

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.bug_finding import BugFinding
    from app.models.project import Project


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class CodeAnalysis(Base):
    """Represents a code analysis execution on a registered Project."""

    __tablename__ = "code_analyses"
    __table_args__ = (
        Index("ix_code_analyses_project_id", "project_id"),
        Index("ix_code_analyses_status", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    trigger_source: Mapped[str] = mapped_column(String(64), nullable=False, default="manual")
    gemini_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="not_requested"
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    total_files_scanned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_findings: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    project: Mapped["Project"] = relationship(back_populates="analyses")
    findings: Mapped[list["BugFinding"]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan"
    )
