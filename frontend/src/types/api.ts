export type NavSectionId =
  | 'dashboard'
  | 'projects'
  | 'code-analysis'
  | 'bug-detection'
  | 'code-repairs'
  | 'analytics'
  | 'history'
  | 'settings';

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
  created_at: string;
  updated_at: string;
}

export interface ProjectCreate {
  name: string;
  root_path: string;
  repository_url?: string | null;
  language?: string | null;
  description?: string | null;
}

export interface CodeAnalysisRead {
  id: number;
  project_id: number;
  status: string;
  trigger_source: string;
  summary: string | null;
  total_files_scanned: number;
  total_findings: number;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface DashboardOverviewResponse {
  total_projects: number;
  total_analyses: number;
  total_open_findings: number;
  total_repairs: number;
  recent_analyses: CodeAnalysisRead[];
}
