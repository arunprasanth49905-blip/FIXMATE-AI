import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { apiClient } from '../api/client';
import { AnalyticsView } from '../components/AnalyticsView';
import { BugDetectionView } from '../components/BugDetectionView';
import type { BugFindingRead, ProjectRead, RepairRead } from '../types/api';

vi.mock('../api/client', async () => {
  const actual = await vi.importActual<typeof import('../api/client')>('../api/client');
  return {
    ...actual,
    apiClient: {
      listProjectFindings: vi.fn(),
      listAnalysisFindings: vi.fn(),
      updateFinding: vi.fn(),
      listAnalyses: vi.fn(),
      listRepairs: vi.fn(),
    },
  };
});

const mockProject: ProjectRead = {
  id: 1,
  name: 'Lifecycle Project',
  root_path: 'D:/ws/lifecycle',
  repository_url: null,
  language: 'Python',
  description: null,
  status: 'active',
  file_count: 2,
  created_at: '2026-12-05T10:00:00Z',
  updated_at: '2026-12-05T10:00:00Z',
};

const mockFindings: BugFindingRead[] = [
  {
    id: 10,
    analysis_id: 1,
    project_id: 1,
    project_file_id: 5,
    relative_path: 'app.py',
    language: 'Python',
    title: 'Active Critical Eval',
    description: 'Use of eval()',
    severity: 'critical',
    category: 'security',
    rule_id: 'PY-EVAL',
    detection_source: 'Static Analysis',
    suggested_resolution: 'Use ast.literal_eval',
    line_start: 10,
    line_end: 10,
    column_number: 5,
    status: 'open',
    confidence: 0.95,
    created_at: '2026-12-05T10:00:00Z',
    updated_at: '2026-12-05T10:00:00Z',
  },
  {
    id: 11,
    analysis_id: 1,
    project_id: 1,
    project_file_id: 5,
    relative_path: 'app.py',
    language: 'Python',
    title: 'Resolved High Subprocess',
    description: 'shell=True fixed',
    severity: 'high',
    category: 'security',
    rule_id: 'PY-SUB',
    detection_source: 'Static Analysis',
    suggested_resolution: null,
    line_start: 20,
    line_end: 20,
    column_number: 1,
    status: 'resolved',
    confidence: 0.9,
    created_at: '2026-12-05T09:00:00Z',
    updated_at: '2026-12-05T10:30:00Z',
    resolved_at: '2026-12-05T10:30:00Z',
  },
  {
    id: 12,
    analysis_id: 1,
    project_id: 1,
    project_file_id: 6,
    relative_path: 'util.py',
    language: 'Python',
    title: 'In Progress Medium Issue',
    description: 'Patch applied pending verify',
    severity: 'medium',
    category: 'bug',
    rule_id: 'PY-MED',
    detection_source: 'Gemini AI',
    suggested_resolution: null,
    line_start: 5,
    line_end: 5,
    column_number: 2,
    status: 'in_progress',
    confidence: 0.85,
    created_at: '2026-12-05T09:30:00Z',
    updated_at: '2026-12-05T10:15:00Z',
  },
];

describe('BugDetectionView & AnalyticsView Lifecycle Synchronization', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('excludes resolved findings from active severity counts, filters by status, and supports dismiss/reopen', async () => {
    vi.mocked(apiClient.listProjectFindings).mockResolvedValue(mockFindings);
    vi.mocked(apiClient.updateFinding).mockResolvedValue({
      ...mockFindings[0],
      status: 'dismissed',
      dismissal_reason: 'False positive',
    });

    const onFindingMutated = vi.fn();
    render(
      <BugDetectionView
        projects={[mockProject]}
        selectedProjectId={1}
        selectedAnalysisId={null}
        onSelectProject={vi.fn()}
        onClearAnalysisFilter={vi.fn()}
        onFindingMutated={onFindingMutated}
      />
    );

    expect(await screen.findByTestId('findings-total')).toHaveTextContent('3');
    expect(screen.getByTestId('findings-active')).toHaveTextContent('2');
    expect(screen.getByTestId('findings-resolved')).toHaveTextContent('1');
    expect(screen.getByTestId('findings-critical-active')).toHaveTextContent('1');
    // High finding #11 is resolved, so High Active Bugs must be 0
    expect(screen.getByTestId('findings-high-active')).toHaveTextContent('0');
    expect(screen.getByTestId('findings-medium-active')).toHaveTextContent('1');

    // Filter to Resolved shows only the resolved finding
    await userEvent.click(screen.getByRole('tab', { name: /resolved/i }));
    expect(screen.getByTestId('finding-card-11')).toBeInTheDocument();
    expect(screen.queryByTestId('finding-card-10')).not.toBeInTheDocument();

    // Filter back to All and dismiss finding #10
    await userEvent.click(screen.getByRole('tab', { name: /^all/i }));
    await userEvent.click(screen.getByTestId('finding-card-10'));
    await userEvent.type(screen.getByLabelText('Dismissal reason'), 'False positive');
    await userEvent.click(screen.getByRole('button', { name: /^dismiss$/i }));

    await waitFor(() => {
      expect(apiClient.updateFinding).toHaveBeenCalledWith(10, {
        status: 'dismissed',
        dismissal_reason: 'False positive',
      });
    });
    expect(onFindingMutated).toHaveBeenCalledTimes(1);
  });

  it('distinguishes active vs historical findings and repair outcomes in AnalyticsView', async () => {
    vi.mocked(apiClient.listAnalyses).mockResolvedValue([]);
    vi.mocked(apiClient.listProjectFindings).mockResolvedValue(mockFindings);
    vi.mocked(apiClient.listRepairs).mockResolvedValue([
      {
        id: 1,
        bug_finding_id: 11,
        project_id: 1,
        project_name: 'Lifecycle Project',
        project_file_id: 5,
        relative_path: 'app.py',
        language: 'Python',
        analysis_id: 1,
        finding_title: 'Resolved High Subprocess',
        finding_severity: 'high',
        finding_rule_id: 'PY-SUB',
        finding_line_start: 20,
        summary: 'Fixed',
        patch_diff: null,
        status: 'verified',
        verified_by_tests: true,
        original_sha256: 'a',
        proposed_sha256: 'b',
        explanation: null,
        expected_impact: null,
        potential_risks: null,
        verification_recommendations: null,
        generation_status: 'completed',
        approval_status: 'approved',
        application_status: 'applied',
        verification_status: 'passed',
        verification_summary: 'Passed',
        error_message: null,
        applied_at: '2026-12-05T10:20:00Z',
        rolled_back_at: null,
        created_at: '2026-12-05T10:15:00Z',
        updated_at: '2026-12-05T10:30:00Z',
      } as RepairRead,
    ]);

    render(
      <AnalyticsView
        projects={[mockProject]}
        selectedProjectId={1}
        overview={null}
        onSelectProject={vi.fn()}
      />
    );

    expect(await screen.findByTestId('analytics-finding-count')).toHaveTextContent('2');
    expect(screen.getByTestId('analytics-historical-count')).toHaveTextContent('3');
    expect(screen.getByTestId('analytics-resolved-reopened')).toHaveTextContent(
      '1 resolved · 0 reopened'
    );

    // Active scope: High is 0 (resolved)
    expect(screen.getByTestId('analytics-sev-high')).toHaveTextContent('0');

    // Switch to Historical scope: High is 1
    await userEvent.click(screen.getByRole('button', { name: /^historical$/i }));
    expect(screen.getByTestId('analytics-sev-high')).toHaveTextContent('1');
  });
});
