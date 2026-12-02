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
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    bug_finding_id: Mapped[int] = mapped_column(
        ForeignKey("bug_findings.id", ondelete="CASCADE"), nullable=False
    )
    summary: Mapped[str] = mapped_column(String(255), nullable=False)
    patch_diff: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="proposed")
    verified_by_tests: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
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
