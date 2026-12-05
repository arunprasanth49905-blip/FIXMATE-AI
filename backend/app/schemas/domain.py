"""Pydantic v2 request and response schemas for Phase 2 domain entities."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


ProjectStatus = Literal["active", "archived"]
AnalysisStatus = Literal["pending", "running", "completed", "partial", "failed"]
BugSeverity = Literal["critical", "high", "medium", "low", "informational"]
BugStatus = Literal["open", "in_progress", "resolved", "reopened", "dismissed"]
RepairStatus = Literal["proposed", "approved", "applied", "rejected", "reverted"]


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    root_path: Optional[str] = Field(default=None, max_length=512)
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
    file_count: int = 0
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
    file_name: Optional[str] = None
    extension: Optional[str] = None
    language: Optional[str]
    size_bytes: int
    sha256_hash: Optional[str]
    last_modified_at: Optional[datetime] = None
    indexed_at: Optional[datetime] = None
    status: str = "active"
    last_analyzed_at: Optional[datetime]
    created_at: datetime


class FileScanResponse(BaseModel):
    project_id: int
    status: Literal["completed", "partial"]
    total_discovered: int = Field(ge=0)
    indexed_files: int = Field(ge=0)
    newly_added: int = Field(ge=0)
    updated_files: int = Field(ge=0)
    unchanged_files: int = Field(ge=0)
    removed_files: int = Field(ge=0)
    excluded_files: int = Field(ge=0)
    failed_files: int = Field(ge=0)
    scan_duration_ms: float = Field(ge=0)
    supported_languages: list[str]
    warnings: list[str] = Field(default_factory=list)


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
    gemini_status: str = "not_requested"
    error_message: Optional[str] = None
    summary: Optional[str]
    total_files_scanned: int
    total_findings: int
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    created_at: datetime


class AnalyzeProjectRequest(BaseModel):
    use_gemini: bool = True
    file_ids: Optional[list[int]] = None


class BugFindingCreate(BaseModel):
    project_file_id: Optional[int] = Field(default=None, gt=0)
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1, max_length=8000)
    severity: BugSeverity = "medium"
    category: str = Field(default="general", min_length=1, max_length=64)
    rule_id: Optional[str] = Field(default=None, max_length=64)
    detection_source: str = Field(default="Static Analysis", max_length=32)
    suggested_resolution: Optional[str] = Field(default=None, max_length=4000)
    line_start: Optional[int] = Field(default=None, ge=1)
    line_end: Optional[int] = Field(default=None, ge=1)
    column_number: Optional[int] = Field(default=None, ge=1)
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class BugFindingUpdate(BaseModel):
    status: Optional[BugStatus] = None
    severity: Optional[BugSeverity] = None
    description: Optional[str] = Field(default=None, min_length=1, max_length=8000)
    dismissal_reason: Optional[str] = Field(default=None, max_length=1000)


class BugFindingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    analysis_id: int
    project_id: Optional[int] = None
    project_file_id: Optional[int]
    relative_path: Optional[str] = None
    language: Optional[str] = None
    title: str
    description: str
    severity: str
    category: str
    rule_id: Optional[str] = None
    detection_source: str = "Static Analysis"
    suggested_resolution: Optional[str] = None
    line_start: Optional[int]
    line_end: Optional[int]
    column_number: Optional[int] = None
    status: str
    dismissal_reason: Optional[str] = None
    confidence: Optional[float]
    created_at: datetime
    updated_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None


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
    project_id: Optional[int] = None
    project_name: Optional[str] = None
    project_file_id: Optional[int] = None
    relative_path: Optional[str] = None
    language: Optional[str] = None
    analysis_id: Optional[int] = None
    finding_title: Optional[str] = None
    finding_severity: Optional[str] = None
    finding_rule_id: Optional[str] = None
    finding_line_start: Optional[int] = None
    summary: str
    patch_diff: Optional[str]
    status: str
    verified_by_tests: bool
    original_sha256: Optional[str] = None
    proposed_sha256: Optional[str] = None
    explanation: Optional[str] = None
    expected_impact: Optional[str] = None
    potential_risks: Optional[str] = None
    verification_recommendations: Optional[str] = None
    generation_status: str = "generated"
    approval_status: str = "awaiting_approval"
    application_status: str = "not_applied"
    verification_status: str = "not_verified"
    verification_summary: Optional[str] = None
    error_message: Optional[str] = None
    applied_at: Optional[datetime] = None
    rolled_back_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class RepairGenerateRequest(BaseModel):
    project_id: int = Field(gt=0)
    file_id: int = Field(gt=0)
    analysis_id: int = Field(gt=0)
    finding_id: int = Field(gt=0)
    expected_sha256: Optional[str] = Field(
        default=None,
        min_length=64,
        max_length=64,
        pattern=r"^[0-9a-fA-F]{64}$",
    )


class RepairDecisionRequest(BaseModel):
    notes: Optional[str] = Field(default=None, max_length=2000)


class RepairApplyRequest(BaseModel):
    expected_original_sha256: str = Field(
        min_length=64,
        max_length=64,
        pattern=r"^[0-9a-fA-F]{64}$",
    )


class RepairRollbackRequest(BaseModel):
    expected_current_sha256: str = Field(
        min_length=64,
        max_length=64,
        pattern=r"^[0-9a-fA-F]{64}$",
    )
    notes: Optional[str] = Field(default=None, max_length=2000)


class RepairPreviewResponse(BaseModel):
    repair: RepairRead
    original_content: str
    proposed_content: str
    unified_diff: str
    added_lines: int
    removed_lines: int


class DetectedFindingBrief(BaseModel):
    rule_id: Optional[str] = None
    title: str
    description: str
    severity: str
    category: str
    line_start: Optional[int] = None
    detection_source: str


class RepairVerifyResponse(BaseModel):
    repair: RepairRead
    verification_status: Literal["passed", "failed", "inconclusive"]
    target_finding_resolved: bool
    remaining_findings_count: int
    findings: list[DetectedFindingBrief]
    summary: str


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
    total_users: int = Field(default=0, ge=0)
    active_bugs: int = Field(default=0, ge=0)
    resolved_bugs: int = Field(default=0, ge=0)
    recent_analyses: list[CodeAnalysisRead]


class ManagedFileCreateRequest(BaseModel):
    relative_path: str = Field(min_length=1, max_length=512)
    content: str = Field(default="", max_length=1024 * 1024)


class UploadedFileItem(BaseModel):
    relative_path: str = Field(min_length=1, max_length=512)
    content: str = Field(default="", max_length=1024 * 1024)


class FileUploadRequest(BaseModel):
    files: list[UploadedFileItem] = Field(min_length=1, max_length=200)


class FileUploadResponse(BaseModel):
    project_id: int
    uploaded_count: int = Field(ge=0)
    skipped_count: int = Field(ge=0)
    files: list[ProjectFileRead]
    errors: list[str] = Field(default_factory=list)


class FileContentResponse(BaseModel):
    id: int
    project_id: int
    relative_path: str
    language: Optional[str]
    size_bytes: int
    sha256_hash: str
    content: str


class FileContentUpdateRequest(BaseModel):
    content: str = Field(default="", max_length=1024 * 1024)
    expected_sha256: str = Field(
        min_length=64,
        max_length=64,
        pattern=r"^[0-9a-fA-F]{64}$",
    )
