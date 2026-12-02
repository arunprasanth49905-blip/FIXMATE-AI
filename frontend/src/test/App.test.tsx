import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from '../App';
import { ApiClientError, apiClient } from '../api/client';
import type {
  AIStatusResponse,
  AITestResponse,
  BugFindingRead,
  CodeAnalysisRead,
  DashboardOverviewResponse,
  FileScanResponse,
  HealthResponse,
  ProjectFileRead,
  ProjectRead,
  SystemInfoResponse,
} from '../types/api';

vi.mock('../api/client', async () => {
  const actual = await vi.importActual<typeof import('../api/client')>('../api/client');
  return {
    ...actual,
    apiClient: {
      getHealth: vi.fn(),
      getSystemInfo: vi.fn(),
      getAIStatus: vi.fn(),
      testAIConnection: vi.fn(),
      getSystemOverview: vi.fn(),
      listProjects: vi.fn(),
      createProject: vi.fn(),
      deleteProject: vi.fn(),
      listAnalyses: vi.fn(),
      listProjectFiles: vi.fn(),
      scanProjectFiles: vi.fn(),
      analyzeProject: vi.fn(),
      listAnalysisFindings: vi.fn(),
      listProjectFindings: vi.fn(),
    },
  };
});

const mockHealth: HealthResponse = {
  status: 'healthy',
  service: 'FIXMATE AI',
  version: '0.1.0',
  phase: 'Phase 1 - Foundation',
  uptime_seconds: 12.5,
  timestamp: '2026-12-02T12:00:00Z',
  database: {
    status: 'connected',
    engine: 'sqlite',
    sqlite_version: '3.45.0',
  },
};

const mockSystemInfo: SystemInfoResponse = {
  app_name: 'FIXMATE AI',
  version: '0.1.0',
  phase: 'Phase 1 - Foundation',
  environment: 'development',
  api_version: 'v1',
  python_version: '3.13.7',
  platform: 'Windows 11',
  database_engine: 'sqlite',
  cors_origins: ['http://localhost:5173'],
  capabilities: {
    bug_detection: 'coming_soon',
    autonomous_repair: 'coming_soon',
    project_management: 'available',
    gemini_diagnostics: 'available',
  },
};

const mockAIUnconfigured: AIStatusResponse = {
  provider: 'google-gemini',
  sdk: 'google-genai',
  sdk_available: true,
  configured: false,
  model: 'gemini-2.5-flash',
  status: 'not_configured',
  message: 'Gemini API key is not configured.',
  last_tested_at: null,
  last_test_success: null,
  last_test_error_code: null,
};

const mockEmptyOverview: DashboardOverviewResponse = {
  total_projects: 0,
  total_analyses: 0,
  total_open_findings: 0,
  total_repairs: 0,
  recent_analyses: [],
};

describe('FIXMATE AI Dashboard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders dashboard with connected backend and empty states', async () => {
    vi.mocked(apiClient.getHealth).mockResolvedValue(mockHealth);
    vi.mocked(apiClient.getSystemInfo).mockResolvedValue(mockSystemInfo);
    vi.mocked(apiClient.getAIStatus).mockResolvedValue(mockAIUnconfigured);
    vi.mocked(apiClient.getSystemOverview).mockResolvedValue(mockEmptyOverview);
    vi.mocked(apiClient.listProjects).mockResolvedValue([]);

    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId('topbar-backend-status')).toHaveTextContent('Backend Connected');
    });

    expect(screen.getByText('FIXMATE AI v0.1.0')).toBeInTheDocument();
    expect(screen.getByTestId('gemini-config-chip')).toHaveTextContent('Not Configured');
    expect(screen.getByText('No Projects Registered')).toBeInTheDocument();
    expect(screen.getByText('No Analysis Activity Yet')).toBeInTheDocument();
  });

  it('shows error state and retries backend connection', async () => {
    vi.mocked(apiClient.getHealth).mockRejectedValueOnce(
      new ApiClientError('Backend unreachable', null, 'NETWORK_UNREACHABLE')
    );
    vi.mocked(apiClient.getSystemInfo).mockRejectedValueOnce(
      new ApiClientError('Backend unreachable', null, 'NETWORK_UNREACHABLE')
    );
    vi.mocked(apiClient.getAIStatus).mockRejectedValueOnce(
      new ApiClientError('Backend unreachable', null, 'NETWORK_UNREACHABLE')
    );
    vi.mocked(apiClient.getSystemOverview).mockRejectedValueOnce(
      new ApiClientError('Backend unreachable', null, 'NETWORK_UNREACHABLE')
    );
    vi.mocked(apiClient.listProjects).mockRejectedValueOnce(
      new ApiClientError('Backend unreachable', null, 'NETWORK_UNREACHABLE')
    );

    render(<App />);

    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent('Backend unreachable');
    });
    expect(screen.getByTestId('topbar-backend-status')).toHaveTextContent('Backend Offline');

    vi.mocked(apiClient.getHealth).mockResolvedValueOnce(mockHealth);
    vi.mocked(apiClient.getSystemInfo).mockResolvedValueOnce(mockSystemInfo);
    vi.mocked(apiClient.getAIStatus).mockResolvedValueOnce(mockAIUnconfigured);
    vi.mocked(apiClient.getSystemOverview).mockResolvedValueOnce(mockEmptyOverview);
    vi.mocked(apiClient.listProjects).mockResolvedValueOnce([]);

    await userEvent.click(screen.getByRole('button', { name: /retry/i }));

    await waitFor(() => {
      expect(screen.getByTestId('topbar-backend-status')).toHaveTextContent('Backend Connected');
    });
  });

  it('runs Gemini connectivity test on button click and displays result', async () => {
    const configuredStatus: AIStatusResponse = {
      ...mockAIUnconfigured,
      configured: true,
      status: 'configured',
      message: 'Gemini API key is configured.',
    };
    const testSuccess: AITestResponse = {
      success: true,
      provider: 'google-gemini',
      model: 'gemini-2.5-flash',
      status: 'connected',
      error_code: null,
      message: "Successfully connected to Gemini model 'gemini-2.5-flash'.",
      latency_ms: 142.5,
      response_preview: 'OK',
      tested_at: '2026-12-02T12:00:05Z',
    };

    vi.mocked(apiClient.getHealth).mockResolvedValue(mockHealth);
    vi.mocked(apiClient.getSystemInfo).mockResolvedValue(mockSystemInfo);
    vi.mocked(apiClient.getAIStatus).mockResolvedValue(configuredStatus);
    vi.mocked(apiClient.getSystemOverview).mockResolvedValue(mockEmptyOverview);
    vi.mocked(apiClient.listProjects).mockResolvedValue([]);
    vi.mocked(apiClient.testAIConnection).mockResolvedValue(testSuccess);

    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId('gemini-config-chip')).toHaveTextContent('Configured');
    });

    await userEvent.click(screen.getByRole('button', { name: /test gemini connection/i }));

    await waitFor(() => {
      expect(screen.getByTestId('gemini-test-result')).toHaveTextContent('Connected (142.5 ms)');
    });
    expect(apiClient.testAIConnection).toHaveBeenCalledTimes(1);
  });

  it('navigates to Projects and registers a new project via API', async () => {
    const createdProject: ProjectRead = {
      id: 1,
      name: 'demo-repo',
      root_path: 'D:/repos/demo-repo',
      repository_url: null,
      language: 'Python',
      description: null,
      status: 'active',
      created_at: '2026-12-02T12:00:00Z',
      updated_at: '2026-12-02T12:00:00Z',
    };

    vi.mocked(apiClient.getHealth).mockResolvedValue(mockHealth);
    vi.mocked(apiClient.getSystemInfo).mockResolvedValue(mockSystemInfo);
    vi.mocked(apiClient.getAIStatus).mockResolvedValue(mockAIUnconfigured);
    vi.mocked(apiClient.getSystemOverview).mockResolvedValue(mockEmptyOverview);
    vi.mocked(apiClient.listProjects).mockResolvedValue([]);
    vi.mocked(apiClient.createProject).mockResolvedValue(createdProject);

    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId('topbar-backend-status')).toHaveTextContent('Backend Connected');
    });

    await userEvent.click(screen.getByRole('button', { name: /^projects$/i }));
    await userEvent.type(screen.getByLabelText(/project name/i), 'demo-repo');
    await userEvent.type(screen.getByLabelText(/root path/i), 'D:/repos/demo-repo');

    vi.mocked(apiClient.listProjects).mockResolvedValue([createdProject]);
    await userEvent.click(screen.getByRole('button', { name: /register project/i }));

    await waitFor(() => {
      expect(apiClient.createProject).toHaveBeenCalledTimes(1);
      expect(screen.getByText('demo-repo')).toBeInTheDocument();
    });
  });

  it('navigates to Coming Soon modules without fabricated data', async () => {
    vi.mocked(apiClient.getHealth).mockResolvedValue(mockHealth);
    vi.mocked(apiClient.getSystemInfo).mockResolvedValue(mockSystemInfo);
    vi.mocked(apiClient.getAIStatus).mockResolvedValue(mockAIUnconfigured);
    vi.mocked(apiClient.getSystemOverview).mockResolvedValue(mockEmptyOverview);
    vi.mocked(apiClient.listProjects).mockResolvedValue([]);

    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId('topbar-backend-status')).toHaveTextContent('Backend Connected');
    });

    await userEvent.click(screen.getByRole('button', { name: /code repairs/i }));
    expect(screen.getByText('Coming Soon — Phase 2')).toBeInTheDocument();
  });

  it('runs Code Analysis scan and views filtered Bug Detection findings', async () => {
    const project: ProjectRead = {
      id: 1,
      name: 'demo-repo',
      root_path: 'D:/FIXMATE-AI/workspaces/demo-repo',
      repository_url: null,
      language: 'Python',
      description: null,
      status: 'active',
      created_at: '2026-12-02T12:00:00Z',
      updated_at: '2026-12-02T12:00:00Z',
    };
    const fileItem: ProjectFileRead = {
      id: 10,
      project_id: 1,
      relative_path: 'app.py',
      file_name: 'app.py',
      extension: '.py',
      language: 'Python',
      size_bytes: 120,
      sha256_hash: 'a'.repeat(64),
      last_modified_at: '2026-12-02T12:00:00Z',
      indexed_at: '2026-12-02T12:00:00Z',
      status: 'active',
      last_analyzed_at: null,
      created_at: '2026-12-02T12:00:00Z',
    };
    const scanRes: FileScanResponse = {
      project_id: 1,
      status: 'completed',
      total_discovered: 1,
      indexed_files: 1,
      newly_added: 1,
      updated_files: 0,
      unchanged_files: 0,
      removed_files: 0,
      excluded_files: 0,
      failed_files: 0,
      scan_duration_ms: 5.2,
      supported_languages: ['Python'],
      warnings: [],
    };
    const analysisRes: CodeAnalysisRead = {
      id: 7,
      project_id: 1,
      status: 'completed',
      trigger_source: 'manual',
      gemini_status: 'unavailable',
      error_message: null,
      summary: 'Scanned 1 file(s), found 2 issue(s).',
      total_files_scanned: 1,
      total_findings: 2,
      started_at: '2026-12-02T12:00:01Z',
      completed_at: '2026-12-02T12:00:02Z',
      created_at: '2026-12-02T12:00:01Z',
    };
    const findings: BugFindingRead[] = [
      {
        id: 101,
        analysis_id: 7,
        project_id: 1,
        project_file_id: 10,
        relative_path: 'app.py',
        language: 'Python',
        title: 'Dangerous eval() call',
        description: 'eval() executes arbitrary code.',
        severity: 'critical',
        category: 'security',
        rule_id: 'PY003',
        detection_source: 'Static Analysis',
        suggested_resolution: 'Use ast.literal_eval.',
        line_start: 2,
        line_end: 2,
        column_number: 5,
        status: 'open',
        confidence: 0.95,
        created_at: '2026-12-02T12:00:02Z',
      },
      {
        id: 102,
        analysis_id: 7,
        project_id: 1,
        project_file_id: 10,
        relative_path: 'app.py',
        language: 'Python',
        title: 'Unused import os',
        description: 'os is unused.',
        severity: 'informational',
        category: 'dead-code',
        rule_id: 'PY006',
        detection_source: 'Static Analysis',
        suggested_resolution: 'Remove import.',
        line_start: 1,
        line_end: 1,
        column_number: 1,
        status: 'open',
        confidence: 0.8,
        created_at: '2026-12-02T12:00:02Z',
      },
    ];

    vi.mocked(apiClient.getHealth).mockResolvedValue(mockHealth);
    vi.mocked(apiClient.getSystemInfo).mockResolvedValue(mockSystemInfo);
    vi.mocked(apiClient.getAIStatus).mockResolvedValue(mockAIUnconfigured);
    vi.mocked(apiClient.getSystemOverview).mockResolvedValue(mockEmptyOverview);
    vi.mocked(apiClient.listProjects).mockResolvedValue([project]);
    vi.mocked(apiClient.listProjectFiles).mockResolvedValue([fileItem]);
    vi.mocked(apiClient.listAnalyses).mockResolvedValue([]);
    vi.mocked(apiClient.scanProjectFiles).mockResolvedValue(scanRes);
    vi.mocked(apiClient.analyzeProject).mockResolvedValue(analysisRes);
    vi.mocked(apiClient.listAnalysisFindings).mockResolvedValue(findings);

    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId('topbar-backend-status')).toHaveTextContent('Backend Connected');
    });

    await userEvent.click(screen.getByRole('button', { name: /code analysis/i }));
    await userEvent.click(screen.getByRole('button', { name: /scan project files/i }));

    await waitFor(() => {
      expect(screen.getByTestId('scan-summary')).toHaveTextContent('Indexed 1 file(s)');
    });

    vi.mocked(apiClient.listAnalyses).mockResolvedValue([analysisRes]);
    await userEvent.click(screen.getByRole('button', { name: /start analysis/i }));

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /view findings/i })).toBeInTheDocument();
    });

    await userEvent.click(screen.getByRole('button', { name: /view findings/i }));

    await waitFor(() => {
      expect(screen.getByTestId('findings-total')).toHaveTextContent('2');
    });

    await userEvent.selectOptions(screen.getByLabelText(/filter by severity/i), 'critical');
    expect(screen.getByText('Findings (1)')).toBeInTheDocument();
  });
});
