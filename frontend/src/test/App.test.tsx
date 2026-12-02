import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from '../App';
import { ApiClientError, apiClient } from '../api/client';
import type {
  AIStatusResponse,
  AITestResponse,
  DashboardOverviewResponse,
  HealthResponse,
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

    await userEvent.click(screen.getByRole('button', { name: /bug detection/i }));
    expect(screen.getByText('Coming Soon — Phase 2')).toBeInTheDocument();
  });
});
