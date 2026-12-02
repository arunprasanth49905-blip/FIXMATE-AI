"""Pydantic v2 request and response schemas for Phase 2 domain entities."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


ProjectStatus = Literal["active", "archived"]
AnalysisStatus = Literal["pending", "running", "completed", "failed"]
BugSeverity = Literal["critical", "high", "medium", "low"]
BugStatus = Literal["open", "acknowledged", "repaired", "dismissed"]
RepairStatus = Literal["proposed", "approved", "applied", "rejected", "reverted"]


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    root_path: str = Field(min_length=1, max_length=512)
    repository_url: Optional[str] = Field(default=None, max_length=512)
    language: Optional[str] = Field(default=None, max_length=64)
    description: Optional[str] = Field(default=None, max_length=2000)


class ProjectUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    repository_url: Optional[str] = Field(default=None, max_length=512)
    language: Optional[str] = Field(default=None, max_length=64)
    description: Optional[str] = Field(default=None, max_length=2000)
    status: Optional[ProjectStatus] = None


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    root_path: str
    repository_url: Optional[str]
    language: Optional[str]
    description: Optional[str]
    status: str
    created_at: datetime
    updated_at: datetime


class ProjectFileCreate(BaseModel):
    relative_path: str = Field(min_length=1, max_length=512)
    language: Optional[str] = Field(default=None, max_length=64)
    size_bytes: int = Field(default=0, ge=0)
    sha256_hash: Optional[str] = Field(default=None, min_length=64, max_length=64)


class ProjectFileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    relative_path: str
    language: Optional[str]
    size_bytes: int
    sha256_hash: Optional[str]
    last_analyzed_at: Optional[datetime]
    created_at: datetime


class CodeAnalysisCreate(BaseModel):
    project_id: int = Field(gt=0)
    trigger_source: str = Field(default="manual", min_length=1, max_length=64)
    summary: Optional[str] = Field(default=None, max_length=4000)


class CodeAnalysisUpdate(BaseModel):
    status: Optional[AnalysisStatus] = None
    summary: Optional[str] = Field(default=None, max_length=4000)
    total_files_scanned: Optional[int] = Field(default=None, ge=0)
    total_findings: Optional[int] = Field(default=None, ge=0)


class CodeAnalysisRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    status: str
    trigger_source: str
    summary: Optional[str]
    total_files_scanned: int
    total_findings: int
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    created_at: datetime


class BugFindingCreate(BaseModel):
    project_file_id: Optional[int] = Field(default=None, gt=0)
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1, max_length=8000)
    severity: BugSeverity = "medium"
    category: str = Field(default="general", min_length=1, max_length=64)
    line_start: Optional[int] = Field(default=None, ge=1)
    line_end: Optional[int] = Field(default=None, ge=1)
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class BugFindingUpdate(BaseModel):
    status: Optional[BugStatus] = None
    severity: Optional[BugSeverity] = None
    description: Optional[str] = Field(default=None, min_length=1, max_length=8000)


class BugFindingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    analysis_id: int
    project_file_id: Optional[int]
    title: str
    description: str
    severity: str
    category: str
    line_start: Optional[int]
    line_end: Optional[int]
    status: str
    confidence: Optional[float]
    created_at: datetime


class RepairCreate(BaseModel):
    summary: str = Field(min_length=1, max_length=255)
    patch_diff: Optional[str] = Field(default=None, max_length=50000)
    verified_by_tests: bool = False
    notes: Optional[str] = Field(default=None, max_length=2000)


class RepairUpdate(BaseModel):
    status: Optional[RepairStatus] = None
    summary: Optional[str] = Field(default=None, min_length=1, max_length=255)
    patch_diff: Optional[str] = Field(default=None, max_length=50000)
    verified_by_tests: Optional[bool] = None
    notes: Optional[str] = Field(default=None, max_length=2000)


class RepairRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    bug_finding_id: int
    summary: str
    patch_diff: Optional[str]
    status: str
    verified_by_tests: bool
    created_at: datetime
    updated_at: datetime


class RepairHistoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    repair_id: int
    action: str
    previous_status: Optional[str]
    new_status: str
    notes: Optional[str]
    created_at: datetime


class DashboardOverviewResponse(BaseModel):
    total_projects: int = Field(ge=0)
    total_analyses: int = Field(ge=0)
    total_open_findings: int = Field(ge=0)
    total_repairs: int = Field(ge=0)
    recent_analyses: list[CodeAnalysisRead]
