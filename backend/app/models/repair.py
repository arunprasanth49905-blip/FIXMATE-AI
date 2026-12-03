"""Repair ORM model representing a proposed or applied fix for a BugFinding."""

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.bug_finding import BugFinding
    from app.models.repair_history import RepairHistory


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Repair(Base):
    """Represents a code repair proposal or applied patch for a BugFinding."""

    __tablename__ = "repairs"
    __table_args__ = (
        Index("ix_repairs_bug_finding_id", "bug_finding_id"),
        Index("ix_repairs_status", "status"),
        Index("ix_repairs_project_id", "project_id"),
        Index("ix_repairs_project_file_id", "project_file_id"),
        Index("ix_repairs_analysis_id", "analysis_id"),
        Index("ix_repairs_approval_status", "approval_status"),
        Index("ix_repairs_application_status", "application_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    bug_finding_id: Mapped[int] = mapped_column(
        ForeignKey("bug_findings.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    project_file_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("project_files.id", ondelete="SET NULL"), nullable=True
    )
    analysis_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("code_analyses.id", ondelete="SET NULL"), nullable=True
    )
    summary: Mapped[str] = mapped_column(String(255), nullable=False)
    patch_diff: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="proposed")
    verified_by_tests: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    original_sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    proposed_sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    original_content_backup: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    proposed_content: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    explanation: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    expected_impact: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    potential_risks: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    verification_recommendations: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    generation_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="generated"
    )
    approval_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="awaiting_approval"
    )
    application_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="not_applied"
    )
    verification_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="not_verified"
    )
    verification_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    applied_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    rolled_back_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    bug_finding: Mapped["BugFinding"] = relationship(back_populates="repairs")
    history: Mapped[list["RepairHistory"]] = relationship(
        back_populates="repair", cascade="all, delete-orphan"
    )
