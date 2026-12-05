export type UserRole = 'admin' | 'user';

export type NavSectionId =
  | 'dashboard'
  | 'projects'
  | 'code-analysis'
  | 'bug-detection'
  | 'code-repairs'
  | 'analytics'
  | 'users'
  | 'settings';

export interface UserRead {
  id: number;
  full_name: string;
  email: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
}

export interface RegisterRequest {
  full_name: string;
  email: string;
  password: string;
  confirm_password: string;
}

export interface LoginRequest {
  email: string;
  password: string;
  remember_me?: boolean;
}

export interface AuthSessionResponse {
  user: UserRead;
  expires_in: number;
  csrf_token?: string | null;
}

export interface AdminUserRead extends UserRead {
  project_count: number;
}

export type BugFindingStatus = 'open' | 'in_progress' | 'resolved' | 'reopened' | 'dismissed';

export interface UserDashboardResponse {
  user: UserRead;
  total_projects: number;
  total_analyses: number;
  total_detected_issues: number;
  active_bugs?: number;
  resolved_bugs?: number;
  in_progress_bugs?: number;
  reopened_bugs?: number;
  dismissed_bugs?: number;
  severity_counts: Record<string, number>;
  total_repairs: number;
  pending_approvals: number;
  applied_repairs: number;
  verified_repairs: number;
  rolled_back_repairs: number;
  projects: ProjectRead[];
  recent_analyses: CodeAnalysisRead[];
  recent_repairs: RepairRead[];
  recent_findings?: BugFindingRead[];
}

export interface NavItem {
  id: NavSectionId;
  label: string;
  phase: 1 | 2;
}

export interface DatabaseHealth {
  status: 'connected' | 'degraded' | 'error';
  engine: string;
  sqlite_version: string;
  error?: string | null;
}

export interface HealthResponse {
  status: 'healthy' | 'degraded';
  service: string;
  version: string;
  phase: string;
  uptime_seconds: number;
  timestamp: string;
  database: DatabaseHealth;
}

export interface SystemCapabilities {
  bug_detection: 'coming_soon' | 'available';
  autonomous_repair: 'coming_soon' | 'available';
  project_management: 'coming_soon' | 'available';
  gemini_diagnostics: 'available';
}

export interface SystemInfoResponse {
  app_name: string;
  version: string;
  phase: string;
  environment: string;
  api_version: string;
  python_version: string;
  platform: string;
  database_engine: string;
  cors_origins: string[];
  capabilities: SystemCapabilities;
}

export interface AIStatusResponse {
  provider: string;
  sdk: string;
  sdk_available: boolean;
  configured: boolean;
  model: string;
  status: 'configured' | 'not_configured';
  message: string;
  last_tested_at: string | null;
  last_test_success: boolean | null;
  last_test_error_code: string | null;
}

export interface AITestResponse {
  success: boolean;
  provider: string;
  model: string;
  status:
    | 'connected'
    | 'not_configured'
    | 'invalid_key'
    | 'model_unavailable'
    | 'quota_exceeded'
    | 'timeout'
    | 'network_error'
    | 'error';
  error_code: string | null;
  message: string;
  latency_ms: number | null;
  response_preview: string | null;
  tested_at: string;
}

export interface ProjectRead {
  id: number;
  name: string;
  root_path: string;
  repository_url: string | null;
  language: string | null;
  description: string | null;
  status: string;
  file_count: number;
  created_at: string;
  updated_at: string;
}

export interface ProjectCreate {
  name: string;
  root_path?: string | null;
  repository_url?: string | null;
  language?: string | null;
  description?: string | null;
}

export interface ProjectUpdate {
  name?: string;
  language?: string | null;
  description?: string | null;
  status?: 'active' | 'archived';
}

export interface ManagedFileCreateRequest {
  relative_path: string;
  content: string;
}

export interface UploadedFileItem {
  relative_path: string;
  content: string;
}

export interface FileUploadRequest {
  files: UploadedFileItem[];
}

export interface FileUploadResponse {
  project_id: number;
  uploaded_count: number;
  skipped_count: number;
  files: ProjectFileRead[];
  errors: string[];
}

export interface FileContentResponse {
  id: number;
  project_id: number;
  relative_path: string;
  language: string | null;
  size_bytes: number;
  sha256_hash: string;
  content: string;
}

export interface FileContentUpdateRequest {
  content: string;
  expected_sha256: string;
}

export interface CodeAnalysisRead {
  id: number;
  project_id: number;
  status: string;
  trigger_source: string;
  gemini_status: string;
  error_message: string | null;
  summary: string | null;
  total_files_scanned: number;
  total_findings: number;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface ProjectFileRead {
  id: number;
  project_id: number;
  relative_path: string;
  file_name: string | null;
  extension: string | null;
  language: string | null;
  size_bytes: number;
  sha256_hash: string | null;
  last_modified_at: string | null;
  indexed_at: string | null;
  status: string;
  last_analyzed_at: string | null;
  created_at: string;
}

export interface FileScanResponse {
  project_id: number;
  status: 'completed' | 'partial';
  total_discovered: number;
  indexed_files: number;
  newly_added: number;
  updated_files: number;
  unchanged_files: number;
  removed_files: number;
  excluded_files: number;
  failed_files: number;
  scan_duration_ms: number;
  supported_languages: string[];
  warnings: string[];
}

export interface AnalyzeProjectRequest {
  use_gemini: boolean;
  file_ids?: number[] | null;
}

export interface BugFindingRead {
  id: number;
  analysis_id: number;
  project_id: number | null;
  project_file_id: number | null;
  relative_path: string | null;
  language: string | null;
  title: string;
  description: string;
  severity: 'critical' | 'high' | 'medium' | 'low' | 'informational' | string;
  category: string;
  rule_id: string | null;
  detection_source: string;
  suggested_resolution: string | null;
  line_start: number | null;
  line_end: number | null;
  column_number: number | null;
  status: BugFindingStatus | string;
  dismissal_reason?: string | null;
  confidence: number | null;
  created_at: string;
  updated_at?: string | null;
  resolved_at?: string | null;
}

export interface RepairRead {
  id: number;
  bug_finding_id: number;
  project_id: number | null;
  project_name: string | null;
  project_file_id: number | null;
  relative_path: string | null;
  language: string | null;
  analysis_id: number | null;
  finding_title: string | null;
  finding_severity: string | null;
  finding_rule_id: string | null;
  finding_line_start: number | null;
  summary: string;
  patch_diff: string | null;
  status: string;
  verified_by_tests: boolean;
  original_sha256: string | null;
  proposed_sha256: string | null;
  explanation: string | null;
  expected_impact: string | null;
  potential_risks: string | null;
  verification_recommendations: string | null;
  generation_status: string;
  approval_status: 'awaiting_approval' | 'approved' | 'rejected' | string;
  application_status: 'not_applied' | 'applying' | 'applied' | 'apply_failed' | 'rolled_back' | string;
  verification_status: 'not_verified' | 'passed' | 'failed' | 'inconclusive' | string;
  verification_summary: string | null;
  error_message: string | null;
  applied_at: string | null;
  rolled_back_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface RepairGenerateRequest {
  project_id: number;
  file_id: number;
  analysis_id: number;
  finding_id: number;
  expected_sha256?: string | null;
}

export interface RepairDecisionRequest {
  notes?: string | null;
}

export interface RepairApplyRequest {
  expected_original_sha256: string;
}

export interface RepairRollbackRequest {
  expected_current_sha256: string;
  notes?: string | null;
}

export interface RepairPreviewResponse {
  repair: RepairRead;
  original_content: string;
  proposed_content: string;
  unified_diff: string;
  added_lines: number;
  removed_lines: number;
}

export interface DetectedFindingBrief {
  rule_id: string | null;
  title: string;
  description: string;
  severity: string;
  category: string;
  line_start: number | null;
  detection_source: string;
}

export interface RepairVerifyResponse {
  repair: RepairRead;
  verification_status: 'passed' | 'failed' | 'inconclusive';
  target_finding_resolved: boolean;
  remaining_findings_count: number;
  findings: DetectedFindingBrief[];
  summary: string;
}

export interface RepairHistoryRead {
  id: number;
  repair_id: number;
  action: string;
  previous_status: string | null;
  new_status: string;
  notes: string | null;
  created_at: string;
}

export interface DashboardOverviewResponse {
  total_projects: number;
  total_analyses: number;
  total_open_findings: number;
  total_repairs: number;
  total_users?: number;
  active_bugs?: number;
  resolved_bugs?: number;
  recent_analyses: CodeAnalysisRead[];
}
