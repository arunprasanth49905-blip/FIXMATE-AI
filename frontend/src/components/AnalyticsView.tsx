import {
  Activity,
  AlertCircle,
  BarChart3,
  CheckCircle2,
  FolderGit2,
  Loader2,
  RefreshCw,
  Wrench,
} from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiClientError, apiClient } from '../api/client';
import type {
  BugFindingRead,
  CodeAnalysisRead,
  DashboardOverviewResponse,
  ProjectRead,
  RepairRead,
} from '../types/api';

interface AnalyticsViewProps {
  projects: ProjectRead[];
  selectedProjectId: number | null;
  overview: DashboardOverviewResponse | null;
  refreshTrigger?: number;
  onSelectProject: (projectId: number | null) => void;
}

const SEVERITY_ORDER = ['critical', 'high', 'medium', 'low', 'informational'] as const;

export function AnalyticsView({
  projects,
  selectedProjectId,
  overview,
  refreshTrigger = 0,
  onSelectProject,
}: AnalyticsViewProps) {
  const [analyses, setAnalyses] = useState<CodeAnalysisRead[]>([]);
  const [findings, setFindings] = useState<BugFindingRead[]>([]);
  const [repairs, setRepairs] = useState<RepairRead[]>([]);
  const [severityScope, setSeverityScope] = useState<'active' | 'historical'>('active');
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const requestSeqRef = useRef(0);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const loadAnalytics = useCallback(async () => {
    const reqId = ++requestSeqRef.current;
    setLoading(true);
    setError(null);
    try {
      if (selectedProjectId !== null) {
        const [projAnalyses, projFindings, projRepairs] = await Promise.all([
          apiClient.listAnalyses(selectedProjectId),
          apiClient.listProjectFindings(selectedProjectId),
          apiClient.listRepairs({ projectId: selectedProjectId }),
        ]);
        if (!mountedRef.current || reqId !== requestSeqRef.current) return;
        setAnalyses(projAnalyses);
        setFindings(projFindings);
        setRepairs(projRepairs);
      } else {
        const [allAnalyses, allRepairs] = await Promise.all([
          apiClient.listAnalyses(),
          apiClient.listRepairs(),
        ]);
        if (!mountedRef.current || reqId !== requestSeqRef.current) return;
        setAnalyses(allAnalyses);
        setFindings([]);
        setRepairs(allRepairs);
      }
    } catch (err) {
      if (!mountedRef.current || reqId !== requestSeqRef.current) return;
      const msg =
        err instanceof ApiClientError
          ? err.message
          : 'Unable to load analytics metrics from the backend.';
      setError(msg);
    } finally {
      if (mountedRef.current && reqId === requestSeqRef.current) {
        setLoading(false);
      }
    }
  }, [selectedProjectId]);

  useEffect(() => {
    void loadAnalytics();
  }, [loadAnalytics, refreshTrigger]);

  const selectedProject = useMemo(
    () => projects.find((p) => p.id === selectedProjectId) ?? null,
    [projects, selectedProjectId]
  );

  const totalFiles = useMemo(() => {
    if (selectedProject) return selectedProject.file_count;
    return projects.reduce((sum, p) => sum + p.file_count, 0);
  }, [projects, selectedProject]);

  const visibleFindings = useMemo(() => {
    const seen = new Set<string>();
    const deduped: BugFindingRead[] = [];
    for (const f of findings) {
      if (f.status === 'dismissed' && f.dismissal_reason === 'Superseded by newer analysis') {
        continue;
      }
      const key =
        f.project_file_id !== null
          ? `file:${f.project_file_id}:${(f.rule_id ?? '').trim()}:${f.title.trim()}`
          : `id:${f.id}`;
      if (seen.has(key)) continue;
      seen.add(key);
      deduped.push(f);
    }
    return deduped;
  }, [findings]);

  const openFindings = useMemo(
    () =>
      visibleFindings.filter((f) => {
        const s = f.status.toLowerCase();
        return s === 'open' || s === 'in_progress' || s === 'reopened';
      }),
    [visibleFindings]
  );

  const resolvedFindingsCount = useMemo(
    () => visibleFindings.filter((f) => f.status.toLowerCase() === 'resolved').length,
    [visibleFindings]
  );

  const reopenedFindingsCount = useMemo(
    () => visibleFindings.filter((f) => f.status.toLowerCase() === 'reopened').length,
    [visibleFindings]
  );

  const openFindingsCount = useMemo<number | null>(() => {
    if (selectedProjectId !== null) {
      return openFindings.length;
    }
    return overview ? (overview.active_bugs ?? overview.total_open_findings) : null;
  }, [selectedProjectId, openFindings.length, overview]);

  const severitySourceFindings = severityScope === 'active' ? openFindings : visibleFindings;

  const severityCounts = useMemo(() => {
    const counts: Record<string, number> = {
      critical: 0,
      high: 0,
      medium: 0,
      low: 0,
      informational: 0,
    };
    for (const f of severitySourceFindings) {
      const key = f.severity.toLowerCase();
      counts[key] = (counts[key] ?? 0) + 1;
    }
    return counts;
  }, [severitySourceFindings]);

  const repairStats = useMemo(() => {
    const generated = repairs.length;
    const completed = repairs.filter((r) => r.application_status === 'applied').length;
    const rolledBack = repairs.filter((r) => r.application_status === 'rolled_back').length;
    const verified = repairs.filter(
      (r) =>
        r.verification_status === 'passed' ||
        r.verification_status === 'failed' ||
        r.verification_status === 'inconclusive'
    );
    const passed = verified.filter((r) => r.verification_status === 'passed').length;
    const failed = verified.filter((r) => r.verification_status === 'failed').length;
    const successRate =
      verified.length > 0 ? `${Math.round((passed / verified.length) * 100)}%` : null;
    return {
      generated,
      completed,
      rolledBack,
      passed,
      failed,
      verifiedCount: verified.length,
      successRate,
    };
  }, [repairs]);

  const sortedActivity = useMemo(() => {
    return [...analyses]
      .filter((a) => Boolean(a.completed_at || a.created_at))
      .sort((a, b) => {
        const ta = new Date(a.completed_at || a.created_at).getTime();
        const tb = new Date(b.completed_at || b.created_at).getTime();
        return tb - ta;
      })
      .slice(0, 10);
  }, [analyses]);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
      <section className="card">
        <div className="card-header">
          <div className="card-title-group">
            <h2 className="card-title">
              <BarChart3 size={17} />
              <span>Analytics &amp; Telemetry</span>
            </h2>
            <p className="card-subtitle">
              Real metrics computed from analyses, findings, and repairs
            </p>
          </div>
          <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
            <label htmlFor="analytics-project-select" className="kv-label">
              Project Scope
            </label>
            <select
              id="analytics-project-select"
              aria-label="Analytics Project Scope"
              className="field-input"
              value={selectedProjectId !== null ? String(selectedProjectId) : 'all'}
              onChange={(e) => {
                const val = e.target.value;
                onSelectProject(val === 'all' ? null : Number(val));
              }}
            >
              <option value="all">All Projects ({projects.length})</option>
              {projects.map((p) => (
                <option key={p.id} value={String(p.id)}>
                  {p.name}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => void loadAnalytics()}
              disabled={loading}
            >
              <RefreshCw size={14} className={loading ? 'spin' : ''} />
              <span>Refresh</span>
            </button>
          </div>
        </div>

        {error && (
          <div className="alert alert-danger" role="alert">
            <div className="alert-body">
              <AlertCircle size={18} />
              <div>
                <div className="alert-title">Analytics Load Error</div>
                <div>{error}</div>
              </div>
            </div>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => void loadAnalytics()}
            >
              Retry
            </button>
          </div>
        )}

        {loading ? (
          <div className="empty-state" aria-live="polite">
            <div className="empty-icon">
              <Loader2 size={20} className="spin" />
            </div>
            <h3 className="empty-title">Loading Analytics...</h3>
            <p className="empty-desc">Fetching real project analyses, findings, and repairs.</p>
          </div>
        ) : (
          <div className="kv-list">
            <div className="kv-item">
              <span className="kv-label">
                {selectedProject ? 'Selected Project' : 'Analyzed Projects'}
              </span>
              <span className="kv-value" data-testid="analytics-project-count">
                {selectedProject ? selectedProject.name : (overview?.total_projects ?? projects.length)}
              </span>
            </div>
            <div className="kv-item">
              <span className="kv-label">Indexed Files</span>
              <span className="kv-value" data-testid="analytics-file-count">
                {totalFiles}
              </span>
            </div>
            <div className="kv-item">
              <span className="kv-label">Total Analyses</span>
              <span className="kv-value" data-testid="analytics-analysis-count">
                {analyses.length}
              </span>
            </div>
            <div className="kv-item">
              <span className="kv-label">Active Bugs</span>
              <span className="kv-value" data-testid="analytics-finding-count">
                {openFindingsCount !== null ? openFindingsCount : 'Unavailable'}
              </span>
            </div>
            {selectedProjectId !== null && (
              <>
                <div className="kv-item">
                  <span className="kv-label">Historical Findings</span>
                  <span className="kv-value" data-testid="analytics-historical-count">
                    {visibleFindings.length}
                  </span>
                </div>
                <div className="kv-item">
                  <span className="kv-label">Resolved / Reopened</span>
                  <span className="kv-value" data-testid="analytics-resolved-reopened">
                    {resolvedFindingsCount} resolved · {reopenedFindingsCount} reopened
                  </span>
                </div>
              </>
            )}
          </div>
        )}
      </section>

      {!loading && (
        <div className="grid-2">
          {/* Severity Breakdown */}
          <section className="card">
            <div className="card-header">
              <div className="card-title-group">
                <h3 className="card-title">
                  <FolderGit2 size={16} />
                  <span>
                    {severityScope === 'active'
                      ? 'Active Findings by Severity'
                      : 'Historical Findings by Severity'}
                  </span>
                </h3>
                <p className="card-subtitle">
                  {selectedProject
                    ? `${severityScope === 'active' ? 'Active' : 'Historical'} findings breakdown for ${selectedProject.name}`
                    : 'Select a project to inspect finding severity distribution'}
                </p>
              </div>
              {selectedProjectId !== null && (
                <div className="toolbar-actions">
                  <button
                    type="button"
                    className={`btn ${severityScope === 'active' ? 'btn-primary' : 'btn-secondary'}`}
                    onClick={() => setSeverityScope('active')}
                  >
                    Active
                  </button>
                  <button
                    type="button"
                    className={`btn ${severityScope === 'historical' ? 'btn-primary' : 'btn-secondary'}`}
                    onClick={() => setSeverityScope('historical')}
                  >
                    Historical
                  </button>
                </div>
              )}
            </div>

            {selectedProjectId === null ? (
              <div className="empty-state">
                <h4 className="empty-title">Select a Project</h4>
                <p className="empty-desc">
                  Choose a specific project above to compute findings by severity without
                  redundant workspace-wide queries.
                </p>
              </div>
            ) : severitySourceFindings.length === 0 ? (
              <div className="empty-state">
                <h4 className="empty-title">
                  {severityScope === 'active' ? 'No Active Findings' : 'No Historical Findings'}
                </h4>
                <p className="empty-desc">
                  {severityScope === 'active'
                    ? `No active findings remain for ${selectedProject?.name}.`
                    : `No findings recorded yet for ${selectedProject?.name}.`}
                </p>
              </div>
            ) : (
              <div className="kv-list" data-testid="analytics-severity-list">
                {SEVERITY_ORDER.map((sev) => (
                  <div key={sev} className="kv-item">
                    <span className="kv-label" style={{ textTransform: 'capitalize' }}>
                      {sev}
                    </span>
                    <span className="kv-value" data-testid={`analytics-sev-${sev}`}>
                      {severityCounts[sev] ?? 0}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Repair Metrics */}
          <section className="card">
            <div className="card-header">
              <div className="card-title-group">
                <h3 className="card-title">
                  <Wrench size={16} />
                  <span>Repair Outcomes</span>
                </h3>
                <p className="card-subtitle">
                  Generated, applied, and verification metrics from /api/v1/repairs
                </p>
              </div>
            </div>

            {repairStats.generated === 0 ? (
              <div className="empty-state">
                <h4 className="empty-title">No Repairs Generated Yet</h4>
                <p className="empty-desc">
                  Repair counts and verified success rates will populate once repairs are created.
                </p>
              </div>
            ) : (
              <div className="kv-list" data-testid="analytics-repair-stats">
                <div className="kv-item">
                  <span className="kv-label">Repairs Generated</span>
                  <span className="kv-value" data-testid="analytics-repairs-generated">
                    {repairStats.generated}
                  </span>
                </div>
                <div className="kv-item">
                  <span className="kv-label">Repairs Applied</span>
                  <span className="kv-value" data-testid="analytics-repairs-applied">
                    {repairStats.completed}
                  </span>
                </div>
                <div className="kv-item">
                  <span className="kv-label">Verified Passed</span>
                  <span className="kv-value" data-testid="analytics-repairs-passed">
                    {repairStats.passed} / {repairStats.verifiedCount}
                  </span>
                </div>
                <div className="kv-item">
                  <span className="kv-label">Verified Success Rate</span>
                  <span className="kv-value" data-testid="analytics-repair-rate">
                    {repairStats.successRate ?? 'N/A (no verified repairs)'}
                  </span>
                </div>
                <div className="kv-item">
                  <span className="kv-label">Failed / Rolled Back</span>
                  <span className="kv-value" data-testid="analytics-repairs-failed-rollback">
                    {repairStats.failed} failed · {repairStats.rolledBack} rolled back
                  </span>
                </div>
              </div>
            )}
          </section>
        </div>
      )}

      {/* Analysis Activity Over Time */}
      {!loading && (
        <section className="card">
          <div className="card-header">
            <div className="card-title-group">
              <h3 className="card-title">
                <Activity size={16} />
                <span>Analysis Activity Timeline</span>
              </h3>
              <p className="card-subtitle">Chronological scan runs with real timestamps</p>
            </div>
          </div>

          {sortedActivity.length === 0 ? (
            <div className="empty-state">
              <h4 className="empty-title">No Analysis Runs Yet</h4>
              <p className="empty-desc">Run a project scan in Code Analysis to view activity.</p>
            </div>
          ) : (
            <div className="kv-list" data-testid="analytics-activity-list">
              {sortedActivity.map((a) => (
                <div
                  key={a.id}
                  className="kv-item"
                  style={{ flexDirection: 'row', justifyContent: 'space-between', gap: '12px' }}
                >
                  <span className="kv-value">
                    Analysis #{a.id} — {a.total_files_scanned} files, {a.total_findings} findings
                  </span>
                  <span className="kv-label" style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                    <CheckCircle2 size={13} />
                    <span>
                      {a.status} ({a.completed_at || a.created_at})
                    </span>
                  </span>
                </div>
              ))}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
