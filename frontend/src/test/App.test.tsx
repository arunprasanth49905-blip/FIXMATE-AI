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
});
