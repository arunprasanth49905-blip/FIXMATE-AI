"""Pydantic schemas for authentication, role-based access, admin user management, and user dashboard."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.domain import BugFindingRead, CodeAnalysisRead, ProjectRead, RepairRead


class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=8, max_length=128)
    confirm_password: str = Field(min_length=8, max_length=128)
    role: Optional[str] = Field(default=None)

    @field_validator("full_name", "email", mode="before")
    @classmethod
    def _strip_text(cls, v: object) -> str:
        return str(v or "").strip()

    @field_validator("email")
    @classmethod
    def _validate_email(cls, v: str) -> str:
        norm = v.lower()
        if "@" not in norm or "." not in norm.split("@", 1)[-1] or " " in norm:
            raise ValueError("Please provide a valid email address.")
        return norm


class LoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=1, max_length=128)
    remember_me: bool = False

    @field_validator("email", mode="before")
    @classmethod
    def _norm_email(cls, v: object) -> str:
        return str(v or "").strip().lower()


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    email: str
    role: Literal["admin", "user"]
    is_active: bool
    created_at: datetime


class AuthSessionResponse(BaseModel):
    user: UserRead
    expires_in: int
    csrf_token: Optional[str] = None


class AdminUserRead(UserRead):
    project_count: int = Field(default=0, ge=0)


class AdminUserStatusUpdate(BaseModel):
    is_active: bool


class UserDashboardResponse(BaseModel):
    user: UserRead
    total_projects: int = Field(ge=0)
    total_analyses: int = Field(ge=0)
    total_detected_issues: int = Field(ge=0)
    active_bugs: int = Field(default=0, ge=0)
    resolved_bugs: int = Field(default=0, ge=0)
    in_progress_bugs: int = Field(default=0, ge=0)
    reopened_bugs: int = Field(default=0, ge=0)
    dismissed_bugs: int = Field(default=0, ge=0)
    severity_counts: dict[str, int] = Field(default_factory=dict)
    total_repairs: int = Field(ge=0)
    pending_approvals: int = Field(ge=0)
    applied_repairs: int = Field(ge=0)
    verified_repairs: int = Field(ge=0)
    rolled_back_repairs: int = Field(ge=0)
    projects: list[ProjectRead] = Field(default_factory=list)
    recent_analyses: list[CodeAnalysisRead] = Field(default_factory=list)
    recent_repairs: list[RepairRead] = Field(default_factory=list)
    recent_findings: list[BugFindingRead] = Field(default_factory=list)
