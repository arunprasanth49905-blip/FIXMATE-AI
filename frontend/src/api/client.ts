import type {
  AIStatusResponse,
  AITestResponse,
  AdminUserRead,
  AnalyzeProjectRequest,
  AuthSessionResponse,
  BugFindingRead,
  CodeAnalysisRead,
  DashboardOverviewResponse,
  FileContentResponse,
  FileContentUpdateRequest,
  FileScanResponse,
  FileUploadRequest,
  FileUploadResponse,
  HealthResponse,
  LoginRequest,
  ManagedFileCreateRequest,
  ProjectCreate,
  ProjectFileRead,
  ProjectRead,
  ProjectUpdate,
  RegisterRequest,
  RepairApplyRequest,
  RepairDecisionRequest,
  RepairGenerateRequest,
  RepairHistoryRead,
  RepairPreviewResponse,
  RepairRead,
  RepairRollbackRequest,
  RepairVerifyResponse,
  SystemInfoResponse,
  UserDashboardResponse,
  UserRead,
} from '../types/api';

const DEFAULT_DEV_API_BASE_URL = 'http://localhost:8001/api/v1';

let inMemoryCsrfToken = '';

export function setInMemoryCsrfToken(token: string): void {
  inMemoryCsrfToken = token.trim();
}

export function clearInMemoryCsrfToken(): void {
  inMemoryCsrfToken = '';
}

export class ApiClientError extends Error {
  public readonly status: number | null;
  public readonly code: string;

  constructor(message: string, status: number | null = null, code = 'API_ERROR') {
    super(message);
    this.name = 'ApiClientError';
    this.status = status;
    this.code = code;
  }
}

export function getApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL;
  if (typeof configured === 'string' && configured.trim().length > 0) {
    const trimmed = configured.trim().replace(/\/+$/, '');
    if (import.meta.env.PROD && /^https?:\/\/(localhost|127\.0\.0\.1)(:|\/|$)/i.test(trimmed)) {
      throw new ApiClientError(
        'Production VITE_API_BASE_URL must not target localhost.',
        null,
        'CONFIGURATION_ERROR'
      );
    }
    return trimmed;
  }
  if (import.meta.env.PROD) {
    return '/api/v1';
  }
  return DEFAULT_DEV_API_BASE_URL;
}

function getCsrfCookie(): string {
  if (typeof document === 'undefined') return '';
  const match = document.cookie
    .split(';')
    .map((c) => c.trim())
    .find((c) => c.startsWith('fixmate_csrf_token='));
  return match ? decodeURIComponent(match.split('=')[1] ?? '') : '';
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${getApiBaseUrl()}${path}`;
  let response: Response;
  const method = (init?.method ?? 'GET').toUpperCase();
  const csrf = !['GET', 'HEAD', 'OPTIONS'].includes(method)
    ? inMemoryCsrfToken || getCsrfCookie()
    : '';

  try {
    response = await fetch(url, {
      ...init,
      credentials: 'include',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        ...(csrf ? { 'X-CSRF-Token': csrf } : {}),
        ...(init?.headers ?? {}),
      },
    });
  } catch {
    throw new ApiClientError(
      import.meta.env.PROD
        ? 'Unable to reach the FIXMATE AI backend server. It may be waking up or temporarily unavailable.'
        : 'Unable to reach the FIXMATE AI backend server. Ensure FastAPI is running on port 8001.',
      null,
      'NETWORK_UNREACHABLE'
    );
  }

  const headerCsrf = response.headers?.get?.('X-CSRF-Token');
  if (headerCsrf) {
    inMemoryCsrfToken = headerCsrf.trim();
  }

  if (response.status === 401) {
    clearInMemoryCsrfToken();
  }

  if (response.status === 204) {
    return undefined as T;
  }

  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    if (!response.ok) {
      throw new ApiClientError(
        `Backend returned HTTP ${response.status} with an unreadable body.`,
        response.status,
        `HTTP_${response.status}`
      );
    }
  }

  if (!response.ok) {
    const errorObj =
      payload && typeof payload === 'object' && 'error' in payload
        ? (payload as { error?: { message?: string; code?: string } }).error
        : undefined;
    throw new ApiClientError(
      errorObj?.message || `Request failed with HTTP ${response.status}`,
      response.status,
      errorObj?.code || `HTTP_${response.status}`
    );
  }

  return payload as T;
}

export const apiClient = {
  getHealth: (): Promise<HealthResponse> => requestJson<HealthResponse>('/health'),
  getSystemInfo: (): Promise<SystemInfoResponse> => requestJson<SystemInfoResponse>('/system/info'),
  getAIStatus: (): Promise<AIStatusResponse> => requestJson<AIStatusResponse>('/system/ai-status'),
  testAIConnection: (): Promise<AITestResponse> =>
    requestJson<AITestResponse>('/system/ai-test', { method: 'POST' }),
  getSystemOverview: (): Promise<DashboardOverviewResponse> =>
    requestJson<DashboardOverviewResponse>('/system/overview'),
  listProjects: (): Promise<ProjectRead[]> => requestJson<ProjectRead[]>('/projects'),
  createProject: (payload: ProjectCreate): Promise<ProjectRead> =>
    requestJson<ProjectRead>('/projects', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateProject: (projectId: number, payload: ProjectUpdate): Promise<ProjectRead> =>
    requestJson<ProjectRead>(`/projects/${projectId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  deleteProject: (projectId: number): Promise<void> =>
    requestJson<void>(`/projects/${projectId}`, { method: 'DELETE' }),
  createManagedFile: (
    projectId: number,
    payload: ManagedFileCreateRequest
  ): Promise<ProjectFileRead> =>
    requestJson<ProjectFileRead>(`/projects/${projectId}/files/create`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  uploadManagedFiles: (
    projectId: number,
    payload: FileUploadRequest
  ): Promise<FileUploadResponse> =>
    requestJson<FileUploadResponse>(`/projects/${projectId}/files/upload`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  readProjectFileContent: (projectId: number, fileId: number): Promise<FileContentResponse> =>
    requestJson<FileContentResponse>(`/projects/${projectId}/files/${fileId}/content`),
  updateProjectFileContent: (
    projectId: number,
    fileId: number,
    payload: FileContentUpdateRequest
  ): Promise<FileContentResponse> =>
    requestJson<FileContentResponse>(`/projects/${projectId}/files/${fileId}/content`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  deleteProjectFile: (projectId: number, fileId: number): Promise<void> =>
    requestJson<void>(`/projects/${projectId}/files/${fileId}`, { method: 'DELETE' }),
  listAnalyses: (
    projectId?: number,
    options?: { onlyWithFindings?: boolean }
  ): Promise<CodeAnalysisRead[]> => {
    const params = new URLSearchParams();
    if (projectId !== undefined) params.set('project_id', String(projectId));
    if (options?.onlyWithFindings) params.set('only_with_findings', 'true');
    const qs = params.toString();
    return requestJson<CodeAnalysisRead[]>(qs ? `/analyses?${qs}` : '/analyses');
  },
  listProjectFiles: (projectId: number): Promise<ProjectFileRead[]> =>
    requestJson<ProjectFileRead[]>(`/projects/${projectId}/files`),
  scanProjectFiles: (projectId: number): Promise<FileScanResponse> =>
    requestJson<FileScanResponse>(`/projects/${projectId}/scan-files`, { method: 'POST' }),
  analyzeProject: (
    projectId: number,
    payload: AnalyzeProjectRequest = { use_gemini: true }
  ): Promise<CodeAnalysisRead> =>
    requestJson<CodeAnalysisRead>(`/projects/${projectId}/analyze`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  listAnalysisFindings: (analysisId: number): Promise<BugFindingRead[]> =>
    requestJson<BugFindingRead[]>(`/analyses/${analysisId}/findings`),
  listProjectFindings: (projectId: number): Promise<BugFindingRead[]> =>
    requestJson<BugFindingRead[]>(`/projects/${projectId}/findings`),
  updateFinding: (
    findingId: number,
    payload: { status?: string; dismissal_reason?: string | null }
  ): Promise<BugFindingRead> =>
    requestJson<BugFindingRead>(`/findings/${findingId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  generateRepair: (payload: RepairGenerateRequest): Promise<RepairRead> =>
    requestJson<RepairRead>('/repairs/generate', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  listRepairs: (options?: {
    projectId?: number;
    fileId?: number;
    findingId?: number;
    approvalStatus?: string;
    applicationStatus?: string;
    verificationStatus?: string;
  }): Promise<RepairRead[]> => {
    const params = new URLSearchParams();
    if (options?.projectId !== undefined) params.set('project_id', String(options.projectId));
    if (options?.fileId !== undefined) params.set('file_id', String(options.fileId));
    if (options?.findingId !== undefined) params.set('finding_id', String(options.findingId));
    if (options?.approvalStatus) params.set('approval_status', options.approvalStatus);
    if (options?.applicationStatus) params.set('application_status', options.applicationStatus);
    if (options?.verificationStatus) params.set('verification_status', options.verificationStatus);
    const qs = params.toString();
    return requestJson<RepairRead[]>(qs ? `/repairs?${qs}` : '/repairs');
  },
  getRepair: (repairId: number): Promise<RepairRead> =>
    requestJson<RepairRead>(`/repairs/${repairId}`),
  getRepairPreview: (repairId: number): Promise<RepairPreviewResponse> =>
    requestJson<RepairPreviewResponse>(`/repairs/${repairId}/preview`),
  approveRepair: (repairId: number, payload?: RepairDecisionRequest): Promise<RepairRead> =>
    requestJson<RepairRead>(`/repairs/${repairId}/approve`, {
      method: 'POST',
      body: JSON.stringify(payload ?? {}),
    }),
  rejectRepair: (repairId: number, payload?: RepairDecisionRequest): Promise<RepairRead> =>
    requestJson<RepairRead>(`/repairs/${repairId}/reject`, {
      method: 'POST',
      body: JSON.stringify(payload ?? {}),
    }),
  applyRepair: (repairId: number, payload: RepairApplyRequest): Promise<RepairRead> =>
    requestJson<RepairRead>(`/repairs/${repairId}/apply`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  verifyRepair: (repairId: number): Promise<RepairVerifyResponse> =>
    requestJson<RepairVerifyResponse>(`/repairs/${repairId}/verify`, {
      method: 'POST',
    }),
  rollbackRepair: (repairId: number, payload: RepairRollbackRequest): Promise<RepairRead> =>
    requestJson<RepairRead>(`/repairs/${repairId}/rollback`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  listRepairHistory: (repairId: number): Promise<RepairHistoryRead[]> =>
    requestJson<RepairHistoryRead[]>(`/repairs/${repairId}/history`),
  register: (payload: RegisterRequest): Promise<UserRead> =>
    requestJson<UserRead>('/auth/register', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  login: async (payload: LoginRequest): Promise<AuthSessionResponse> => {
    const session = await requestJson<AuthSessionResponse>('/auth/login', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    if (session.csrf_token) {
      setInMemoryCsrfToken(session.csrf_token);
    }
    return session;
  },
  logout: async (): Promise<void> => {
    try {
      await requestJson<void>('/auth/logout', { method: 'POST' });
    } finally {
      clearInMemoryCsrfToken();
    }
  },
  getMe: (): Promise<UserRead> => requestJson<UserRead>('/auth/me'),
  getUserDashboard: (): Promise<UserDashboardResponse> =>
    requestJson<UserDashboardResponse>('/users/me/dashboard'),
  listAdminUsers: (q?: string): Promise<AdminUserRead[]> => {
    const qs = q && q.trim() ? `?q=${encodeURIComponent(q.trim())}` : '';
    return requestJson<AdminUserRead[]>(`/admin/users${qs}`);
  },
  updateAdminUserStatus: (userId: number, isActive: boolean): Promise<AdminUserRead> =>
    requestJson<AdminUserRead>(`/admin/users/${userId}/status`, {
      method: 'PATCH',
      body: JSON.stringify({ is_active: isActive }),
    }),
};
