import type {
  AIStatusResponse,
  AITestResponse,
  AnalyzeProjectRequest,
  BugFindingRead,
  CodeAnalysisRead,
  DashboardOverviewResponse,
  FileContentResponse,
  FileContentUpdateRequest,
  FileScanResponse,
  FileUploadRequest,
  FileUploadResponse,
  HealthResponse,
  ManagedFileCreateRequest,
  ProjectCreate,
  ProjectFileRead,
  ProjectRead,
  ProjectUpdate,
  SystemInfoResponse,
} from '../types/api';

const DEFAULT_API_BASE_URL = 'http://localhost:8001/api/v1';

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
    return configured.trim().replace(/\/+$/, '');
  }
  return DEFAULT_API_BASE_URL;
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${getApiBaseUrl()}${path}`;
  let response: Response;

  try {
    response = await fetch(url, {
      ...init,
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        ...(init?.headers ?? {}),
      },
    });
  } catch {
    throw new ApiClientError(
      'Unable to reach the FIXMATE AI backend server. Ensure FastAPI is running on port 8001.',
      null,
      'NETWORK_UNREACHABLE'
    );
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
  listAnalyses: (projectId?: number): Promise<CodeAnalysisRead[]> =>
    requestJson<CodeAnalysisRead[]>(
      projectId !== undefined ? `/analyses?project_id=${projectId}` : '/analyses'
    ),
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
};
