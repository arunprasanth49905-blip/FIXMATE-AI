import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiClientError, apiClient } from '../api/client';
import { UserDashboardView } from '../components/UserDashboardView';
import type {
  CodeAnalysisRead,
  ProjectRead,
  RepairRead,
  UserDashboardResponse,
  UserRead,
} from '../types/api';

vi.mock('../api/client', async () => {
  const actual = await vi.importActual<typeof import('../api/client')>('../api/client');
  return {
    ...actual,
    apiClient: {
      getUserDashboard: vi.fn(),
      listAnalyses: vi.fn(),
    },
  };
});

const aliceUser: UserRead = {
  id: 2,
  full_name: 'Alice Developer',
  email: 'alice@example.com',
  role: 'user',
  is_active: true,
  created_at: '2026-12-01T10:00:00Z',
};

const bobUser: UserRead = {
  id: 3,
  full_name: 'Bob Engineer',
  email: 'bob@example.com',
  role: 'user',
  is_active: true,
  created_at: '2026-12-02T10:00:00Z',
};

const aliceProject: ProjectRead = {
  id: 101,
  name: 'Alice Billing API',
  root_path: 'D:/workspaces/alice-billing',
  repository_url: null,
  language: 'Python',
  description: 'Payment microservice',
  status: 'active',
  file_count: 14,
  created_at: '2026-12-01T11:00:00Z',
  updated_at: '2026-12-05T09:00:00Z',
};

const bobProject: ProjectRead = {
  id: 202,
  name: 'Bob Secret Repo',
  root_path: 'D:/workspaces/bob-secret',
  repository_url: null,
  language: 'TypeScript',
  description: 'Private Bob workspace',
  status: 'active',
  file_count: 9,
  created_at: '2026-12-02T11:00:00Z',
  updated_at: '2026-12-05T08:00:00Z',
};

const aliceAnalyses: CodeAnalysisRead[] = [
  {
    id: 11,
    project_id: 101,
    status: 'completed',
    trigger_source: 'manual',
    gemini_status: 'success',
    error_message: null,
    summary: 'Found 4 security and logic issues.',
    total_files_scanned: 14,
    total_findings: 4,
    started_at: '2026-12-05T09:00:00Z',
    completed_at: '2026-12-05T09:02:00Z',
    created_at: '2026-12-05T09:00:00Z',
  },
  {
    id: 12,
    project_id: 101,
    status: 'partial',
    trigger_source: 'manual',
    gemini_status: 'rate_limited',
    error_message: null,
    summary: 'Static scan completed.',
    total_files_scanned: 14,
    total_findings: 0,
    started_at: '2026-12-05T08:00:00Z',
    completed_at: '2026-12-05T08:01:00Z',
    created_at: '2026-12-05T08:00:00Z',
  },
  {
    id: 13,
    project_id: 101,
    status: 'failed',
    trigger_source: 'manual',
    gemini_status: 'error',
    error_message: 'Timeout',
    summary: null,
    total_files_scanned: 0,
    total_findings: 0,
    started_at: '2026-12-04T15:00:00Z',
    completed_at: '2026-12-04T15:01:00Z',
    created_at: '2026-12-04T15:00:00Z',
  },
];

const aliceRepairs: RepairRead[] = [
  {
    id: 51,
    bug_finding_id: 301,
    project_id: 101,
    project_name: 'Alice Billing API',
    project_file_id: 1001,
    relative_path: 'app/main.py',
    language: 'Python',
    analysis_id: 11,
    finding_title: 'SQL Injection in query',
    finding_severity: 'critical',
    finding_rule_id: 'PY-SQLI-01',
    finding_line_start: 42,
    summary: 'Use parameterized query',
    patch_diff: null,
    status: 'verified',
    verified_by_tests: true,
    original_sha256: 'abc',
    proposed_sha256: 'def',
    explanation: null,
    expected_impact: null,
    potential_risks: null,
    verification_recommendations: null,
    generation_status: 'completed',
    approval_status: 'approved',
    application_status: 'applied',
    verification_status: 'passed',
    verification_summary: 'Resolved',
    error_message: null,
    applied_at: '2026-12-05T09:10:00Z',
    rolled_back_at: null,
    created_at: '2026-12-05T09:05:00Z',
    updated_at: '2026-12-05T09:12:00Z',
  },
  {
    id: 52,
    bug_finding_id: 302,
    project_id: 101,
    project_name: 'Alice Billing API',
    project_file_id: 1002,
    relative_path: 'app/auth.py',
    language: 'Python',
    analysis_id: 11,
    finding_title: 'Weak hash algorithm',
    finding_severity: 'high',
    finding_rule_id: 'PY-CRYPTO-02',
    finding_line_start: 18,
    summary: 'Switch from MD5 to SHA-256',
    patch_diff: null,
    status: 'pending',
    verified_by_tests: false,
    original_sha256: 'ghi',
    proposed_sha256: 'jkl',
    explanation: null,
    expected_impact: null,
    potential_risks: null,
    verification_recommendations: null,
    generation_status: 'completed',
    approval_status: 'awaiting_approval',
    application_status: 'not_applied',
    verification_status: 'not_verified',
    verification_summary: null,
    error_message: null,
    applied_at: null,
    rolled_back_at: null,
    created_at: '2026-12-05T09:06:00Z',
    updated_at: '2026-12-05T09:06:00Z',
  },
];

const aliceDashboard: UserDashboardResponse = {
  user: aliceUser,
  total_projects: 1,
  total_analyses: 3,
  total_detected_issues: 5,
  active_bugs: 4,
  resolved_bugs: 1,
  in_progress_bugs: 0,
  reopened_bugs: 0,
  dismissed_bugs: 0,
  severity_counts: { critical: 1, high: 2, medium: 1, low: 0 },
  total_repairs: 2,
  pending_approvals: 1,
  applied_repairs: 1,
  verified_repairs: 1,
  rolled_back_repairs: 0,
  projects: [aliceProject],
  recent_analyses: aliceAnalyses,
  recent_repairs: aliceRepairs,
  recent_findings: [],
};

const emptyDashboard: UserDashboardResponse = {
  user: aliceUser,
  total_projects: 0,
  total_analyses: 0,
  total_detected_issues: 0,
  severity_counts: { critical: 0, high: 0, medium: 0, low: 0 },
  total_repairs: 0,
  pending_approvals: 0,
  applied_repairs: 0,
  verified_repairs: 0,
  rolled_back_repairs: 0,
  projects: [],
  recent_analyses: [],
  recent_repairs: [],
};

function renderUserDashboard(
  overrides: Partial<React.ComponentProps<typeof UserDashboardView>> = {}
) {
  const callbacks = {
    onNewAnalysis: vi.fn(),
    onManageProjects: vi.fn(),
    onOpenBugDetection: vi.fn(),
    onOpenRepairs: vi.fn(),
    onOpenAnalytics: vi.fn(),
    onUnauthorized: vi.fn(),
    ...overrides,
  };
  return {
    ...render(<UserDashboardView user={aliceUser} {...callbacks} />),
    callbacks,
  };
}

describe('UserDashboardView', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders loading state initially, then full layout, personal statistics, severity breakdown, and recent activity', async () => {
    let resolveDashboard!: (value: UserDashboardResponse) => void;
    vi.mocked(apiClient.getUserDashboard).mockImplementation(
      () =>
        new Promise<UserDashboardResponse>((resolve) => {
          resolveDashboard = resolve;
        })
    );
    vi.mocked(apiClient.listAnalyses).mockResolvedValue(aliceAnalyses);

    renderUserDashboard();

    expect(screen.getByTestId('user-dashboard-loading')).toBeInTheDocument();
    expect(screen.getByText('Loading Your Developer Workspace...')).toBeInTheDocument();

    resolveDashboard(aliceDashboard);

    expect(await screen.findByTestId('user-dashboard')).toBeInTheDocument();
    expect(screen.getByText('Welcome back, Alice Developer')).toBeInTheDocument();
    expect(
      screen.getByText('Manage your projects, detect bugs, and improve your code quality.')
    ).toBeInTheDocument();

    // 4 stat cards
    const projCard = screen.getByTestId('stat-card-projects');
    expect(within(projCard).getByText('My Projects')).toBeInTheDocument();
    expect(within(projCard).getByText('1')).toBeInTheDocument();

    const bugsCard = screen.getByTestId('stat-card-bugs');
    expect(within(bugsCard).getByText('Active Bugs')).toBeInTheDocument();
    expect(within(bugsCard).getByText('4')).toBeInTheDocument();

    const resolvedCard = screen.getByTestId('stat-card-resolved');
    expect(within(resolvedCard).getByText('Resolved Bugs')).toBeInTheDocument();
    expect(within(resolvedCard).getByText('1')).toBeInTheDocument();
    expect(screen.getByTestId('resolution-percentage')).toHaveTextContent('20%');

    const analysesCard = screen.getByTestId('stat-card-analyses');
    expect(within(analysesCard).getByText('Analyses')).toBeInTheDocument();
    expect(within(analysesCard).getByText('3')).toBeInTheDocument();
    expect(
      within(analysesCard).getByText('Completed: 1 · Failed: 1 · Partial: 1')
    ).toBeInTheDocument();

    const repairsCard = screen.getByTestId('stat-card-repairs');
    expect(within(repairsCard).getByText('Code Repairs')).toBeInTheDocument();
    expect(within(repairsCard).getByText('2')).toBeInTheDocument();
    expect(
      within(repairsCard).getByText(/Pending: 1 · Applied: 1 · Verified: 1 · Rolled back: 0/)
    ).toBeInTheDocument();

    // My Development Workspace
    const workspaceCard = screen.getByTestId('workspace-projects-card');
    expect(within(workspaceCard).getByText('Alice Billing API')).toBeInTheDocument();
    expect(within(workspaceCard).getByText('Python')).toBeInTheDocument();
    expect(within(workspaceCard).getByText('14 files')).toBeInTheDocument();

    // Bug Severity Overview
    expect(screen.getByTestId('severity-row-critical')).toHaveTextContent('1 (25%)');
    expect(screen.getByTestId('severity-row-high')).toHaveTextContent('2 (50%)');
    expect(screen.getByTestId('severity-row-medium')).toHaveTextContent('1 (25%)');
    expect(screen.getByTestId('severity-row-low')).toHaveTextContent('0 (0%)');

    // Code Quality & Repair Summary (1 of 3 completed = 33%)
    expect(screen.getByTestId('analysis-success-rate')).toHaveTextContent('33%');

    // Recent Activity
    const activityCard = screen.getByTestId('recent-activity-card');
    expect(within(activityCard).getByText('Bug detected')).toBeInTheDocument();
    expect(within(activityCard).getByText('Repair Verification')).toBeInTheDocument();
    expect(within(activityCard).getByText('Repair Generated')).toBeInTheDocument();
    expect(within(activityCard).getAllByText('Alice Billing API').length).toBeGreaterThan(0);

    // Absence of Gemini testing and administrator controls
    expect(screen.queryByText(/gemini/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/user management/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/system health/i)).not.toBeInTheDocument();
  });

  it('renders clean empty states when user has no projects, analyses, findings, or activity', async () => {
    vi.mocked(apiClient.getUserDashboard).mockResolvedValue(emptyDashboard);
    vi.mocked(apiClient.listAnalyses).mockResolvedValue([]);

    renderUserDashboard();

    expect(await screen.findByText('No personal projects yet')).toBeInTheDocument();
    expect(screen.getByText('No active bug findings')).toBeInTheDocument();
    expect(screen.getByText('No recent activity yet')).toBeInTheDocument();
    expect(screen.getByTestId('analysis-success-rate')).toHaveTextContent('No runs yet');
  });

  it('displays success banner when all historical bugs have been resolved', async () => {
    vi.mocked(apiClient.getUserDashboard).mockResolvedValue({
      ...aliceDashboard,
      total_detected_issues: 2,
      active_bugs: 0,
      resolved_bugs: 2,
      severity_counts: { critical: 0, high: 0, medium: 0, low: 0 },
    });
    vi.mocked(apiClient.listAnalyses).mockResolvedValue(aliceAnalyses);

    renderUserDashboard();

    expect(await screen.findByTestId('all-bugs-resolved-banner')).toBeInTheDocument();
    expect(screen.getByText('All detected bugs have been resolved.')).toBeInTheDocument();
    expect(screen.getByTestId('resolution-percentage')).toHaveTextContent('100%');
  });

  it('does not compute a misleading analysis success rate when full analysis denominator is unavailable', async () => {
    vi.mocked(apiClient.getUserDashboard).mockResolvedValue({
      ...aliceDashboard,
      total_analyses: 20, // more than recent_analyses.length (3)
    });
    vi.mocked(apiClient.listAnalyses).mockRejectedValue(new Error('listAnalyses unavailable'));

    renderUserDashboard();

    expect(await screen.findByTestId('user-dashboard')).toBeInTheDocument();
    expect(screen.getByTestId('analysis-success-rate')).toHaveTextContent('Unavailable');
    expect(screen.getByText('Requires complete run history')).toBeInTheDocument();
  });

  it('renders error state with Retry and recovers on retry', async () => {
    vi.mocked(apiClient.getUserDashboard)
      .mockRejectedValueOnce(new ApiClientError('Backend timeout', 503, 'SERVICE_UNAVAILABLE'))
      .mockResolvedValueOnce(aliceDashboard);
    vi.mocked(apiClient.listAnalyses).mockResolvedValue(aliceAnalyses);

    renderUserDashboard();

    expect(await screen.findByRole('alert')).toHaveTextContent('Backend timeout');
    await userEvent.click(screen.getByRole('button', { name: /retry/i }));

    expect(await screen.findByText('Welcome back, Alice Developer')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('handles refresh button and navigation callbacks', async () => {
    vi.mocked(apiClient.getUserDashboard).mockResolvedValue(aliceDashboard);
    vi.mocked(apiClient.listAnalyses).mockResolvedValue(aliceAnalyses);

    const { callbacks } = renderUserDashboard();
    expect(await screen.findByTestId('user-dashboard')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /refresh dashboard/i }));
    await waitFor(() => {
      expect(apiClient.getUserDashboard).toHaveBeenCalledTimes(2);
    });

    await userEvent.click(screen.getByRole('button', { name: /^create project$/i }));
    await userEvent.click(screen.getByRole('button', { name: /^manage projects$/i }));
    expect(callbacks.onManageProjects).toHaveBeenCalledTimes(2);

    await userEvent.click(screen.getByRole('button', { name: /^new analysis$/i }));
    expect(callbacks.onNewAnalysis).toHaveBeenCalledTimes(1);

    await userEvent.click(screen.getByRole('button', { name: /^findings$/i }));
    expect(callbacks.onOpenBugDetection).toHaveBeenCalledTimes(1);

    await userEvent.click(screen.getByRole('button', { name: /^analytics$/i }));
    expect(callbacks.onOpenAnalytics).toHaveBeenCalledTimes(1);

    await userEvent.click(screen.getAllByRole('button', { name: /^view repairs$/i })[0]);
    expect(callbacks.onOpenRepairs).toHaveBeenCalledTimes(1);
  });

  it('prevents cross-user data leakage when user changes and handles 401 expiration', async () => {
    vi.mocked(apiClient.getUserDashboard)
      .mockResolvedValueOnce(aliceDashboard)
      .mockResolvedValueOnce({
        ...emptyDashboard,
        user: bobUser,
        total_projects: 1,
        projects: [bobProject],
      });
    vi.mocked(apiClient.listAnalyses).mockResolvedValue([]);

    const callbacks = {
      onNewAnalysis: vi.fn(),
      onManageProjects: vi.fn(),
      onOpenBugDetection: vi.fn(),
      onOpenRepairs: vi.fn(),
      onOpenAnalytics: vi.fn(),
      onUnauthorized: vi.fn(),
    };

    const { rerender } = render(
      <UserDashboardView user={aliceUser} refreshTrigger={0} {...callbacks} />
    );

    const workspaceCard = await screen.findByTestId('workspace-projects-card');
    expect(within(workspaceCard).getByText('Alice Billing API')).toBeInTheDocument();
    expect(screen.queryByText('Bob Secret Repo')).not.toBeInTheDocument();

    rerender(<UserDashboardView user={bobUser} refreshTrigger={1} {...callbacks} />);

    expect(
      await within(screen.getByTestId('workspace-projects-card')).findByText('Bob Secret Repo')
    ).toBeInTheDocument();
    expect(screen.queryByText('Alice Billing API')).not.toBeInTheDocument();

    // 401 triggers onUnauthorized
    vi.mocked(apiClient.getUserDashboard).mockRejectedValueOnce(
      new ApiClientError('Session expired', 401, 'UNAUTHORIZED')
    );
    rerender(<UserDashboardView user={bobUser} refreshTrigger={2} {...callbacks} />);

    await waitFor(() => {
      expect(callbacks.onUnauthorized).toHaveBeenCalledTimes(1);
    });
  });
});
