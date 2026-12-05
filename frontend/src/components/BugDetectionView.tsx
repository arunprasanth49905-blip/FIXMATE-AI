import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  Bug,
  CheckCircle2,
  Loader2,
  RefreshCw,
  RotateCcw,
  Search,
  Wrench,
  XCircle,
} from 'lucide-react';
import { ApiClientError, apiClient } from '../api/client';
import type { BugFindingRead, ProjectRead, RepairRead } from '../types/api';

interface BugDetectionViewProps {
  projects: ProjectRead[];
  selectedProjectId: number | null;
  selectedAnalysisId: number | null;
  refreshTrigger?: number;
  onSelectProject: (projectId: number | null) => void;
  onClearAnalysisFilter: () => void;
  onRepairGenerated?: (repair: RepairRead) => void;
  onFindingMutated?: () => void;
}

const ACTIVE_STATUSES = new Set(['open', 'in_progress', 'reopened']);

const STATUS_FILTER_OPTIONS = [
  { id: 'all', label: 'All' },
  { id: 'open', label: 'Open' },
  { id: 'in_progress', label: 'In Progress' },
  { id: 'resolved', label: 'Resolved' },
  { id: 'reopened', label: 'Reopened' },
  { id: 'dismissed', label: 'Dismissed' },
] as const;

const SEVERITY_BADGE_CLASS: Record<string, string> = {
  critical: 'danger',
  high: 'danger',
  medium: 'warning',
  low: '',
  informational: '',
};

const STATUS_META: Record<string, { label: string; badgeClass: string }> = {
  open: { label: 'Open', badgeClass: 'finding-status-open' },
  in_progress: { label: 'In Progress', badgeClass: 'finding-status-in-progress' },
  resolved: { label: 'Resolved', badgeClass: 'finding-status-resolved' },
  reopened: { label: 'Reopened', badgeClass: 'finding-status-reopened' },
  dismissed: { label: 'Dismissed', badgeClass: 'finding-status-dismissed' },
};

function formatFindingTimestamp(iso: string | null | undefined): string {
  if (!iso) return 'Unknown';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return 'Unknown';
  return date.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function getStatusMeta(status: string) {
  const key = status.toLowerCase();
  return STATUS_META[key] ?? { label: status, badgeClass: 'finding-status-dismissed' };
}

export function BugDetectionView({
  projects,
  selectedProjectId,
  selectedAnalysisId,
  refreshTrigger = 0,
  onSelectProject,
  onClearAnalysisFilter,
  onRepairGenerated,
  onFindingMutated,
}: BugDetectionViewProps) {
  const [findings, setFindings] = useState<BugFindingRead[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [generatingFindingId, setGeneratingFindingId] = useState<number | null>(null);
  const [updatingFindingId, setUpdatingFindingId] = useState<number | null>(null);
  const [repairGenError, setRepairGenError] = useState<string | null>(null);
  const [dismissReason, setDismissReason] = useState<string>('');

  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [severityFilter, setSeverityFilter] = useState<string>('all');
  const [languageFilter, setLanguageFilter] = useState<string>('all');
  const [fileFilter, setFileFilter] = useState<string>('all');
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [activeFindingId, setActiveFindingId] = useState<number | null>(null);

  const activeProjectId = selectedProjectId ?? projects[0]?.id ?? null;
  const loadRequestIdRef = useRef(0);

  const loadFindings = useCallback(async () => {
    const requestId = ++loadRequestIdRef.current;
    if (selectedAnalysisId === null && activeProjectId === null) {
      setFindings([]);
      setActiveFindingId(null);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const data =
        selectedAnalysisId !== null
          ? await apiClient.listAnalysisFindings(selectedAnalysisId)
          : await apiClient.listProjectFindings(activeProjectId!);
      if (requestId !== loadRequestIdRef.current) return;
      setFindings(data);
      setActiveFindingId((prev) =>
        prev && data.some((d) => d.id === prev) ? prev : data[0]?.id ?? null
      );
    } catch (err) {
      if (requestId !== loadRequestIdRef.current) return;
      setError(err instanceof ApiClientError ? err.message : 'Failed to load bug findings.');
      setFindings([]);
    } finally {
      if (requestId === loadRequestIdRef.current) {
        setLoading(false);
      }
    }
  }, [activeProjectId, selectedAnalysisId]);

  useEffect(() => {
    setStatusFilter('all');
    setFileFilter('all');
    setSeverityFilter('all');
    setLanguageFilter('all');
    setSearchQuery('');
  }, [activeProjectId, selectedAnalysisId]);

  useEffect(() => {
    void loadFindings();
  }, [loadFindings, refreshTrigger]);

  // Keep latest finding state per unique bug in project-level view; keep exact snapshot in analysis view
  const visibleBaseFindings = useMemo(() => {
    if (selectedAnalysisId !== null) return findings;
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
  }, [findings, selectedAnalysisId]);

  const counts = useMemo(() => {
    const summary = {
      total: visibleBaseFindings.length,
      active: 0,
      resolved: 0,
      critical: 0,
      high: 0,
      medium: 0,
      low: 0,
      informational: 0,
      byStatus: {
        all: visibleBaseFindings.length,
        open: 0,
        in_progress: 0,
        resolved: 0,
        reopened: 0,
        dismissed: 0,
      } as Record<string, number>,
    };

    for (const f of visibleBaseFindings) {
      const status = f.status.toLowerCase();
      summary.byStatus[status] = (summary.byStatus[status] ?? 0) + 1;
      if (status === 'resolved') {
        summary.resolved += 1;
      }
      if (ACTIVE_STATUSES.has(status)) {
        summary.active += 1;
        const sev = f.severity.toLowerCase();
        if (sev === 'critical') summary.critical += 1;
        else if (sev === 'high') summary.high += 1;
        else if (sev === 'medium') summary.medium += 1;
        else if (sev === 'low') summary.low += 1;
        else if (sev === 'informational') summary.informational += 1;
      }
    }
    return summary;
  }, [visibleBaseFindings]);

  const availableLanguages = useMemo(
    () =>
      Array.from(
        new Set(visibleBaseFindings.map((f) => f.language).filter((l): l is string => Boolean(l)))
      ).sort(),
    [visibleBaseFindings]
  );

  const availableFiles = useMemo(
    () =>
      Array.from(
        new Set(
          visibleBaseFindings.map((f) => f.relative_path).filter((p): p is string => Boolean(p))
        )
      ).sort(),
    [visibleBaseFindings]
  );

  const filteredFindings = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return visibleBaseFindings.filter((f) => {
      if (statusFilter !== 'all' && f.status.toLowerCase() !== statusFilter) {
        return false;
      }
      if (severityFilter !== 'all' && f.severity.toLowerCase() !== severityFilter) {
        return false;
      }
      if (languageFilter !== 'all' && (f.language ?? '') !== languageFilter) {
        return false;
      }
      if (fileFilter !== 'all' && (f.relative_path ?? '') !== fileFilter) {
        return false;
      }
      if (q) {
        const hay = `${f.title} ${f.description} ${f.relative_path ?? ''} ${f.rule_id ?? ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [visibleBaseFindings, statusFilter, severityFilter, languageFilter, fileFilter, searchQuery]);

  const selectedFinding =
    filteredFindings.find((f) => f.id === activeFindingId) ?? filteredFindings[0] ?? null;

  const handleStatusUpdate = async (
    findingId: number,
    nextStatus: string,
    reason?: string | null
  ) => {
    setUpdatingFindingId(findingId);
    setRepairGenError(null);
    try {
      const updated = await apiClient.updateFinding(findingId, {
        status: nextStatus,
        dismissal_reason: reason ?? null,
      });
      setFindings((prev) => prev.map((f) => (f.id === findingId ? updated : f)));
      setDismissReason('');
      onFindingMutated?.();
    } catch (err) {
      setRepairGenError(
        err instanceof ApiClientError ? err.message : 'Failed to update finding status.'
      );
    } finally {
      setUpdatingFindingId(null);
    }
  };

  if (projects.length === 0) {
    return (
      <section className="card">
        <div className="empty-state">
          <div className="empty-icon">
            <Bug size={22} />
          </div>
          <h2 className="empty-title">No Projects Registered</h2>
          <p className="empty-desc">
            Register a project and run Code Analysis to inspect detected bugs here.
          </p>
        </div>
      </section>
    );
  }

  return (
    <>
      <section className="card">
        <div className="card-header">
          <div className="card-title-group">
            <h2 className="card-title">
              <Bug size={17} />
              <span>Bug Detection Findings</span>
            </h2>
            <p className="card-subtitle">
              {selectedAnalysisId !== null
                ? `Showing findings for Analysis #${selectedAnalysisId} only`
                : 'Persistent finding lifecycle across analyses and verified repairs'}
            </p>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap' }}>
            {selectedAnalysisId !== null && (
              <button
                type="button"
                className="btn btn-secondary"
                onClick={onClearAnalysisFilter}
              >
                Showing Analysis #{selectedAnalysisId} (Show All)
              </button>
            )}
            <select
              aria-label="Filter by project"
              value={activeProjectId ?? ''}
              onChange={(e) => {
                onClearAnalysisFilter();
                onSelectProject(Number(e.target.value));
              }}
              style={{
                padding: '7px 10px',
                borderRadius: '8px',
                border: '1px solid var(--border-strong)',
                background: 'var(--bg-surface)',
              }}
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => void loadFindings()}
              disabled={loading}
              aria-label="Refresh findings"
            >
              <RefreshCw size={14} className={loading ? 'spin' : ''} />
              <span>Refresh</span>
            </button>
          </div>
        </div>

        {/* Summary cards */}
        <div className="bug-summary-grid" data-testid="bug-detection-summary">
          <div className="kv-item">
            <span className="kv-label">Total Findings</span>
            <span className="kv-value" data-testid="findings-total">
              {counts.total}
            </span>
          </div>
          <div className="kv-item">
            <span className="kv-label">Active Bugs</span>
            <span className="kv-value" data-testid="findings-active">
              {counts.active}
            </span>
          </div>
          <div className="kv-item">
            <span className="kv-label">Resolved Bugs</span>
            <span className="kv-value" data-testid="findings-resolved">
              {counts.resolved}
            </span>
          </div>
          <div className="kv-item">
            <span className="kv-label">Critical Active Bugs</span>
            <span className="kv-value" data-testid="findings-critical-active">
              {counts.critical}
            </span>
          </div>
          <div className="kv-item">
            <span className="kv-label">High Active Bugs</span>
            <span className="kv-value" data-testid="findings-high-active">
              {counts.high}
            </span>
          </div>
          <div className="kv-item">
            <span className="kv-label">Medium Active Bugs</span>
            <span className="kv-value" data-testid="findings-medium-active">
              {counts.medium}
            </span>
          </div>
          <div className="kv-item">
            <span className="kv-label">Low Active Bugs</span>
            <span className="kv-value" data-testid="findings-low-active">
              {counts.low}
            </span>
          </div>
        </div>

        {/* Status Filter Tabs */}
        <div className="finding-status-tabs" role="tablist" aria-label="Filter by resolution status">
          {STATUS_FILTER_OPTIONS.map((opt) => (
            <button
              key={opt.id}
              type="button"
              role="tab"
              aria-selected={statusFilter === opt.id}
              className={`finding-filter-pill ${statusFilter === opt.id ? 'active' : ''}`}
              onClick={() => setStatusFilter(opt.id)}
            >
              <span>{opt.label}</span>
              <span className="finding-filter-count">{counts.byStatus[opt.id] ?? 0}</span>
            </button>
          ))}
        </div>

        <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap', alignItems: 'center' }}>
          <div style={{ position: 'relative', flex: '1 1 220px' }}>
            <Search
              size={14}
              style={{
                position: 'absolute',
                left: '10px',
                top: '50%',
                transform: 'translateY(-50%)',
                color: 'var(--text-muted)',
              }}
            />
            <input
              type="text"
              aria-label="Search findings"
              placeholder="Search findings..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              style={{
                width: '100%',
                padding: '8px 10px 8px 30px',
                borderRadius: '8px',
                border: '1px solid var(--border-strong)',
              }}
            />
          </div>

          <select
            aria-label="Filter by severity"
            value={severityFilter}
            onChange={(e) => setSeverityFilter(e.target.value)}
            style={{
              padding: '8px 10px',
              borderRadius: '8px',
              border: '1px solid var(--border-strong)',
              background: 'var(--bg-surface)',
            }}
          >
            <option value="all">All Severities</option>
            <option value="critical">Critical</option>
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
            <option value="informational">Informational</option>
          </select>

          <select
            aria-label="Filter by language"
            value={languageFilter}
            onChange={(e) => setLanguageFilter(e.target.value)}
            style={{
              padding: '8px 10px',
              borderRadius: '8px',
              border: '1px solid var(--border-strong)',
              background: 'var(--bg-surface)',
            }}
          >
            <option value="all">All Languages</option>
            {availableLanguages.map((lang) => (
              <option key={lang} value={lang}>
                {lang}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter by file"
            value={fileFilter}
            onChange={(e) => setFileFilter(e.target.value)}
            style={{
              padding: '8px 10px',
              borderRadius: '8px',
              border: '1px solid var(--border-strong)',
              background: 'var(--bg-surface)',
            }}
          >
            <option value="all">All Files</option>
            {availableFiles.map((path) => (
              <option key={path} value={path}>
                {path}
              </option>
            ))}
          </select>
        </div>

        {error && (
          <div className="alert alert-danger" role="alert">
            <div className="alert-body">
              <AlertCircle size={16} />
              <span>{error}</span>
            </div>
            <button type="button" className="btn btn-secondary" onClick={() => void loadFindings()}>
              <RefreshCw size={14} />
              <span>Retry</span>
            </button>
          </div>
        )}
      </section>

      {loading ? (
        <section className="card">
          <div className="empty-state">
            <Loader2 size={20} className="spin" />
            <p className="empty-desc">Loading bug findings...</p>
          </div>
        </section>
      ) : filteredFindings.length === 0 ? (
        <section className="card">
          <div className="empty-state">
            <h3 className="empty-title">No Findings Match Current Filters</h3>
            <p className="empty-desc">
              Run Code Analysis on an indexed project or adjust your status/severity/file filters.
            </p>
          </div>
        </section>
      ) : (
        <div className="grid-2">
          <section className="card">
            <h3 className="card-title">Findings ({filteredFindings.length})</h3>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              {filteredFindings.map((finding) => {
                const isSelected = selectedFinding?.id === finding.id;
                const chipClass = SEVERITY_BADGE_CLASS[finding.severity.toLowerCase()] ?? '';
                const statusMeta = getStatusMeta(finding.status);
                return (
                  <button
                    key={finding.id}
                    type="button"
                    data-testid={`finding-card-${finding.id}`}
                    onClick={() => setActiveFindingId(finding.id)}
                    className="kv-item"
                    style={{
                      textAlign: 'left',
                      border: isSelected
                        ? '1px solid var(--brand-primary)'
                        : '1px solid var(--border-color)',
                      background: isSelected ? 'var(--brand-soft)' : 'var(--bg-subtle)',
                      gap: '6px',
                    }}
                  >
                    <div
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        gap: '8px',
                        alignItems: 'flex-start',
                        flexWrap: 'wrap',
                      }}
                    >
                      <span className="kv-value">{finding.title}</span>
                      <div style={{ display: 'flex', gap: '6px', alignItems: 'center', flexWrap: 'wrap' }}>
                        <span className={`status-chip ${chipClass}`}>{finding.severity}</span>
                        <span className={`finding-status-badge ${statusMeta.badgeClass}`}>
                          {statusMeta.label}
                        </span>
                      </div>
                    </div>
                    <span className="card-subtitle">
                      {finding.relative_path ?? 'Unknown file'}
                      {finding.line_start ? `:${finding.line_start}` : ''}
                      {finding.column_number ? `:${finding.column_number}` : ''} ·{' '}
                      {finding.detection_source} · Updated{' '}
                      {formatFindingTimestamp(finding.updated_at ?? finding.created_at)}
                    </span>
                  </button>
                );
              })}
            </div>
          </section>

          <section className="card">
            <h3 className="card-title">Finding Details</h3>
            {selectedFinding && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
                <div className="kv-list">
                  <div className="kv-item">
                    <span className="kv-label">File &amp; Location</span>
                    <span className="kv-value">
                      {selectedFinding.relative_path ?? 'N/A'}
                      {selectedFinding.line_start ? ` (Line ${selectedFinding.line_start}` : ''}
                      {selectedFinding.column_number
                        ? `, Col ${selectedFinding.column_number})`
                        : selectedFinding.line_start
                          ? ')'
                          : ''}
                    </span>
                  </div>
                  <div className="kv-item">
                    <span className="kv-label">Source &amp; Confidence</span>
                    <span className="kv-value">
                      {selectedFinding.detection_source}
                      {selectedFinding.confidence !== null
                        ? ` (${Math.round(selectedFinding.confidence * 100)}%)`
                        : ''}
                    </span>
                  </div>
                  <div className="kv-item">
                    <span className="kv-label">Resolution Status</span>
                    <span className="kv-value">
                      <span
                        className={`finding-status-badge ${getStatusMeta(selectedFinding.status).badgeClass}`}
                      >
                        {getStatusMeta(selectedFinding.status).label}
                      </span>
                    </span>
                  </div>
                  <div className="kv-item">
                    <span className="kv-label">Last Updated</span>
                    <span className="kv-value">
                      {formatFindingTimestamp(
                        selectedFinding.updated_at ?? selectedFinding.created_at
                      )}
                    </span>
                  </div>
                </div>

                {selectedFinding.resolved_at && (
                  <div className="alert alert-success">
                    <div className="alert-body">
                      <CheckCircle2 size={16} />
                      <span>
                        Resolved on {formatFindingTimestamp(selectedFinding.resolved_at)}
                      </span>
                    </div>
                  </div>
                )}

                {selectedFinding.dismissal_reason && (
                  <div className="kv-item">
                    <span className="kv-label">Dismissal Reason</span>
                    <span className="kv-value" style={{ fontWeight: 400 }}>
                      {selectedFinding.dismissal_reason}
                    </span>
                  </div>
                )}

                <div className="kv-item">
                  <span className="kv-label">Explanation</span>
                  <span className="kv-value" style={{ fontWeight: 400 }}>
                    {selectedFinding.description}
                  </span>
                </div>

                {selectedFinding.suggested_resolution && (
                  <div className="kv-item">
                    <span className="kv-label">Suggested Resolution</span>
                    <span className="kv-value" style={{ fontWeight: 400 }}>
                      {selectedFinding.suggested_resolution}
                    </span>
                  </div>
                )}

                {repairGenError && (
                  <div className="alert alert-danger" role="alert">
                    <div className="alert-body">
                      <AlertCircle size={16} />
                      <span>{repairGenError}</span>
                    </div>
                  </div>
                )}

                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    gap: '8px',
                    flexWrap: 'wrap',
                    alignItems: 'center',
                  }}
                >
                  {selectedFinding.status !== 'dismissed' &&
                    selectedFinding.status !== 'resolved' && (
                      <div style={{ display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }}>
                        <input
                          type="text"
                          aria-label="Dismissal reason"
                          placeholder="Optional dismissal reason..."
                          value={dismissReason}
                          onChange={(e) => setDismissReason(e.target.value)}
                          style={{
                            padding: '7px 10px',
                            borderRadius: '8px',
                            border: '1px solid var(--border-strong)',
                            fontSize: '12.5px',
                          }}
                        />
                        <button
                          type="button"
                          className="btn btn-secondary"
                          disabled={updatingFindingId === selectedFinding.id}
                          onClick={() =>
                            void handleStatusUpdate(
                              selectedFinding.id,
                              'dismissed',
                              dismissReason.trim() || 'Dismissed by user'
                            )
                          }
                        >
                          <XCircle size={14} />
                          <span>Dismiss</span>
                        </button>
                      </div>
                    )}

                  {(selectedFinding.status === 'dismissed' ||
                    selectedFinding.status === 'resolved') && (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={updatingFindingId === selectedFinding.id}
                      onClick={() => void handleStatusUpdate(selectedFinding.id, 'reopened')}
                    >
                      <RotateCcw size={14} />
                      <span>Reopen Finding</span>
                    </button>
                  )}

                  {selectedFinding.project_id !== null &&
                    selectedFinding.project_file_id !== null &&
                    onRepairGenerated && (
                      <button
                        type="button"
                        className="btn btn-primary"
                        disabled={
                          generatingFindingId !== null || selectedFinding.status === 'resolved'
                        }
                        onClick={async () => {
                          if (
                            selectedFinding.project_id === null ||
                            selectedFinding.project_file_id === null
                          ) {
                            return;
                          }
                          setGeneratingFindingId(selectedFinding.id);
                          setRepairGenError(null);
                          try {
                            const repair = await apiClient.generateRepair({
                              project_id: selectedFinding.project_id,
                              file_id: selectedFinding.project_file_id,
                              analysis_id: selectedFinding.analysis_id,
                              finding_id: selectedFinding.id,
                            });
                            onRepairGenerated(repair);
                          } catch (err) {
                            setRepairGenError(
                              err instanceof ApiClientError
                                ? err.message
                                : 'Failed to generate AI repair.'
                            );
                          } finally {
                            setGeneratingFindingId(null);
                          }
                        }}
                      >
                        {generatingFindingId === selectedFinding.id ? (
                          <Loader2 size={14} className="spin" />
                        ) : (
                          <Wrench size={14} />
                        )}
                        <span>
                          {generatingFindingId === selectedFinding.id
                            ? 'Generating Repair...'
                            : selectedFinding.status === 'resolved'
                              ? 'Already Resolved'
                              : 'Generate AI Repair'}
                        </span>
                      </button>
                    )}
                </div>
              </div>
            )}
          </section>
        </div>
      )}
    </>
  );
}
