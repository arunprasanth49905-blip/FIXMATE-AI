import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertCircle, Bug, Loader2, RefreshCw, Search, Wrench } from 'lucide-react';
import { ApiClientError, apiClient } from '../api/client';
import type { BugFindingRead, ProjectRead, RepairRead } from '../types/api';

interface BugDetectionViewProps {
  projects: ProjectRead[];
  selectedProjectId: number | null;
  selectedAnalysisId: number | null;
  onSelectProject: (projectId: number | null) => void;
  onClearAnalysisFilter: () => void;
  onRepairGenerated?: (repair: RepairRead) => void;
}

const SEVERITY_BADGE_CLASS: Record<string, string> = {
  critical: 'danger',
  high: 'danger',
  medium: 'warning',
  low: '',
  informational: '',
};

export function BugDetectionView({
  projects,
  selectedProjectId,
  selectedAnalysisId,
  onSelectProject,
  onClearAnalysisFilter,
  onRepairGenerated,
}: BugDetectionViewProps) {
  const [findings, setFindings] = useState<BugFindingRead[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [generatingFindingId, setGeneratingFindingId] = useState<number | null>(null);
  const [repairGenError, setRepairGenError] = useState<string | null>(null);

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
    setFindings([]);
    setActiveFindingId(null);
    try {
      const data =
        selectedAnalysisId !== null
          ? await apiClient.listAnalysisFindings(selectedAnalysisId)
          : await apiClient.listProjectFindings(activeProjectId!);
      if (requestId !== loadRequestIdRef.current) return;
      setFindings(data);
      setActiveFindingId(data[0]?.id ?? null);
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
    setFileFilter('all');
    setSeverityFilter('all');
    setLanguageFilter('all');
    setSearchQuery('');
  }, [activeProjectId, selectedAnalysisId]);

  useEffect(() => {
    void loadFindings();
  }, [loadFindings]);

  const counts = useMemo(() => {
    const summary = {
      total: findings.length,
      critical: 0,
      high: 0,
      medium: 0,
      low: 0,
      informational: 0,
    };
    for (const f of findings) {
      const sev = f.severity.toLowerCase();
      if (sev in summary && sev !== 'total') {
        summary[sev as keyof Omit<typeof summary, 'total'>] += 1;
      }
    }
    return summary;
  }, [findings]);

  const availableLanguages = useMemo(
    () =>
      Array.from(
        new Set(findings.map((f) => f.language).filter((l): l is string => Boolean(l)))
      ).sort(),
    [findings]
  );

  const availableFiles = useMemo(
    () =>
      Array.from(
        new Set(findings.map((f) => f.relative_path).filter((p): p is string => Boolean(p)))
      ).sort(),
    [findings]
  );

  const filteredFindings = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return findings.filter((f) => {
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
  }, [findings, severityFilter, languageFilter, fileFilter, searchQuery]);

  const selectedFinding =
    filteredFindings.find((f) => f.id === activeFindingId) ?? filteredFindings[0] ?? null;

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
                : 'Showing aggregated findings across all analyses for this project'}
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
          </div>
        </div>

        <div className="grid-3">
          <div className="kv-item">
            <span className="kv-label">Total Findings</span>
            <span className="kv-value" data-testid="findings-total">
              {counts.total}
            </span>
          </div>
          <div className="kv-item">
            <span className="kv-label">Critical / High</span>
            <span className="kv-value">
              {counts.critical} Critical · {counts.high} High
            </span>
          </div>
          <div className="kv-item">
            <span className="kv-label">Medium / Low / Info</span>
            <span className="kv-value">
              {counts.medium} Med · {counts.low} Low · {counts.informational} Info
            </span>
          </div>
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
              Run Code Analysis on an indexed project or adjust your severity/file filters.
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
                return (
                  <button
                    key={finding.id}
                    type="button"
                    onClick={() => setActiveFindingId(finding.id)}
                    className="kv-item"
                    style={{
                      textAlign: 'left',
                      border: isSelected
                        ? '1px solid var(--brand-primary)'
                        : '1px solid var(--border-color)',
                      background: isSelected ? 'var(--brand-soft)' : 'var(--bg-subtle)',
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', gap: '8px' }}>
                      <span className="kv-value">{finding.title}</span>
                      <span className={`status-chip ${chipClass}`}>{finding.severity}</span>
                    </div>
                    <span className="card-subtitle">
                      {finding.relative_path ?? 'Unknown file'}
                      {finding.line_start ? `:${finding.line_start}` : ''}
                      {finding.column_number ? `:${finding.column_number}` : ''} ·{' '}
                      {finding.detection_source}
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
                      {selectedFinding.column_number ? `, Col ${selectedFinding.column_number})` : selectedFinding.line_start ? ')' : ''}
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
                </div>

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

                {selectedFinding.project_id !== null &&
                  selectedFinding.project_file_id !== null &&
                  onRepairGenerated && (
                    <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                      <button
                        type="button"
                        className="btn btn-primary"
                        disabled={generatingFindingId !== null}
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
                            : 'Generate AI Repair'}
                        </span>
                      </button>
                    </div>
                  )}
              </div>
            )}
          </section>
        </div>
      )}
    </>
  );
}
