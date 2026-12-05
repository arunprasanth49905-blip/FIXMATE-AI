import {
  Activity,
  AlertCircle,
  ArrowRight,
  BarChart3,
  Bug,
  CheckCircle2,
  Clock,
  FolderGit2,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  SearchCode,
  ShieldAlert,
  Wrench,
} from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiClientError, apiClient } from '../api/client';
import type {
  CodeAnalysisRead,
  ProjectRead,
  RepairRead,
  UserDashboardResponse,
  UserRead,
} from '../types/api';

interface UserDashboardViewProps {
  user: UserRead;
  refreshTrigger?: number;
  onNewAnalysis: () => void;
  onManageProjects: () => void;
  onOpenBugDetection: () => void;
  onOpenRepairs: () => void;
  onOpenAnalytics: () => void;
  onUnauthorized?: () => void;
}

interface ActivityItem {
  id: string;
  kind: 'analysis' | 'repair';
  activityType: string;
  projectName: string;
  statusLabel: string;
  statusTone: 'success' | 'warning' | 'danger' | 'info' | 'neutral';
  detail: string;
  timestamp: string;
  timestampMs: number;
  actionLabel?: string;
  onAction?: () => void;
}

const SEVERITY_ITEMS = [
  { key: 'critical', label: 'Critical', tone: 'critical' },
  { key: 'high', label: 'High', tone: 'high' },
  { key: 'medium', label: 'Medium', tone: 'medium' },
  { key: 'low', label: 'Low', tone: 'low' },
] as const;

function formatTimestamp(iso: string | null | undefined): string {
  if (!iso) return 'Unknown time';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return 'Unknown time';
  return date.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function formatShortDate(iso: string | null | undefined): string {
  if (!iso) return 'Unknown';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return 'Unknown';
  return date.toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  });
}

function getAnalysisTone(status: string): ActivityItem['statusTone'] {
  const normalized = status.toLowerCase();
  if (normalized === 'completed') return 'success';
  if (normalized === 'partial' || normalized === 'running' || normalized === 'pending') {
    return 'warning';
  }
  if (normalized === 'failed') return 'danger';
  return 'neutral';
}

function resolveRepairActivity(repair: RepairRead): {
  activityType: string;
  statusLabel: string;
  statusTone: ActivityItem['statusTone'];
  timestamp: string;
} {
  if (repair.application_status === 'rolled_back') {
    return {
      activityType: 'Repair Rolled Back',
      statusLabel: 'Rolled Back',
      statusTone: 'warning',
      timestamp: repair.rolled_back_at ?? repair.updated_at ?? repair.created_at,
    };
  }
  if (repair.verification_status === 'passed') {
    return {
      activityType: 'Repair Verification',
      statusLabel: 'Verified',
      statusTone: 'success',
      timestamp: repair.updated_at ?? repair.applied_at ?? repair.created_at,
    };
  }
  if (repair.verification_status === 'failed') {
    return {
      activityType: 'Repair Verification',
      statusLabel: 'Verification Failed',
      statusTone: 'danger',
      timestamp: repair.updated_at ?? repair.applied_at ?? repair.created_at,
    };
  }
  if (repair.application_status === 'applied') {
    return {
      activityType: 'Repair Applied',
      statusLabel: 'Applied',
      statusTone: 'success',
      timestamp: repair.applied_at ?? repair.updated_at ?? repair.created_at,
    };
  }
  if (repair.approval_status === 'approved') {
    return {
      activityType: 'Repair Approval',
      statusLabel: 'Approved',
      statusTone: 'info',
      timestamp: repair.updated_at ?? repair.created_at,
    };
  }
  if (repair.approval_status === 'rejected') {
    return {
      activityType: 'Repair Approval',
      statusLabel: 'Rejected',
      statusTone: 'danger',
      timestamp: repair.updated_at ?? repair.created_at,
    };
  }
  return {
    activityType: 'Repair Generated',
    statusLabel: 'Pending Approval',
    statusTone: 'warning',
    timestamp: repair.created_at,
  };
}

export function UserDashboardView({
  user,
  refreshTrigger = 0,
  onNewAnalysis,
  onManageProjects,
  onOpenBugDetection,
  onOpenRepairs,
  onOpenAnalytics,
  onUnauthorized,
}: UserDashboardViewProps) {
  const [data, setData] = useState<UserDashboardResponse | null>(null);
  const [allAnalyses, setAllAnalyses] = useState<CodeAnalysisRead[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const mountedRef = useRef(true);
  const requestSeqRef = useRef(0);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const loadUserDashboard = useCallback(async () => {
    const reqId = ++requestSeqRef.current;
    setLoading(true);
    setError(null);

    try {
      const [dashboardResult, analysesResult] = await Promise.allSettled([
        apiClient.getUserDashboard(),
        apiClient.listAnalyses(),
      ]);

      if (!mountedRef.current || reqId !== requestSeqRef.current) return;

      if (dashboardResult.status === 'rejected') {
        const err = dashboardResult.reason;
        if (err instanceof ApiClientError && err.status === 401) {
          onUnauthorized?.();
          return;
        }
        if (err instanceof ApiClientError) {
          setError(
            err.status !== null
              ? `Server error (HTTP ${err.status}): ${err.message}`
              : err.message
          );
        } else {
          setError('Failed to load your personal workspace summary.');
        }
        return;
      }

      setData(dashboardResult.value);

      if (analysesResult.status === 'fulfilled' && Array.isArray(analysesResult.value)) {
        setAllAnalyses(analysesResult.value);
      } else {
        setAllAnalyses(null);
      }
    } finally {
      if (mountedRef.current && reqId === requestSeqRef.current) {
        setLoading(false);
      }
    }
  }, [onUnauthorized]);

  useEffect(() => {
    void loadUserDashboard();
  }, [loadUserDashboard, refreshTrigger]);

  const projectNameMap = useMemo(() => {
    const map = new Map<number, string>();
    for (const project of data?.projects ?? []) {
      map.set(project.id, project.name);
    }
    return map;
  }, [data?.projects]);

  const analysisBreakdown = useMemo(() => {
    if (!data) {
      return {
        hasCompleteDenominator: false,
        completed: 0,
        failed: 0,
        partial: 0,
        successRate: null as number | null,
      };
    }

    const sourceAnalyses =
      allAnalyses !== null
        ? allAnalyses
        : data.total_analyses <= data.recent_analyses.length
          ? data.recent_analyses
          : null;

    if (!sourceAnalyses) {
      return {
        hasCompleteDenominator: false,
        completed: 0,
        failed: 0,
        partial: 0,
        successRate: null as number | null,
      };
    }

    let completed = 0;
    let failed = 0;
    let partial = 0;

    for (const analysis of sourceAnalyses) {
      const status = analysis.status.toLowerCase();
      if (status === 'completed') completed += 1;
      else if (status === 'failed') failed += 1;
      else if (status === 'partial') partial += 1;
    }

    const total = sourceAnalyses.length;
    const successRate = total > 0 ? Math.round((completed / total) * 100) : null;

    return {
      hasCompleteDenominator: true,
      completed,
      failed,
      partial,
      successRate,
    };
  }, [allAnalyses, data]);

  const severityRows = useMemo(() => {
    const counts = data?.severity_counts ?? {};
    const total = SEVERITY_ITEMS.reduce((sum, item) => sum + (counts[item.key] ?? 0), 0);
    return SEVERITY_ITEMS.map((item) => {
      const count = counts[item.key] ?? 0;
      const pct = total > 0 ? Math.round((count / total) * 100) : 0;
      return {
        ...item,
        count,
        pct,
      };
    });
  }, [data?.severity_counts]);

  const totalSeverityCount = useMemo(
    () => severityRows.reduce((sum, row) => sum + row.count, 0),
    [severityRows]
  );

  const activeBugs = data?.active_bugs ?? data?.total_detected_issues ?? 0;
  const resolvedBugs = data?.resolved_bugs ?? 0;
  const totalHistoricalBugs = data?.total_detected_issues ?? 0;
  const resolutionPct =
    totalHistoricalBugs > 0 ? Math.round((resolvedBugs / totalHistoricalBugs) * 100) : null;
  const allBugsResolved = totalHistoricalBugs > 0 && activeBugs === 0 && resolvedBugs > 0;

  const recentActivities = useMemo<ActivityItem[]>(() => {
    if (!data) return [];

    const analysisItems: ActivityItem[] = data.recent_analyses.map((a) => {
      const ts = a.completed_at ?? a.started_at ?? a.created_at;
      const parsed = Date.parse(ts);
      const projectName = projectNameMap.get(a.project_id) ?? `Project #${a.project_id}`;
      const hasFindings = a.total_findings > 0;
      return {
        id: `ana-${a.id}`,
        kind: 'analysis',
        activityType: hasFindings ? 'Bug detected' : 'Code Analysis',
        projectName,
        statusLabel: a.status,
        statusTone: getAnalysisTone(a.status),
        detail: `${a.total_files_scanned} files scanned · ${a.total_findings} findings`,
        timestamp: ts,
        timestampMs: Number.isNaN(parsed) ? 0 : parsed,
        actionLabel: hasFindings ? 'View Findings' : 'Analyze',
        onAction: hasFindings ? onOpenBugDetection : onNewAnalysis,
      };
    });

    const findingItems: ActivityItem[] = (data.recent_findings ?? [])
      .filter((f) => f.status === 'resolved' || f.status === 'reopened')
      .map((f) => {
        const ts = f.resolved_at ?? f.updated_at ?? f.created_at;
        const parsed = Date.parse(ts);
        const projectName =
          f.project_id !== null && f.project_id !== undefined
            ? projectNameMap.get(f.project_id) ?? `Project #${f.project_id}`
            : 'Workspace';
        const isResolved = f.status === 'resolved';
        return {
          id: `find-${f.id}`,
          kind: 'analysis' as const,
          activityType: isResolved ? 'Bug resolved' : 'Bug reopened',
          projectName,
          statusLabel: isResolved ? 'Resolved' : 'Reopened',
          statusTone: isResolved ? ('success' as const) : ('danger' as const),
          detail: `${f.title}${f.relative_path ? ` (${f.relative_path})` : ''}`,
          timestamp: ts,
          timestampMs: Number.isNaN(parsed) ? 0 : parsed,
          actionLabel: 'View Findings',
          onAction: onOpenBugDetection,
        };
      });

    const repairItems: ActivityItem[] = data.recent_repairs.map((r) => {
      const meta = resolveRepairActivity(r);
      const parsed = Date.parse(meta.timestamp);
      const projectName =
        r.project_name ??
        (r.project_id !== null ? projectNameMap.get(r.project_id) ?? `Project #${r.project_id}` : 'Workspace');
      return {
        id: `rep-${r.id}`,
        kind: 'repair',
        activityType: meta.activityType,
        projectName,
        statusLabel: meta.statusLabel,
        statusTone: meta.statusTone,
        detail: r.finding_title ? `${r.finding_title} — ${r.summary}` : r.summary,
        timestamp: meta.timestamp,
        timestampMs: Number.isNaN(parsed) ? 0 : parsed,
        actionLabel: 'View Repairs',
        onAction: onOpenRepairs,
      };
    });

    return [...findingItems, ...repairItems, ...analysisItems]
      .sort((a, b) => b.timestampMs - a.timestampMs)
      .slice(0, 8);
  }, [data, onNewAnalysis, onOpenBugDetection, onOpenRepairs, projectNameMap]);

  if (loading && !data) {
    return (
      <section className="card" aria-live="polite" data-testid="user-dashboard-loading">
        <div className="empty-state">
          <div className="empty-icon">
            <Loader2 size={22} className="spin" />
          </div>
          <h2 className="empty-title">Loading Your Developer Workspace...</h2>
          <p className="empty-desc">
            Fetching your personal projects, bug detection findings, and repair activity.
          </p>
        </div>
      </section>
    );
  }

  const projectsList: ProjectRead[] = data?.projects ?? [];

  return (
    <div className="dashboard-stack" data-testid="user-dashboard">
      {error && (
        <div className="alert alert-danger" role="alert">
          <div className="alert-body">
            <AlertCircle size={18} />
            <div>
              <div className="alert-title">Unable to load dashboard</div>
              <div>{error}</div>
            </div>
          </div>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => void loadUserDashboard()}
          >
            <RefreshCw size={14} />
            <span>Retry</span>
          </button>
        </div>
      )}

      {/* A. Welcome Header */}
      <section className="card user-welcome-card">
        <div className="section-toolbar">
          <div className="user-welcome-copy">
            <h2 className="section-heading">Welcome back, {user.full_name}</h2>
            <p className="section-sub">
              Manage your projects, detect bugs, and improve your code quality.
            </p>
          </div>
          <div className="toolbar-actions">
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => void loadUserDashboard()}
              disabled={loading}
              aria-label="Refresh dashboard"
            >
              <RefreshCw size={14} className={loading ? 'spin' : ''} />
              <span>Refresh</span>
            </button>
            <button type="button" className="btn btn-secondary" onClick={onManageProjects}>
              <Plus size={14} />
              <span>Create Project</span>
            </button>
            <button type="button" className="btn btn-primary" onClick={onNewAnalysis}>
              <Play size={14} />
              <span>New Analysis</span>
            </button>
          </div>
        </div>
      </section>

      {/* B. Personal Statistics */}
      <section className="metrics-grid metrics-grid-5" aria-label="Personal workspace summary">
        <article className="metric-card" data-testid="stat-card-projects">
          <div className="metric-top">
            <span className="metric-label">My Projects</span>
            <span className="metric-icon-badge metric-icon-blue" aria-hidden="true">
              <FolderGit2 size={17} />
            </span>
          </div>
          <div className="metric-value">{data?.total_projects ?? 0}</div>
          <div className="metric-sub">Owned coding workspaces</div>
        </article>

        <article className="metric-card" data-testid="stat-card-bugs">
          <div className="metric-top">
            <span className="metric-label">Active Bugs</span>
            <span className="metric-icon-badge metric-icon-red" aria-hidden="true">
              <Bug size={17} />
            </span>
          </div>
          <div className="metric-value">{activeBugs}</div>
          <div className="metric-sub">
            Open, in progress, or reopened ({totalHistoricalBugs} historical)
          </div>
        </article>

        <article className="metric-card" data-testid="stat-card-resolved">
          <div className="metric-top">
            <span className="metric-label">Resolved Bugs</span>
            <span className="metric-icon-badge metric-icon-green" aria-hidden="true">
              <CheckCircle2 size={17} />
            </span>
          </div>
          <div className="metric-value">{resolvedBugs}</div>
          <div className="metric-sub">
            {resolutionPct !== null
              ? `${resolutionPct}% resolution rate`
              : 'No historical bugs recorded'}
          </div>
        </article>

        <article className="metric-card" data-testid="stat-card-analyses">
          <div className="metric-top">
            <span className="metric-label">Analyses</span>
            <span className="metric-icon-badge metric-icon-indigo" aria-hidden="true">
              <SearchCode size={17} />
            </span>
          </div>
          <div className="metric-value">{data?.total_analyses ?? 0}</div>
          <div className="metric-sub">
            {analysisBreakdown.hasCompleteDenominator
              ? `Completed: ${analysisBreakdown.completed} · Failed: ${analysisBreakdown.failed} · Partial: ${analysisBreakdown.partial}`
              : 'Personal code analysis runs'}
          </div>
        </article>

        <article className="metric-card" data-testid="stat-card-repairs">
          <div className="metric-top">
            <span className="metric-label">Code Repairs</span>
            <span className="metric-icon-badge metric-icon-green" aria-hidden="true">
              <Wrench size={17} />
            </span>
          </div>
          <div className="metric-value">{data?.total_repairs ?? 0}</div>
          <div className="metric-sub">
            Pending: {data?.pending_approvals ?? 0} · Applied: {data?.applied_repairs ?? 0} ·
            Verified: {data?.verified_repairs ?? 0} · Rolled back: {data?.rolled_back_repairs ?? 0}
          </div>
        </article>
      </section>

      {/* C & D. Main Two-Column Section */}
      <div className="grid-2 user-main-grid">
        {/* C. My Development Workspace */}
        <section className="card" data-testid="workspace-projects-card">
          <div className="card-header">
            <div className="card-title-group">
              <h3 className="card-title">
                <FolderGit2 size={17} />
                <span>My Development Workspace</span>
              </h3>
              <p className="card-subtitle">Personal projects owned by {user.email}</p>
            </div>
            <div className="toolbar-actions">
              <button type="button" className="btn btn-secondary" onClick={onManageProjects}>
                <Plus size={14} />
                <span>New Project</span>
              </button>
              <button type="button" className="btn btn-secondary" onClick={onManageProjects}>
                <span>Manage Projects</span>
              </button>
            </div>
          </div>

          {projectsList.length === 0 ? (
            <div className="empty-state">
              <div className="empty-icon">
                <FolderGit2 size={20} />
              </div>
              <h4 className="empty-title">No personal projects yet</h4>
              <p className="empty-desc">
                Create your first project workspace to index files, run bug detection, and generate
                repairs.
              </p>
              <button type="button" className="btn btn-primary" onClick={onManageProjects}>
                <Plus size={14} />
                <span>Create Project</span>
              </button>
            </div>
          ) : (
            <div className="workspace-project-list">
              {projectsList.slice(0, 6).map((project) => (
                <div key={project.id} className="workspace-project-row">
                  <div className="workspace-project-main">
                    <div className="workspace-project-title-line">
                      <span className="workspace-project-name">{project.name}</span>
                      <span className="lang-badge lang-badge-blue">
                        {project.language || 'Mixed'}
                      </span>
                    </div>
                    <div className="workspace-project-meta">
                      <span>{project.file_count} files</span>
                      <span>·</span>
                      <span>Updated {formatShortDate(project.updated_at)}</span>
                    </div>
                  </div>
                  <div className="workspace-project-actions">
                    <span
                      className={`status-chip ${
                        project.status === 'active' ? 'success' : 'warning'
                      }`}
                    >
                      <span className="status-dot" />
                      <span>{project.status}</span>
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        {/* D. Bug Severity Overview */}
        <section className="card" data-testid="severity-overview-card">
          <div className="card-header">
            <div className="card-title-group">
              <h3 className="card-title">
                <ShieldAlert size={17} />
                <span>Bug Severity Overview</span>
              </h3>
              <p className="card-subtitle">Active findings distribution (open, in progress, reopened)</p>
            </div>
            <div className="toolbar-actions">
              <button type="button" className="btn btn-secondary" onClick={onOpenBugDetection}>
                <span>Findings</span>
              </button>
              <button type="button" className="btn btn-secondary" onClick={onOpenAnalytics}>
                <BarChart3 size={14} />
                <span>Analytics</span>
              </button>
            </div>
          </div>

          {allBugsResolved ? (
            <div className="alert alert-success" data-testid="all-bugs-resolved-banner">
              <div className="alert-body">
                <CheckCircle2 size={18} />
                <div>
                  <div className="alert-title">All detected bugs have been resolved.</div>
                  <div>
                    {resolvedBugs} of {totalHistoricalBugs} historical findings resolved (100%).
                    Active Critical, High, Medium, and Low counts are now 0.
                  </div>
                </div>
              </div>
            </div>
          ) : totalSeverityCount === 0 ? (
            <div className="empty-state">
              <div className="empty-icon">
                <Bug size={20} />
              </div>
              <h4 className="empty-title">No active bug findings</h4>
              <p className="empty-desc">
                Run a code analysis on one of your projects to view Critical, High, Medium, and Low
                active severity findings.
              </p>
              <button type="button" className="btn btn-secondary" onClick={onNewAnalysis}>
                <Play size={14} />
                <span>New Analysis</span>
              </button>
            </div>
          ) : (
            <div className="severity-breakdown-list">
              {severityRows.map((row) => (
                <div key={row.key} className="severity-row" data-testid={`severity-row-${row.key}`}>
                  <div className="severity-row-header">
                    <span className={`severity-pill severity-pill-${row.tone}`}>{row.label}</span>
                    <span className="severity-count">
                      {row.count} <span className="severity-pct">({row.pct}%)</span>
                    </span>
                  </div>
                  <div className="severity-bar-track" aria-hidden="true">
                    <div
                      className={`severity-bar-fill severity-bar-${row.tone}`}
                      style={{ width: `${row.pct}%` }}
                    />
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>

      {/* F. Code Quality and Repair Summary */}
      <section className="card" data-testid="quality-repair-summary-card">
        <div className="card-header">
          <div className="card-title-group">
            <h3 className="card-title">
              <CheckCircle2 size={17} />
              <span>Code Quality and Repair Summary</span>
            </h3>
            <p className="card-subtitle">
              Verified outcomes from your personal analyses and repair pipeline
            </p>
          </div>
          <button type="button" className="btn btn-secondary" onClick={onOpenAnalytics}>
            <BarChart3 size={14} />
            <span>Full Analytics</span>
          </button>
        </div>

        <div className="quality-summary-grid">
          <div className="quality-summary-item">
            <span className="kv-label">Analysis Success Rate</span>
            <span className="quality-summary-value" data-testid="analysis-success-rate">
              {analysisBreakdown.successRate !== null
                ? `${analysisBreakdown.successRate}%`
                : data && data.total_analyses === 0
                  ? 'No runs yet'
                  : 'Unavailable'}
            </span>
            <span className="quality-summary-hint">
              {analysisBreakdown.hasCompleteDenominator && data && data.total_analyses > 0
                ? `${analysisBreakdown.completed} of ${data.total_analyses} runs completed`
                : 'Requires complete run history'}
            </span>
          </div>

          <div className="quality-summary-item">
            <span className="kv-label">Historical vs Resolved</span>
            <span className="quality-summary-value" data-testid="resolution-percentage">
              {resolutionPct !== null ? `${resolutionPct}%` : 'No bugs yet'}
            </span>
            <span className="quality-summary-hint">
              {totalHistoricalBugs} historical · {resolvedBugs} resolved · {activeBugs} active
            </span>
          </div>

          <div className="quality-summary-item">
            <span className="kv-label">Repair Verification Results</span>
            <span className="quality-summary-value">{data?.verified_repairs ?? 0}</span>
            <span className="quality-summary-hint">
              {data && data.total_repairs > 0
                ? `Verified of ${data.total_repairs} total repairs`
                : 'No repairs generated yet'}
            </span>
          </div>

          <div className="quality-summary-item">
            <span className="kv-label">Applied vs Pending Repairs</span>
            <span className="quality-summary-value">
              {data?.applied_repairs ?? 0} / {data?.pending_approvals ?? 0}
            </span>
            <span className="quality-summary-hint">
              Applied: {data?.applied_repairs ?? 0} · Pending: {data?.pending_approvals ?? 0} ·
              Rolled back: {data?.rolled_back_repairs ?? 0}
            </span>
          </div>
        </div>
      </section>

      {/* E. Recent Activity */}
      <section className="card" data-testid="recent-activity-card">
        <div className="card-header">
          <div className="card-title-group">
            <h3 className="card-title">
              <Activity size={17} />
              <span>Recent Activity</span>
            </h3>
            <p className="card-subtitle">
              Your latest code analyses, bug detection runs, and repair lifecycle updates
            </p>
          </div>
          <button type="button" className="btn btn-secondary" onClick={onOpenRepairs}>
            <Wrench size={14} />
            <span>View Repairs</span>
          </button>
        </div>

        {recentActivities.length === 0 ? (
          <div className="empty-state">
            <div className="empty-icon">
              <Clock size={20} />
            </div>
            <h4 className="empty-title">No recent activity yet</h4>
            <p className="empty-desc">
              Once you run a code analysis or generate a repair, your latest runs and repair
              updates will appear here.
            </p>
            <button type="button" className="btn btn-primary" onClick={onNewAnalysis}>
              <Play size={14} />
              <span>Run First Analysis</span>
            </button>
          </div>
        ) : (
          <div className="activity-feed">
            {recentActivities.map((item) => (
              <div key={item.id} className="activity-row" data-testid={`activity-item-${item.id}`}>
                <div className="activity-row-main">
                  <div className="activity-row-top">
                    <span className="activity-type-badge">
                      {item.kind === 'analysis' ? <SearchCode size={13} /> : <Wrench size={13} />}
                      <span>{item.activityType}</span>
                    </span>
                    <span className="activity-project-name">{item.projectName}</span>
                    <span className={`status-chip ${item.statusTone === 'info' || item.statusTone === 'neutral' ? '' : item.statusTone}`}>
                      <span className="status-dot" />
                      <span>{item.statusLabel}</span>
                    </span>
                  </div>
                  <div className="activity-detail">{item.detail}</div>
                </div>

                <div className="activity-row-meta">
                  <span className="activity-time">{formatTimestamp(item.timestamp)}</span>
                  {item.actionLabel && item.onAction && (
                    <button
                      type="button"
                      className="btn btn-secondary activity-action-btn"
                      onClick={item.onAction}
                    >
                      <span>{item.actionLabel}</span>
                      <ArrowRight size={13} />
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
