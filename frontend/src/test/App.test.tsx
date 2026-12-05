import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from '../App';

vi.mock('../components/monacoSetup', () => ({
  ensureLocalMonacoConfigured: vi.fn(),
}));

vi.mock('@monaco-editor/react', () => ({
  default: ({
    value,
    onChange,
  }: {
    value?: string;
    onChange?: (val: string | undefined) => void;
  }) => (
    <textarea
      data-testid="monaco-editor-input"
      aria-label="Code editor"
      value={value ?? ''}
      onChange={(e) => onChange?.(e.target.value)}
    />
  ),
}));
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
  RepairPreviewResponse,
  RepairRead,
  RepairVerifyResponse,
  SystemInfoResponse,
  UserRead,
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
      updateProject: vi.fn(),
      deleteProject: vi.fn(),
      listAnalyses: vi.fn(),
      listProjectFiles: vi.fn(),
      createManagedFile: vi.fn(),
      uploadManagedFiles: vi.fn(),
      readProjectFileContent: vi.fn(),
      updateProjectFileContent: vi.fn(),
      deleteProjectFile: vi.fn(),
      scanProjectFiles: vi.fn(),
      analyzeProject: vi.fn(),
      listAnalysisFindings: vi.fn(),
      listProjectFindings: vi.fn(),
      generateRepair: vi.fn(),
      listRepairs: vi.fn(),
      getRepair: vi.fn(),
      getRepairPreview: vi.fn(),
      approveRepair: vi.fn(),
      rejectRepair: vi.fn(),
      applyRepair: vi.fn(),
      verifyRepair: vi.fn(),
      rollbackRepair: vi.fn(),
      listRepairHistory: vi.fn(),
      register: vi.fn(),
      login: vi.fn(),
      logout: vi.fn(),
      getMe: vi.fn(),
      getUserDashboard: vi.fn(),
      listAdminUsers: vi.fn(),
      updateAdminUserStatus: vi.fn(),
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

const mockAdminUser: UserRead = {
  id: 1,
  full_name: 'System Administrator',
  email: 'admin@fixmate.local',
  role: 'admin',
  is_active: true,
  created_at: '2026-12-01T10:00:00Z',
};

describe('FIXMATE AI Dashboard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.getMe).mockResolvedValue(mockAdminUser);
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

  it('navigates to Projects Directory, creates project without Root Path, and manages files', async () => {
    const createdProject: ProjectRead = {
      id: 1,
      name: 'demo-repo',
      root_path: 'D:/FIXMATE-AI/workspaces/demo-repo-12345678',
      repository_url: null,
      language: 'Python',
      description: 'Demo managed repo',
      status: 'active',
      file_count: 0,
      created_at: '2026-12-02T12:00:00Z',
      updated_at: '2026-12-02T12:00:00Z',
    };
    const createdFile: ProjectFileRead = {
      id: 11,
      project_id: 1,
      relative_path: 'main.py',
      file_name: 'main.py',
      extension: '.py',
      language: 'Python',
      size_bytes: 16,
      sha256_hash: 'b'.repeat(64),
      last_modified_at: '2026-12-02T12:00:00Z',
      indexed_at: '2026-12-02T12:00:00Z',
      status: 'active',
      last_analyzed_at: null,
      created_at: '2026-12-02T12:00:00Z',
    };

    vi.mocked(apiClient.getHealth).mockResolvedValue(mockHealth);
    vi.mocked(apiClient.getSystemInfo).mockResolvedValue(mockSystemInfo);
    vi.mocked(apiClient.getAIStatus).mockResolvedValue(mockAIUnconfigured);
    vi.mocked(apiClient.getSystemOverview).mockResolvedValue(mockEmptyOverview);
    vi.mocked(apiClient.listProjects).mockResolvedValue([]);
    vi.mocked(apiClient.createProject).mockResolvedValue(createdProject);
    vi.mocked(apiClient.listProjectFiles).mockResolvedValue([]);
    vi.mocked(apiClient.createManagedFile).mockResolvedValue(createdFile);
    vi.mocked(apiClient.readProjectFileContent).mockResolvedValue({
      id: 11,
      project_id: 1,
      relative_path: 'main.py',
      language: 'Python',
      size_bytes: 0,
      sha256_hash: 'b'.repeat(64),
      content: '',
    });

    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId('topbar-backend-status')).toHaveTextContent('Backend Connected');
    });

    await userEvent.click(screen.getByRole('button', { name: /^projects$/i }));
    expect(screen.getByText('Projects Directory')).toBeInTheDocument();

    // Open New Project modal and verify Root Path is NOT present
    await userEvent.click(screen.getByRole('button', { name: /\+ new project/i }));
    expect(screen.queryByText(/root path/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /browse/i })).not.toBeInTheDocument();

    await userEvent.type(screen.getByLabelText(/project name/i), 'demo-repo');
    vi.mocked(apiClient.listProjects).mockResolvedValue([createdProject]);
    await userEvent.click(screen.getByRole('button', { name: /^create project$/i }));

    await waitFor(() => {
      expect(apiClient.createProject).toHaveBeenCalledWith({
        name: 'demo-repo',
        description: null,
        language: 'Python',
      });
      expect(screen.getByText('demo-repo')).toBeInTheDocument();
    });

    // Open project workspace and create a new file
    await userEvent.click(screen.getByRole('button', { name: /^open$/i }));
    await userEvent.click(screen.getByRole('button', { name: /new file/i }));
    await userEvent.type(screen.getByLabelText(/file name/i), 'main.py');

    vi.mocked(apiClient.listProjectFiles).mockResolvedValue([createdFile]);
    await userEvent.click(screen.getByRole('button', { name: /^create file$/i }));

    await waitFor(() => {
      expect(apiClient.createManagedFile).toHaveBeenCalledWith(1, {
        relative_path: 'main.py',
        content: '',
      });
      expect(screen.getByTestId('monaco-editor-input')).toBeInTheDocument();
    });
  });

  it('edits and saves an existing file, handles Ctrl+S, unsaved guard, and stale conflict', async () => {
    const project: ProjectRead = {
      id: 1,
      name: 'editor-repo',
      root_path: 'D:/FIXMATE-AI/workspaces/editor-repo',
      repository_url: null,
      language: 'Python',
      description: null,
      status: 'active',
      file_count: 1,
      created_at: '2026-12-02T12:00:00Z',
      updated_at: '2026-12-02T12:00:00Z',
    };
    const fileItem: ProjectFileRead = {
      id: 21,
      project_id: 1,
      relative_path: 'app.py',
      file_name: 'app.py',
      extension: '.py',
      language: 'Python',
      size_bytes: 9,
      sha256_hash: 'a'.repeat(64),
      last_modified_at: '2026-12-02T12:00:00Z',
      indexed_at: '2026-12-02T12:00:00Z',
      status: 'active',
      last_analyzed_at: null,
      created_at: '2026-12-02T12:00:00Z',
    };

    vi.mocked(apiClient.getHealth).mockResolvedValue(mockHealth);
    vi.mocked(apiClient.getSystemInfo).mockResolvedValue(mockSystemInfo);
    vi.mocked(apiClient.getAIStatus).mockResolvedValue(mockAIUnconfigured);
    vi.mocked(apiClient.getSystemOverview).mockResolvedValue(mockEmptyOverview);
    vi.mocked(apiClient.listProjects).mockResolvedValue([project]);
    vi.mocked(apiClient.listProjectFiles).mockResolvedValue([fileItem]);
    vi.mocked(apiClient.readProjectFileContent).mockResolvedValue({
      id: 21,
      project_id: 1,
      relative_path: 'app.py',
      language: 'Python',
      size_bytes: 9,
      sha256_hash: 'a'.repeat(64),
      content: 'print(1)\n',
    });

    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId('topbar-backend-status')).toHaveTextContent('Backend Connected');
    });

    await userEvent.click(screen.getByRole('button', { name: /^projects$/i }));
    await userEvent.click(screen.getByRole('button', { name: /^open$/i }));
    await userEvent.click(await screen.findByText('app.py'));

    const editor = await screen.findByTestId('monaco-editor-input');
    expect(editor).toHaveValue('print(1)\n');
    expect(screen.getByTestId('editor-dirty-indicator')).toHaveTextContent('Saved');
    expect(screen.getByRole('button', { name: /^save$/i })).toBeDisabled();

    // Edit content -> dirty indicator & Save enabled
    await userEvent.type(editor, 'x');
    expect(screen.getByTestId('editor-dirty-indicator')).toHaveTextContent('Unsaved');
    expect(screen.getByRole('button', { name: /^save$/i })).toBeEnabled();

    // Unsaved changes warning on closing tab
    await userEvent.click(screen.getByRole('button', { name: /close app\.py/i }));
    expect(screen.getByText('Unsaved Changes')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /^cancel$/i }));

    // Stale conflict on Ctrl+S
    vi.mocked(apiClient.updateProjectFileContent).mockRejectedValueOnce(
      new ApiClientError('File has been modified since it was loaded.', 409, 'STALE_FILE_CONFLICT')
    );
    await userEvent.keyboard('{Control>}s{/Control}');
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /reload latest/i })).toBeInTheDocument();
    });

    // Retry Save succeeds
    vi.mocked(apiClient.updateProjectFileContent).mockResolvedValueOnce({
      id: 21,
      project_id: 1,
      relative_path: 'app.py',
      language: 'Python',
      size_bytes: 10,
      sha256_hash: 'c'.repeat(64),
      content: 'print(1)\nx',
    });
    await userEvent.click(screen.getByRole('button', { name: /retry save/i }));

    await waitFor(() => {
      expect(screen.getByTestId('editor-dirty-indicator')).toHaveTextContent('Saved');
    });
  });

  it('omits History and Soon badge from sidebar and navigates all 7 active modules accurately', async () => {
    vi.mocked(apiClient.getHealth).mockResolvedValue(mockHealth);
    vi.mocked(apiClient.getSystemInfo).mockResolvedValue(mockSystemInfo);
    vi.mocked(apiClient.getAIStatus).mockResolvedValue(mockAIUnconfigured);
    vi.mocked(apiClient.getSystemOverview).mockResolvedValue(mockEmptyOverview);
    vi.mocked(apiClient.listProjects).mockResolvedValue([]);
    vi.mocked(apiClient.listAnalyses).mockResolvedValue([]);
    vi.mocked(apiClient.listRepairs).mockResolvedValue([]);

    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId('topbar-backend-status')).toHaveTextContent('Backend Connected');
    });

    expect(screen.queryByRole('button', { name: /history/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/^soon$/i)).not.toBeInTheDocument();

    for (const label of [
      /^dashboard$/i,
      /^projects$/i,
      /^code analysis$/i,
      /^bug detection$/i,
      /^code repairs$/i,
      /^analytics$/i,
      /^settings$/i,
    ]) {
      const btn = screen.getByRole('button', { name: label });
      expect(btn).toBeInTheDocument();
      await userEvent.click(btn);
    }

    expect(screen.getByText('Environment & API Configuration')).toBeInTheDocument();
    expect(screen.getByText('AI Security Policy')).toBeInTheDocument();
    expect(screen.queryByText('Coming Soon — Phase 2')).not.toBeInTheDocument();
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
      file_count: 1,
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

  it('supports Projects Directory search, sorting, and file upload', async () => {
    const pAlpha: ProjectRead = {
      id: 1,
      name: 'Alpha API',
      root_path: 'D:/FIXMATE-AI/workspaces/alpha',
      repository_url: null,
      language: 'Python',
      description: 'Backend API',
      status: 'active',
      file_count: 2,
      created_at: '2026-12-01T10:00:00Z',
      updated_at: '2026-12-02T10:00:00Z',
    };
    const pZebra: ProjectRead = {
      id: 2,
      name: 'Zebra UI',
      root_path: 'D:/FIXMATE-AI/workspaces/zebra',
      repository_url: null,
      language: 'General',
      description: 'Frontend app',
      status: 'active',
      file_count: 0,
      created_at: '2026-12-02T10:00:00Z',
      updated_at: '2026-12-01T10:00:00Z',
    };

    vi.mocked(apiClient.getHealth).mockResolvedValue(mockHealth);
    vi.mocked(apiClient.getSystemInfo).mockResolvedValue(mockSystemInfo);
    vi.mocked(apiClient.getAIStatus).mockResolvedValue(mockAIUnconfigured);
    vi.mocked(apiClient.getSystemOverview).mockResolvedValue(mockEmptyOverview);
    vi.mocked(apiClient.listProjects).mockResolvedValue([pAlpha, pZebra]);
    vi.mocked(apiClient.listProjectFiles).mockResolvedValue([]);
    vi.mocked(apiClient.uploadManagedFiles).mockResolvedValue({
      project_id: 1,
      uploaded_count: 1,
      skipped_count: 0,
      files: [],
      errors: [],
    });

    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId('topbar-backend-status')).toHaveTextContent('Backend Connected');
    });

    await userEvent.click(screen.getByRole('button', { name: /^projects$/i }));
    expect(screen.getByText('Alpha API')).toBeInTheDocument();
    expect(screen.getByText('Zebra UI')).toBeInTheDocument();

    // Sort Name (Z-A)
    await userEvent.selectOptions(screen.getByLabelText(/sort projects/i), 'name_desc');
    const headings = screen.getAllByRole('heading', { level: 3 });
    expect(headings[0]).toHaveTextContent('Zebra UI');

    // Search
    await userEvent.type(screen.getByLabelText(/search projects/i), 'Alpha');
    expect(screen.getByText('Alpha API')).toBeInTheDocument();
    expect(screen.queryByText('Zebra UI')).not.toBeInTheDocument();

    // Open Alpha API and upload a file
    await userEvent.click(screen.getByRole('button', { name: /^open$/i }));
    const uploadInput = screen.getByTestId('upload-files-input') as HTMLInputElement;
    const file = new File(['print("hi")'], 'hello.py', { type: 'text/plain' });
    await userEvent.upload(uploadInput, file);

    await waitFor(() => {
      expect(apiClient.uploadManagedFiles).toHaveBeenCalledTimes(1);
    });
  });

  it('saves multiple dirty tabs sequentially, handles partial failure/retry, cancel, and discard', async () => {
    const project: ProjectRead = {
      id: 1,
      name: 'multi-tab-repo',
      root_path: 'D:/FIXMATE-AI/workspaces/multi-tab-repo',
      repository_url: null,
      language: 'Python',
      description: null,
      status: 'active',
      file_count: 3,
      created_at: '2026-12-02T12:00:00Z',
      updated_at: '2026-12-02T12:00:00Z',
    };
    const makeFile = (id: number, path: string): ProjectFileRead => ({
      id,
      project_id: 1,
      relative_path: path,
      file_name: path,
      extension: '.py',
      language: 'Python',
      size_bytes: 5,
      sha256_hash: String(id).repeat(64).slice(0, 64),
      last_modified_at: '2026-12-02T12:00:00Z',
      indexed_at: '2026-12-02T12:00:00Z',
      status: 'active',
      last_analyzed_at: null,
      created_at: '2026-12-02T12:00:00Z',
    });
    const files = [makeFile(1, 'a.py'), makeFile(2, 'b.py'), makeFile(3, 'c.py')];

    vi.mocked(apiClient.getHealth).mockResolvedValue(mockHealth);
    vi.mocked(apiClient.getSystemInfo).mockResolvedValue(mockSystemInfo);
    vi.mocked(apiClient.getAIStatus).mockResolvedValue(mockAIUnconfigured);
    vi.mocked(apiClient.getSystemOverview).mockResolvedValue(mockEmptyOverview);
    vi.mocked(apiClient.listProjects).mockResolvedValue([project]);
    vi.mocked(apiClient.listProjectFiles).mockResolvedValue(files);
    vi.mocked(apiClient.listAnalyses).mockResolvedValue([]);
    vi.mocked(apiClient.readProjectFileContent)
      .mockResolvedValueOnce({
        id: 1,
        project_id: 1,
        relative_path: 'a.py',
        language: 'Python',
        size_bytes: 5,
        sha256_hash: '1'.repeat(64),
        content: 'a = 1',
      })
      .mockResolvedValueOnce({
        id: 2,
        project_id: 1,
        relative_path: 'b.py',
        language: 'Python',
        size_bytes: 5,
        sha256_hash: '2'.repeat(64),
        content: 'b = 1',
      })
      .mockResolvedValueOnce({
        id: 3,
        project_id: 1,
        relative_path: 'c.py',
        language: 'Python',
        size_bytes: 5,
        sha256_hash: '3'.repeat(64),
        content: 'c = 1',
      });

    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId('topbar-backend-status')).toHaveTextContent('Backend Connected');
    });

    await userEvent.click(screen.getByRole('button', { name: /^projects$/i }));
    await userEvent.click(screen.getByRole('button', { name: /^open$/i }));

    // Open and dirty all 3 tabs
    await userEvent.click(await screen.findByText('a.py'));
    await userEvent.type(await screen.findByTestId('monaco-editor-input'), '0');
    await userEvent.click(screen.getByText('b.py'));
    await userEvent.type(await screen.findByTestId('monaco-editor-input'), '0');
    await userEvent.click(screen.getByText('c.py'));
    await userEvent.type(await screen.findByTestId('monaco-editor-input'), '0');

    // Attempt to navigate to Code Analysis -> 1st succeeds, 2nd fails -> stops navigation
    vi.mocked(apiClient.updateProjectFileContent)
      .mockResolvedValueOnce({
        id: 1,
        project_id: 1,
        relative_path: 'a.py',
        language: 'Python',
        size_bytes: 6,
        sha256_hash: 'a'.repeat(64),
        content: 'a = 10',
      })
      .mockRejectedValueOnce(new ApiClientError('Disk error', 500, 'FILE_WRITE_ERROR'));

    await userEvent.click(screen.getAllByRole('button', { name: /^code analysis$/i })[1]);
    expect(screen.getByText('Unsaved Changes')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /save & continue/i }));

    await waitFor(() => {
      expect(screen.getAllByText(/Failed to save 'b\.py': Disk error/i).length).toBeGreaterThanOrEqual(1);
    });
    // Navigation did NOT occur
    expect(screen.getByText('Unsaved Changes')).toBeInTheDocument();

    // Cancel preserves remaining dirty tabs (b.py and c.py)
    await userEvent.click(screen.getByRole('button', { name: /^cancel$/i }));
    expect(screen.getByTestId('monaco-editor-input')).toHaveValue('c = 10');

    // Retry Save & Continue -> saves b.py and c.py and navigates to Code Analysis
    vi.mocked(apiClient.updateProjectFileContent)
      .mockResolvedValueOnce({
        id: 2,
        project_id: 1,
        relative_path: 'b.py',
        language: 'Python',
        size_bytes: 6,
        sha256_hash: 'b'.repeat(64),
        content: 'b = 10',
      })
      .mockResolvedValueOnce({
        id: 3,
        project_id: 1,
        relative_path: 'c.py',
        language: 'Python',
        size_bytes: 6,
        sha256_hash: 'c'.repeat(64),
        content: 'c = 10',
      });

    await userEvent.click(screen.getAllByRole('button', { name: /^code analysis$/i })[1]);
    await userEvent.click(screen.getByRole('button', { name: /save & continue/i }));

    await waitFor(() => {
      expect(screen.getByText(/Workspace File Discovery & Code Analysis/i)).toBeInTheDocument();
    });

    // Return to Projects, open a.py, make dirty, and test Discard
    await userEvent.click(screen.getByRole('button', { name: /^projects$/i }));
    await userEvent.click(screen.getByRole('button', { name: /^open$/i }));
    vi.mocked(apiClient.readProjectFileContent).mockResolvedValueOnce({
      id: 1,
      project_id: 1,
      relative_path: 'a.py',
      language: 'Python',
      size_bytes: 6,
      sha256_hash: 'a'.repeat(64),
      content: 'a = 10',
    });
    await userEvent.click(await screen.findByText('a.py'));
    await userEvent.type(await screen.findByTestId('monaco-editor-input'), '9');
    await userEvent.click(screen.getByRole('button', { name: /back to projects directory/i }));
    await userEvent.click(screen.getByRole('button', { name: /^discard$/i }));
    expect(screen.getByText('Projects Directory')).toBeInTheDocument();
  });

  it('protects sidebar navigation with Save & Continue, failure/retry, Cancel, and Discard', async () => {
    const project: ProjectRead = {
      id: 1,
      name: 'sidebar-repo',
      root_path: 'D:/FIXMATE-AI/workspaces/sidebar-repo',
      repository_url: null,
      language: 'Python',
      description: null,
      status: 'active',
      file_count: 3,
      created_at: '2026-12-02T12:00:00Z',
      updated_at: '2026-12-02T12:00:00Z',
    };
    const makeFile = (id: number, path: string): ProjectFileRead => ({
      id,
      project_id: 1,
      relative_path: path,
      file_name: path,
      extension: '.py',
      language: 'Python',
      size_bytes: 5,
      sha256_hash: String(id).repeat(64).slice(0, 64),
      last_modified_at: '2026-12-02T12:00:00Z',
      indexed_at: '2026-12-02T12:00:00Z',
      status: 'active',
      last_analyzed_at: null,
      created_at: '2026-12-02T12:00:00Z',
    });

    vi.mocked(apiClient.getHealth).mockResolvedValue(mockHealth);
    vi.mocked(apiClient.getSystemInfo).mockResolvedValue(mockSystemInfo);
    vi.mocked(apiClient.getAIStatus).mockResolvedValue(mockAIUnconfigured);
    vi.mocked(apiClient.getSystemOverview).mockResolvedValue(mockEmptyOverview);
    vi.mocked(apiClient.listProjects).mockResolvedValue([project]);
    vi.mocked(apiClient.listProjectFiles).mockResolvedValue([
      makeFile(1, 'a.py'),
      makeFile(2, 'b.py'),
      makeFile(3, 'c.py'),
    ]);
    vi.mocked(apiClient.readProjectFileContent)
      .mockResolvedValueOnce({
        id: 1,
        project_id: 1,
        relative_path: 'a.py',
        language: 'Python',
        size_bytes: 5,
        sha256_hash: '1'.repeat(64),
        content: 'a = 1',
      })
      .mockResolvedValueOnce({
        id: 2,
        project_id: 1,
        relative_path: 'b.py',
        language: 'Python',
        size_bytes: 5,
        sha256_hash: '2'.repeat(64),
        content: 'b = 1',
      });

    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId('topbar-backend-status')).toHaveTextContent('Backend Connected');
    });

    await userEvent.click(screen.getByRole('button', { name: /^projects$/i }));
    await userEvent.click(screen.getByRole('button', { name: /^open$/i }));

    // Dirty two tabs -> Sidebar Dashboard -> Save & Continue saves both before navigating
    await userEvent.click(await screen.findByText('a.py'));
    await userEvent.type(await screen.findByTestId('monaco-editor-input'), '0');
    await userEvent.click(screen.getByText('b.py'));
    await userEvent.type(await screen.findByTestId('monaco-editor-input'), '0');

    vi.mocked(apiClient.updateProjectFileContent)
      .mockResolvedValueOnce({
        id: 1,
        project_id: 1,
        relative_path: 'a.py',
        language: 'Python',
        size_bytes: 6,
        sha256_hash: 'a'.repeat(64),
        content: 'a = 10',
      })
      .mockResolvedValueOnce({
        id: 2,
        project_id: 1,
        relative_path: 'b.py',
        language: 'Python',
        size_bytes: 6,
        sha256_hash: 'b'.repeat(64),
        content: 'b = 10',
      });

    await userEvent.click(screen.getByRole('button', { name: /^dashboard$/i }));
    await userEvent.click(screen.getByRole('button', { name: /save & continue/i }));

    await waitFor(() => {
      expect(screen.getByText('Backend & System Health')).toBeInTheDocument();
    });

    // Return to Projects, open 3 files, dirty all 3 -> Sidebar Settings -> 2nd fails -> Cancel -> Retry -> Discard test
    await userEvent.click(screen.getByRole('button', { name: /^projects$/i }));
    await userEvent.click(screen.getByRole('button', { name: /^open$/i }));
    vi.mocked(apiClient.readProjectFileContent)
      .mockResolvedValueOnce({
        id: 1,
        project_id: 1,
        relative_path: 'a.py',
        language: 'Python',
        size_bytes: 6,
        sha256_hash: 'a'.repeat(64),
        content: 'a = 10',
      })
      .mockResolvedValueOnce({
        id: 2,
        project_id: 1,
        relative_path: 'b.py',
        language: 'Python',
        size_bytes: 6,
        sha256_hash: 'b'.repeat(64),
        content: 'b = 10',
      })
      .mockResolvedValueOnce({
        id: 3,
        project_id: 1,
        relative_path: 'c.py',
        language: 'Python',
        size_bytes: 5,
        sha256_hash: '3'.repeat(64),
        content: 'c = 1',
      });

    await userEvent.click(await screen.findByText('a.py'));
    await userEvent.type(await screen.findByTestId('monaco-editor-input'), '1');
    await userEvent.click(screen.getByText('b.py'));
    await userEvent.type(await screen.findByTestId('monaco-editor-input'), '1');
    await userEvent.click(screen.getByText('c.py'));
    await userEvent.type(await screen.findByTestId('monaco-editor-input'), '1');

    vi.mocked(apiClient.updateProjectFileContent)
      .mockResolvedValueOnce({
        id: 1,
        project_id: 1,
        relative_path: 'a.py',
        language: 'Python',
        size_bytes: 7,
        sha256_hash: 'x'.repeat(64),
        content: 'a = 101',
      })
      .mockRejectedValueOnce(new ApiClientError('Save failed', 500, 'FILE_WRITE_ERROR'));

    await userEvent.click(screen.getByRole('button', { name: /^settings$/i }));
    await userEvent.click(screen.getByRole('button', { name: /save & continue/i }));

    await waitFor(() => {
      expect(screen.getAllByText(/Failed to save 'b\.py': Save failed/i).length).toBeGreaterThanOrEqual(1);
    });
    expect(screen.queryByText(/Environment & API Configuration/i)).not.toBeInTheDocument();

    // Cancel keeps editor & dirty tabs
    await userEvent.click(screen.getByRole('button', { name: /^cancel$/i }));
    expect(screen.getByTestId('monaco-editor-input')).toHaveValue('c = 11');

    // Retry via Sidebar Settings -> succeeds and navigates
    vi.mocked(apiClient.updateProjectFileContent)
      .mockResolvedValueOnce({
        id: 2,
        project_id: 1,
        relative_path: 'b.py',
        language: 'Python',
        size_bytes: 7,
        sha256_hash: 'y'.repeat(64),
        content: 'b = 101',
      })
      .mockResolvedValueOnce({
        id: 3,
        project_id: 1,
        relative_path: 'c.py',
        language: 'Python',
        size_bytes: 6,
        sha256_hash: 'z'.repeat(64),
        content: 'c = 11',
      });

    await userEvent.click(screen.getByRole('button', { name: /^settings$/i }));
    await userEvent.click(screen.getByRole('button', { name: /save & continue/i }));

    await waitFor(() => {
      expect(screen.getByText(/Environment & API Configuration/i)).toBeInTheDocument();
    });

    // Return to Projects, open a.py, make dirty, and test Discard via Sidebar
    await userEvent.click(screen.getByRole('button', { name: /^projects$/i }));
    await userEvent.click(screen.getByRole('button', { name: /^open$/i }));
    vi.mocked(apiClient.readProjectFileContent).mockResolvedValueOnce({
      id: 1,
      project_id: 1,
      relative_path: 'a.py',
      language: 'Python',
      size_bytes: 7,
      sha256_hash: 'x'.repeat(64),
      content: 'a = 101',
    });
    await userEvent.click(await screen.findByText('a.py'));
    await userEvent.type(await screen.findByTestId('monaco-editor-input'), '9');
    await userEvent.click(screen.getByRole('button', { name: /^dashboard$/i }));
    await userEvent.click(screen.getByRole('button', { name: /^discard$/i }));
    await waitFor(() => {
      expect(screen.getByText('Backend & System Health')).toBeInTheDocument();
    });
  });

  it('supports selected-file analysis scope, independent Analysis History, and isolated View Findings', async () => {
    const project: ProjectRead = {
      id: 1,
      name: 'CodeEditor_Test01',
      root_path: 'D:/FIXMATE-AI/workspaces/CodeEditor_Test01',
      repository_url: null,
      language: 'Python',
      description: null,
      status: 'active',
      file_count: 2,
      created_at: '2026-12-03T12:00:00Z',
      updated_at: '2026-12-03T12:00:00Z',
    };
    const file1: ProjectFileRead = {
      id: 10,
      project_id: 1,
      relative_path: 'syntax_error_test.py',
      file_name: 'syntax_error_test.py',
      extension: '.py',
      language: 'Python',
      size_bytes: 20,
      sha256_hash: '1'.repeat(64),
      last_modified_at: '2026-12-03T12:00:00Z',
      indexed_at: '2026-12-03T12:00:00Z',
      status: 'active',
      last_analyzed_at: null,
      created_at: '2026-12-03T12:00:00Z',
    };
    const file2: ProjectFileRead = {
      ...file1,
      id: 20,
      relative_path: 'new_file.py',
      file_name: 'new_file.py',
    };

    const runFull: CodeAnalysisRead = {
      id: 101,
      project_id: 1,
      status: 'completed',
      trigger_source: 'manual',
      gemini_status: 'completed',
      error_message: null,
      summary: 'Scope: full project. Scanned 2 file(s), found 1 issue(s). Gemini status: completed.',
      total_files_scanned: 2,
      total_findings: 1,
      started_at: '2026-12-03T12:01:00Z',
      completed_at: '2026-12-03T12:01:02Z',
      created_at: '2026-12-03T12:01:02Z',
    };
    const runSelected: CodeAnalysisRead = {
      id: 102,
      project_id: 1,
      status: 'completed',
      trigger_source: 'selected_file',
      gemini_status: 'completed',
      error_message: null,
      summary: 'Scope: selected file(s): new_file.py. Scanned 1 file(s), found 1 issue(s). Gemini status: completed.',
      total_files_scanned: 1,
      total_findings: 1,
      started_at: '2026-12-03T12:02:00Z',
      completed_at: '2026-12-03T12:02:01Z',
      created_at: '2026-12-03T12:02:01Z',
    };

    const selectedFinding: BugFindingRead = {
      id: 502,
      analysis_id: 102,
      project_id: 1,
      project_file_id: 20,
      relative_path: 'new_file.py',
      language: 'Python',
      title: 'Mutable default argument in function',
      description: 'Default list is shared across calls.',
      severity: 'medium',
      category: 'bug',
      rule_id: 'PY002',
      detection_source: 'Static Analysis',
      suggested_resolution: 'Use None as default.',
      line_start: 1,
      line_end: 1,
      column_number: 1,
      status: 'open',
      confidence: 0.95,
      created_at: '2026-12-03T12:02:01Z',
    };

    vi.mocked(apiClient.getHealth).mockResolvedValue(mockHealth);
    vi.mocked(apiClient.getSystemInfo).mockResolvedValue(mockSystemInfo);
    vi.mocked(apiClient.getAIStatus).mockResolvedValue(mockAIUnconfigured);
    vi.mocked(apiClient.getSystemOverview).mockResolvedValue(mockEmptyOverview);
    vi.mocked(apiClient.listProjects).mockResolvedValue([project]);
    vi.mocked(apiClient.listProjectFiles).mockResolvedValue([file1, file2]);
    vi.mocked(apiClient.listAnalyses)
      .mockResolvedValueOnce([runFull])
      .mockResolvedValueOnce([runSelected, runFull]);
    vi.mocked(apiClient.analyzeProject).mockResolvedValueOnce(runSelected);
    vi.mocked(apiClient.listAnalysisFindings).mockResolvedValueOnce([selectedFinding]);

    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId('topbar-backend-status')).toHaveTextContent('Backend Connected');
    });

    await userEvent.click(screen.getByRole('button', { name: /^code analysis$/i }));
    await screen.findByText(/Analysis #101/i);

    // Switch to Selected Files scope and choose only new_file.py
    await userEvent.click(screen.getByRole('radio', { name: /selected files/i }));
    await userEvent.click(screen.getByRole('checkbox', { name: /new_file\.py/i }));
    await userEvent.click(screen.getByRole('button', { name: /start analysis/i }));

    await waitFor(() => {
      expect(apiClient.analyzeProject).toHaveBeenCalledWith(1, {
        use_gemini: true,
        file_ids: [20],
      });
    });

    // Both independent runs appear in Analysis History
    expect(
      await screen.findByText(/Analysis #102 · 1 file analyzed · 1 finding detected/i)
    ).toBeInTheDocument();
    expect(screen.getByText(/Scope: Selected Files/i)).toBeInTheDocument();
    expect(
      screen.getByText(/Analysis #101 · 2 files analyzed · 1 finding detected/i)
    ).toBeInTheDocument();

    // View Findings for Analysis #102 shows only Analysis #102 findings
    const viewButtons = screen.getAllByRole('button', { name: /view findings/i });
    await userEvent.click(viewButtons[0]);

    await waitFor(() => {
      expect(apiClient.listAnalysisFindings).toHaveBeenCalledWith(102);
    });
    expect(await screen.findByText('Mutable default argument in function')).toBeInTheDocument();
    expect(screen.getByText(/Showing findings for Analysis #102 only/i)).toBeInTheDocument();
  });

  it('hides zero-finding analyses from history, handles failures, and resets stale state on project switch', async () => {
    const projA: ProjectRead = {
      id: 1,
      name: 'CleanRepo',
      root_path: 'D:/FIXMATE-AI/workspaces/CleanRepo',
      repository_url: null,
      language: 'Python',
      description: null,
      status: 'active',
      file_count: 1,
      created_at: '2026-12-03T12:00:00Z',
      updated_at: '2026-12-03T12:00:00Z',
    };
    const projB: ProjectRead = {
      ...projA,
      id: 2,
      name: 'MixedRepo',
      root_path: 'D:/FIXMATE-AI/workspaces/MixedRepo',
      file_count: 3,
    };
    const fileA: ProjectFileRead = {
      id: 11,
      project_id: 1,
      relative_path: 'clean.py',
      file_name: 'clean.py',
      extension: '.py',
      language: 'Python',
      size_bytes: 20,
      sha256_hash: '1'.repeat(64),
      last_modified_at: '2026-12-03T12:00:00Z',
      indexed_at: '2026-12-03T12:00:00Z',
      status: 'active',
      last_analyzed_at: null,
      created_at: '2026-12-03T12:00:00Z',
    };
    const fileB: ProjectFileRead = {
      ...fileA,
      id: 21,
      project_id: 2,
      relative_path: 'buggy.py',
      file_name: 'buggy.py',
    };

    const cleanRun: CodeAnalysisRead = {
      id: 201,
      project_id: 1,
      status: 'completed',
      trigger_source: 'manual',
      gemini_status: 'completed',
      error_message: null,
      summary: 'Clean',
      total_files_scanned: 1,
      total_findings: 0,
      started_at: '2026-12-03T12:00:00Z',
      completed_at: '2026-12-03T12:00:01Z',
      created_at: '2026-12-03T12:00:01Z',
    };
    const failedRun: CodeAnalysisRead = {
      ...cleanRun,
      id: 202,
      project_id: 1,
      status: 'failed',
      error_message: 'Binary content skipped.',
      total_files_scanned: 0,
      total_findings: 0,
    };
    const mixedPartialRun: CodeAnalysisRead = {
      id: 203,
      project_id: 2,
      status: 'partial',
      trigger_source: 'manual',
      gemini_status: 'failed',
      error_message: 'Gemini API quota or rate limit exceeded.',
      summary: 'Mixed',
      total_files_scanned: 3,
      total_findings: 2,
      started_at: '2026-12-03T12:05:00Z',
      completed_at: '2026-12-03T12:05:02Z',
      created_at: '2026-12-03T12:05:02Z',
    };

    vi.mocked(apiClient.getHealth).mockResolvedValue(mockHealth);
    vi.mocked(apiClient.getSystemInfo).mockResolvedValue(mockSystemInfo);
    vi.mocked(apiClient.getAIStatus).mockResolvedValue(mockAIUnconfigured);
    vi.mocked(apiClient.getSystemOverview).mockResolvedValue(mockEmptyOverview);
    vi.mocked(apiClient.listProjects).mockResolvedValue([projA, projB]);
    vi.mocked(apiClient.listProjectFiles)
      .mockResolvedValueOnce([fileA])
      .mockResolvedValueOnce([fileA])
      .mockResolvedValueOnce([fileA])
      .mockResolvedValueOnce([fileB])
      .mockResolvedValueOnce([fileB]);
    vi.mocked(apiClient.listAnalyses)
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([mixedPartialRun]);
    vi.mocked(apiClient.analyzeProject)
      .mockResolvedValueOnce(cleanRun)
      .mockResolvedValueOnce(failedRun)
      .mockResolvedValueOnce(mixedPartialRun);

    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId('topbar-backend-status')).toHaveTextContent('Backend Connected');
    });

    await userEvent.click(screen.getByRole('button', { name: /^code analysis$/i }));

    // 1. Clean analysis -> shows clean message, nothing in Analysis History, no View Findings button
    await userEvent.click(await screen.findByRole('button', { name: /start analysis/i }));
    expect(await screen.findByText(/No bugs detected\. Your code looks good\./i)).toBeInTheDocument();
    expect(screen.getByText('Analysis History (0)')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /view findings/i })).not.toBeInTheDocument();

    // 2. Failed analysis -> shows failure alert, NOT clean message
    await userEvent.click(screen.getByRole('button', { name: /start analysis/i }));
    expect(await screen.findByText(/Analysis failed\./i)).toBeInTheDocument();
    expect(screen.queryByText(/No bugs detected\. Your code looks good\./i)).not.toBeInTheDocument();
    expect(screen.getByText('Analysis History (0)')).toBeInTheDocument();

    // 3. Switch to Project B -> resets stale result, runs analysis with Gemini failure + static findings
    await userEvent.selectOptions(screen.getByLabelText(/^project$/i), '2');
    expect(screen.queryByTestId('analysis-result')).not.toBeInTheDocument();

    await userEvent.click(await screen.findByRole('button', { name: /start analysis/i }));
    expect(
      await screen.findByText(/Analysis completed\. 2 bugs detected across 3 files\./i)
    ).toBeInTheDocument();
    expect(screen.getByText(/Gemini analysis was unsuccessful/i)).toBeInTheDocument();
    expect(screen.getByText('Analysis History (1)')).toBeInTheDocument();
    expect(
      screen.getByText(/Analysis #203 · 3 files analyzed · 2 findings detected/i)
    ).toBeInTheDocument();
  });

  it('supports Phase 4 AI Repair workflow: generate, preview diff, approve, apply, verify, rollback, and reject', async () => {
    const project: ProjectRead = {
      id: 1,
      name: 'RepairUIProj',
      root_path: 'D:/FIXMATE-AI/workspaces/RepairUIProj',
      repository_url: null,
      language: 'Python',
      description: null,
      status: 'active',
      file_count: 1,
      created_at: '2026-12-03T12:00:00Z',
      updated_at: '2026-12-03T12:00:00Z',
    };
    const file1: ProjectFileRead = {
      id: 10,
      project_id: 1,
      relative_path: 'app.py',
      file_name: 'app.py',
      extension: '.py',
      language: 'Python',
      size_bytes: 30,
      sha256_hash: 'a'.repeat(64),
      last_modified_at: '2026-12-03T12:00:00Z',
      indexed_at: '2026-12-03T12:00:00Z',
      status: 'active',
      last_analyzed_at: null,
      created_at: '2026-12-03T12:00:00Z',
    };
    const finding: BugFindingRead = {
      id: 77,
      analysis_id: 10,
      project_id: 1,
      project_file_id: 10,
      relative_path: 'app.py',
      language: 'Python',
      title: 'Mutable default argument',
      description: 'Default list shared across calls.',
      severity: 'medium',
      category: 'bug',
      rule_id: 'PY004',
      detection_source: 'Static Analysis',
      suggested_resolution: 'Use None default.',
      line_start: 1,
      line_end: 1,
      column_number: 1,
      status: 'open',
      confidence: 0.95,
      created_at: '2026-12-03T12:00:00Z',
    };
    const baseRepair: RepairRead = {
      id: 301,
      bug_finding_id: 77,
      project_id: 1,
      project_name: 'RepairUIProj',
      project_file_id: 10,
      relative_path: 'app.py',
      language: 'Python',
      analysis_id: 10,
      finding_title: 'Mutable default argument',
      finding_severity: 'medium',
      finding_rule_id: 'PY004',
      finding_line_start: 1,
      summary: 'Replace mutable list default with None',
      patch_diff: '--- a/app.py\n+++ b/app.py\n-def f(x=[]):\n+def f(x=None):',
      status: 'proposed',
      verified_by_tests: false,
      original_sha256: 'a'.repeat(64),
      proposed_sha256: 'b'.repeat(64),
      explanation: 'Initialize list inside function body.',
      expected_impact: 'Prevents shared state.',
      potential_risks: 'Low risk.',
      verification_recommendations: 'Run static verification.',
      generation_status: 'generated',
      approval_status: 'awaiting_approval',
      application_status: 'not_applied',
      verification_status: 'not_verified',
      verification_summary: null,
      error_message: null,
      applied_at: null,
      rolled_back_at: null,
      created_at: '2026-12-03T12:01:00Z',
      updated_at: '2026-12-03T12:01:00Z',
    };
    const approvedRepair: RepairRead = {
      ...baseRepair,
      status: 'approved',
      approval_status: 'approved',
    };
    const appliedRepair: RepairRead = {
      ...approvedRepair,
      status: 'applied',
      application_status: 'applied',
      applied_at: '2026-12-03T12:02:00Z',
    };
    const verifiedRepair: RepairRead = {
      ...appliedRepair,
      verified_by_tests: true,
      verification_status: 'passed',
      verification_summary: 'Verification passed: target finding no longer detected.',
    };
    const rolledBackRepair: RepairRead = {
      ...verifiedRepair,
      status: 'reverted',
      application_status: 'rolled_back',
      verified_by_tests: false,
      rolled_back_at: '2026-12-03T12:03:00Z',
    };

    const makePreview = (repair: RepairRead): RepairPreviewResponse => ({
      repair,
      original_content: 'def f(x=[]):\n    return x\n',
      proposed_content: 'def f(x=None):\n    return x or []\n',
      unified_diff: '--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-def f(x=[]):\n+def f(x=None):',
      added_lines: 1,
      removed_lines: 1,
    });
    const verifyRes: RepairVerifyResponse = {
      repair: verifiedRepair,
      verification_status: 'passed',
      target_finding_resolved: true,
      remaining_findings_count: 0,
      findings: [],
      summary: 'Verification passed: target finding no longer detected.',
    };

    vi.mocked(apiClient.getHealth).mockResolvedValue(mockHealth);
    vi.mocked(apiClient.getSystemInfo).mockResolvedValue(mockSystemInfo);
    vi.mocked(apiClient.getAIStatus).mockResolvedValue(mockAIUnconfigured);
    vi.mocked(apiClient.getSystemOverview).mockResolvedValue(mockEmptyOverview);
    vi.mocked(apiClient.listProjects).mockResolvedValue([project]);
    vi.mocked(apiClient.listProjectFiles).mockResolvedValue([file1]);
    vi.mocked(apiClient.listProjectFindings).mockResolvedValue([finding]);
    vi.mocked(apiClient.generateRepair)
      .mockRejectedValueOnce(new ApiClientError('Gemini unavailable', 503, 'GEMINI_UNAVAILABLE'))
      .mockResolvedValueOnce(baseRepair);
    vi.mocked(apiClient.listRepairs)
      .mockResolvedValueOnce([baseRepair])
      .mockResolvedValueOnce([approvedRepair])
      .mockResolvedValueOnce([appliedRepair])
      .mockResolvedValueOnce([verifiedRepair])
      .mockResolvedValueOnce([rolledBackRepair]);
    vi.mocked(apiClient.getRepairPreview)
      .mockResolvedValueOnce(makePreview(baseRepair))
      .mockResolvedValueOnce(makePreview(approvedRepair))
      .mockResolvedValueOnce(makePreview(appliedRepair))
      .mockResolvedValueOnce(makePreview(verifiedRepair))
      .mockResolvedValueOnce(makePreview(rolledBackRepair));
    vi.mocked(apiClient.listRepairHistory).mockResolvedValue([
      {
        id: 1,
        repair_id: 301,
        action: 'generated',
        previous_status: null,
        new_status: 'proposed',
        notes: 'AI repair generated.',
        created_at: '2026-12-03T12:01:00Z',
      },
    ]);
    vi.mocked(apiClient.approveRepair).mockResolvedValueOnce(approvedRepair);
    vi.mocked(apiClient.applyRepair).mockResolvedValueOnce(appliedRepair);
    vi.mocked(apiClient.verifyRepair).mockResolvedValueOnce(verifyRes);
    vi.mocked(apiClient.rollbackRepair).mockResolvedValueOnce(rolledBackRepair);

    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId('topbar-backend-status')).toHaveTextContent('Backend Connected');
    });

    // Navigate to Bug Detection -> Generate AI Repair -> first fails, second succeeds
    await userEvent.click(screen.getByRole('button', { name: /^bug detection$/i }));
    const genBtn = await screen.findByRole('button', { name: /generate ai repair/i });
    await userEvent.click(genBtn);
    expect(await screen.findByText(/Gemini unavailable/i)).toBeInTheDocument();

    await userEvent.click(genBtn);
    expect(await screen.findByText(/AI-Assisted Code Repairs/i)).toBeInTheDocument();
    expect(await screen.findByTestId('repair-unified-diff')).toHaveTextContent('-def f(x=[]):');

    // Toggle Original vs Proposed preview
    await userEvent.click(screen.getByRole('button', { name: /original vs proposed/i }));
    expect(screen.getByTestId('repair-original-code')).toHaveTextContent('def f(x=[]):');
    expect(screen.getByTestId('repair-proposed-code')).toHaveTextContent('def f(x=None):');

    // Approve with confirmation
    await userEvent.click(screen.getByRole('button', { name: /approve repair/i }));
    await userEvent.click(screen.getByRole('button', { name: /^confirm$/i }));
    expect(await screen.findByText(/Repair #301 approved/i)).toBeInTheDocument();

    // Apply with confirmation
    await userEvent.click(await screen.findByRole('button', { name: /apply repair/i }));
    await userEvent.click(screen.getByRole('button', { name: /^confirm$/i }));
    expect(await screen.findByText(/atomically applied/i)).toBeInTheDocument();

    // Verify repair
    await userEvent.click(await screen.findByRole('button', { name: /verify repair/i }));
    expect(await screen.findByTestId('repair-verification-result')).toHaveTextContent(
      /Verification passed/i
    );

    // Rollback with confirmation
    await userEvent.click(await screen.findByRole('button', { name: /rollback repair/i }));
    await userEvent.click(screen.getByRole('button', { name: /^confirm$/i }));
    expect(await screen.findByText(/Repair #301 rolled back/i)).toBeInTheDocument();
  });

  it('renders Analytics dashboard from real backend APIs, handles project switching, empty, and error states', async () => {
    const projectA: ProjectRead = {
      id: 1,
      name: 'alpha-api',
      root_path: 'D:/FIXMATE-AI/workspaces/alpha-api',
      repository_url: null,
      language: 'Python',
      description: null,
      status: 'active',
      file_count: 12,
      created_at: '2026-12-02T10:00:00Z',
      updated_at: '2026-12-02T10:00:00Z',
    };
    const analysisA: CodeAnalysisRead = {
      id: 51,
      project_id: 1,
      status: 'completed',
      trigger_source: 'manual',
      gemini_status: 'skipped',
      error_message: null,
      summary: '2 findings',
      total_files_scanned: 12,
      total_findings: 2,
      started_at: '2026-12-02T11:00:00Z',
      completed_at: '2026-12-02T11:00:05Z',
      created_at: '2026-12-02T11:00:00Z',
    };
    const findingsA: BugFindingRead[] = [
      {
        id: 101,
        analysis_id: 51,
        project_id: 1,
        project_file_id: 10,
        relative_path: 'app.py',
        language: 'Python',
        title: 'Null dereference',
        description: 'None access',
        severity: 'high',
        category: 'data-flow',
        rule_id: 'DF001',
        detection_source: 'Static Analysis',
        suggested_resolution: 'Guard None',
        line_start: 4,
        line_end: 4,
        column_number: 1,
        status: 'open',
        confidence: 0.9,
        created_at: '2026-12-02T11:00:05Z',
      },
      {
        id: 102,
        analysis_id: 51,
        project_id: 1,
        project_file_id: 10,
        relative_path: 'app.py',
        language: 'Python',
        title: 'Unused var',
        description: 'Unused',
        severity: 'low',
        category: 'maintainability',
        rule_id: 'PY001',
        detection_source: 'Static Analysis',
        suggested_resolution: 'Remove',
        line_start: 8,
        line_end: 8,
        column_number: 1,
        status: 'open',
        confidence: 0.9,
        created_at: '2026-12-02T11:00:05Z',
      },
      {
        id: 103,
        analysis_id: 51,
        project_id: 1,
        project_file_id: 10,
        relative_path: 'app.py',
        language: 'Python',
        title: 'Resolved issue',
        description: 'Already fixed',
        severity: 'critical',
        category: 'security',
        rule_id: 'PY010',
        detection_source: 'Static Analysis',
        suggested_resolution: 'Fixed',
        line_start: 12,
        line_end: 12,
        column_number: 1,
        status: 'resolved',
        confidence: 0.9,
        created_at: '2026-12-02T11:00:05Z',
      },
    ];
    const repairA: RepairRead = {
      id: 201,
      bug_finding_id: 101,
      project_id: 1,
      project_name: 'alpha-api',
      project_file_id: 10,
      relative_path: 'app.py',
      language: 'Python',
      analysis_id: 51,
      finding_title: 'Null dereference',
      finding_severity: 'high',
      finding_rule_id: 'DF001',
      finding_line_start: 4,
      summary: 'Guard None',
      patch_diff: '--- a\n+++ b',
      status: 'applied',
      verified_by_tests: true,
      original_sha256: 'aaa',
      proposed_sha256: 'bbb',
      explanation: null,
      expected_impact: null,
      potential_risks: null,
      verification_recommendations: null,
      generation_status: 'generated',
      approval_status: 'approved',
      application_status: 'applied',
      verification_status: 'passed',
      verification_summary: 'Passed',
      error_message: null,
      applied_at: '2026-12-02T11:05:00Z',
      rolled_back_at: null,
      created_at: '2026-12-02T11:04:00Z',
      updated_at: '2026-12-02T11:05:00Z',
    };

    vi.mocked(apiClient.getHealth).mockResolvedValue(mockHealth);
    vi.mocked(apiClient.getSystemInfo).mockResolvedValue(mockSystemInfo);
    vi.mocked(apiClient.getAIStatus).mockResolvedValue(mockAIUnconfigured);
    vi.mocked(apiClient.getSystemOverview).mockResolvedValue({
      total_projects: 1,
      total_analyses: 1,
      total_open_findings: 2,
      total_repairs: 1,
      recent_analyses: [analysisA],
    });
    vi.mocked(apiClient.listProjects).mockResolvedValue([projectA]);
    vi.mocked(apiClient.listAnalyses).mockResolvedValueOnce([]).mockResolvedValueOnce([analysisA]);
    vi.mocked(apiClient.listRepairs).mockResolvedValueOnce([]).mockResolvedValueOnce([repairA]);
    vi.mocked(apiClient.listProjectFindings).mockResolvedValueOnce(findingsA);

    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId('topbar-backend-status')).toHaveTextContent('Backend Connected');
    });

    const analyticsBtn = screen.getByRole('button', { name: /^analytics$/i });
    expect(analyticsBtn).not.toHaveTextContent(/soon/i);
    await userEvent.click(analyticsBtn);

    expect(await screen.findByText('Analytics & Telemetry')).toBeInTheDocument();
    expect(screen.queryByText('Coming Soon — Phase 2')).not.toBeInTheDocument();
    expect(await screen.findByText('No Repairs Generated Yet')).toBeInTheDocument();

    // Switch project scope to alpha-api -> real open findings, severity, repair rate, and timeline render
    await userEvent.selectOptions(screen.getByLabelText('Analytics Project Scope'), '1');
    expect(await screen.findByTestId('analytics-sev-high')).toHaveTextContent('1');
    expect(screen.getByTestId('analytics-sev-low')).toHaveTextContent('1');
    expect(screen.getByTestId('analytics-sev-critical')).toHaveTextContent('0');
    expect(screen.getByTestId('analytics-finding-count')).toHaveTextContent('2');
    expect(screen.getByTestId('analytics-repair-rate')).toHaveTextContent('100%');
    expect(screen.getByTestId('analytics-activity-list')).toHaveTextContent('Analysis #51');

    // Error & Retry state
    vi.mocked(apiClient.listAnalyses).mockRejectedValueOnce(new Error('Network down'));
    await userEvent.click(screen.getByRole('button', { name: /^refresh$/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Unable to load analytics metrics from the backend.'
    );
  });

  it('ignores stale out-of-order responses when switching projects in Analytics', async () => {
    const project1: ProjectRead = {
      id: 1,
      name: 'proj-one',
      root_path: 'D:/FIXMATE-AI/workspaces/proj-one',
      repository_url: null,
      language: 'Python',
      description: null,
      status: 'active',
      file_count: 5,
      created_at: '2026-12-02T10:00:00Z',
      updated_at: '2026-12-02T10:00:00Z',
    };
    const project2: ProjectRead = {
      id: 2,
      name: 'proj-two',
      root_path: 'D:/FIXMATE-AI/workspaces/proj-two',
      repository_url: null,
      language: 'TypeScript',
      description: null,
      status: 'active',
      file_count: 9,
      created_at: '2026-12-02T10:05:00Z',
      updated_at: '2026-12-02T10:05:00Z',
    };

    let resolveP1!: (v: CodeAnalysisRead[]) => void;
    const p1Promise = new Promise<CodeAnalysisRead[]>((res) => {
      resolveP1 = res;
    });

    vi.mocked(apiClient.getHealth).mockResolvedValue(mockHealth);
    vi.mocked(apiClient.getSystemInfo).mockResolvedValue(mockSystemInfo);
    vi.mocked(apiClient.getAIStatus).mockResolvedValue(mockAIUnconfigured);
    vi.mocked(apiClient.getSystemOverview).mockResolvedValue(mockEmptyOverview);
    vi.mocked(apiClient.listProjects).mockResolvedValue([project1, project2]);
    vi.mocked(apiClient.listAnalyses)
      .mockResolvedValueOnce([]) // initial All Projects load
      .mockReturnValueOnce(p1Promise) // Project 1 slow response
      .mockResolvedValueOnce([
        {
          id: 77,
          project_id: 2,
          status: 'completed',
          trigger_source: 'manual',
          gemini_status: 'skipped',
          error_message: null,
          summary: '1 finding',
          total_files_scanned: 9,
          total_findings: 1,
          started_at: '2026-12-02T12:00:00Z',
          completed_at: '2026-12-02T12:00:02Z',
          created_at: '2026-12-02T12:00:00Z',
        },
      ]); // Project 2 fast response
    vi.mocked(apiClient.listRepairs).mockResolvedValue([]);
    vi.mocked(apiClient.listProjectFindings).mockResolvedValue([]);

    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId('topbar-backend-status')).toHaveTextContent('Backend Connected');
    });

    await userEvent.click(screen.getByRole('button', { name: /^analytics$/i }));
    await screen.findByText('Analytics & Telemetry');

    const scopeSelect = screen.getByLabelText('Analytics Project Scope');
    await userEvent.selectOptions(scopeSelect, '1');
    await userEvent.selectOptions(scopeSelect, '2');

    // Project 2 finishes and renders
    expect(await screen.findByTestId('analytics-activity-list')).toHaveTextContent('Analysis #77');

    // Now stale Project 1 resolves out of order -> must NOT overwrite Project 2!
    resolveP1([
      {
        id: 11,
        project_id: 1,
        status: 'completed',
        trigger_source: 'manual',
        gemini_status: 'skipped',
        error_message: null,
        summary: 'stale',
        total_files_scanned: 5,
        total_findings: 1,
        started_at: '2026-12-02T11:00:00Z',
        completed_at: '2026-12-02T11:00:02Z',
        created_at: '2026-12-02T11:00:00Z',
      },
    ]);

    await waitFor(() => {
      expect(screen.getByTestId('analytics-activity-list')).toHaveTextContent('Analysis #77');
      expect(screen.getByTestId('analytics-activity-list')).not.toHaveTextContent('Analysis #11');
      expect(screen.getByTestId('analytics-project-count')).toHaveTextContent('proj-two');
    });
  });

  it('renders login and registration, routes admin vs user dashboards, and enforces UI isolation', async () => {
    vi.mocked(apiClient.getMe).mockRejectedValueOnce(new ApiClientError('Authentication required', 401));
    vi.mocked(apiClient.register).mockResolvedValue({
      id: 2,
      full_name: 'Alice Dev',
      email: 'alice@example.com',
      role: 'user',
      is_active: true,
      created_at: '2026-12-05T10:00:00Z',
    });
    vi.mocked(apiClient.login)
      .mockRejectedValueOnce(new ApiClientError('Invalid email or password.', 401))
      .mockResolvedValueOnce({
        user: {
          id: 2,
          full_name: 'Alice Dev',
          email: 'alice@example.com',
          role: 'user',
          is_active: true,
          created_at: '2026-12-05T10:00:00Z',
        },
        expires_in: 3600,
      });
    vi.mocked(apiClient.getHealth).mockResolvedValue(mockHealth);
    vi.mocked(apiClient.listProjects).mockResolvedValue([]);
    vi.mocked(apiClient.getUserDashboard).mockResolvedValue({
      user: {
        id: 2,
        full_name: 'Alice Dev',
        email: 'alice@example.com',
        role: 'user',
        is_active: true,
        created_at: '2026-12-05T10:00:00Z',
      },
      total_projects: 1,
      total_analyses: 2,
      total_detected_issues: 3,
      severity_counts: { critical: 1, high: 2, medium: 0, low: 0 },
      total_repairs: 1,
      pending_approvals: 1,
      applied_repairs: 0,
      verified_repairs: 0,
      rolled_back_repairs: 0,
      projects: [],
      recent_analyses: [],
      recent_repairs: [],
    });
    vi.mocked(apiClient.logout).mockResolvedValue(undefined);

    render(<App />);
    expect(await screen.findByText('Sign in to your workspace')).toBeInTheDocument();

    // Switch to registration & register user
    await userEvent.click(screen.getByRole('button', { name: /^register$/i }));
    expect(screen.getByText('Create a developer account')).toBeInTheDocument();
    await userEvent.type(screen.getByPlaceholderText('Alex Rivera'), 'Alice Dev');
    await userEvent.type(screen.getByPlaceholderText('developer@example.com'), 'alice@example.com');
    await userEvent.type(screen.getByPlaceholderText('Enter password'), 'Password123');
    await userEvent.type(screen.getByPlaceholderText('Re-enter password'), 'Password123');
    await userEvent.click(screen.getByRole('button', { name: /create account/i }));

    expect(await screen.findByText(/Account created successfully/i)).toBeInTheDocument();

    // Invalid login shows error
    await userEvent.type(screen.getByPlaceholderText('developer@example.com'), 'alice@example.com');
    await userEvent.type(screen.getByPlaceholderText('Enter password'), 'WrongPass1');
    await userEvent.click(screen.getByRole('button', { name: /sign in/i }));
    expect(await screen.findByText('Invalid email or password.')).toBeInTheDocument();

    // Valid user login -> User Dashboard (no Gemini diagnostics, no User Management, no Settings)
    await userEvent.clear(screen.getByPlaceholderText('Enter password'));
    await userEvent.type(screen.getByPlaceholderText('Enter password'), 'Password123');
    await userEvent.click(screen.getByRole('button', { name: /sign in/i }));

    expect(await screen.findByTestId('user-dashboard')).toBeInTheDocument();
    expect(screen.getByText('Welcome back, Alice Dev')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /test gemini connection/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /user management/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^settings$/i })).not.toBeInTheDocument();

    // Logout returns to Login page
    await userEvent.click(screen.getByRole('button', { name: /logout/i }));
    expect(await screen.findByText('Sign in to your workspace')).toBeInTheDocument();
  });
});
