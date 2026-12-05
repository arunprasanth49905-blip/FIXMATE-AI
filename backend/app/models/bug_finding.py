"""BugFinding ORM model representing a detected defect from a CodeAnalysis."""

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.code_analysis import CodeAnalysis
    from app.models.project_file import ProjectFile
    from app.models.repair import Repair


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class BugFinding(Base):
    """Represents a software defect detected during a CodeAnalysis run."""

    __tablename__ = "bug_findings"
    __table_args__ = (
        Index("ix_bug_findings_analysis_id", "analysis_id"),
        Index("ix_bug_findings_status", "status"),
        Index("ix_bug_findings_severity_status", "severity", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    analysis_id: Mapped[int] = mapped_column(
        ForeignKey("code_analyses.id", ondelete="CASCADE"), nullable=False
    )
    project_file_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("project_files.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(String(32), nullable=False, default="medium")
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="general")
    rule_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    detection_source: Mapped[str] = mapped_column(
        String(32), nullable=False, default="Static Analysis"
    )
    suggested_resolution: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    line_start: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    line_end: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    column_number: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="open")
    dismissal_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
    resolved_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    analysis: Mapped["CodeAnalysis"] = relationship(back_populates="findings")
    project_file: Mapped[Optional["ProjectFile"]] = relationship(back_populates="bug_findings")
    repairs: Mapped[list["Repair"]] = relationship(
        back_populates="bug_finding", cascade="all, delete-orphan"
    )
