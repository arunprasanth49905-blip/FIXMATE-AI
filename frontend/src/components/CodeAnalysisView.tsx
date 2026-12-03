import { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  FolderSearch,
  Loader2,
  Play,
  RefreshCw,
  SearchCode,
} from 'lucide-react';
import { ApiClientError, apiClient } from '../api/client';
import type {
  CodeAnalysisRead,
  FileScanResponse,
  ProjectFileRead,
  ProjectRead,
} from '../types/api';

interface CodeAnalysisViewProps {
  projects: ProjectRead[];
  selectedProjectId: number | null;
  onSelectProject: (projectId: number | null) => void;
  onGoToProjects: () => void;
  onViewFindings: (projectId: number, analysisId: number) => void;
  onAnalysisCompleted: () => void;
}

export function CodeAnalysisView({
  projects,
  selectedProjectId,
  onSelectProject,
  onGoToProjects,
  onViewFindings,
  onAnalysisCompleted,
}: CodeAnalysisViewProps) {
  const [files, setFiles] = useState<ProjectFileRead[]>([]);
  const [analyses, setAnalyses] = useState<CodeAnalysisRead[]>([]);
  const [loadingDetails, setLoadingDetails] = useState(false);
  const [detailsError, setDetailsError] = useState<string | null>(null);

  const [isScanning, setIsScanning] = useState(false);
  const [scanResult, setScanResult] = useState<FileScanResponse | null>(null);
  const [scanError, setScanError] = useState<string | null>(null);

  const [useGemini, setUseGemini] = useState(true);
  const [analysisScope, setAnalysisScope] = useState<'project' | 'selected'>('project');
  const [selectedFileIds, setSelectedFileIds] = useState<number[]>([]);
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  const [lastAnalysisResult, setLastAnalysisResult] = useState<CodeAnalysisRead | null>(null);

  const activeProjectId = selectedProjectId ?? projects[0]?.id ?? null;

  const loadProjectDetails = useCallback(async (projectId: number) => {
    setLoadingDetails(true);
    setDetailsError(null);
    try {
      const [fileList, analysisList] = await Promise.all([
        apiClient.listProjectFiles(projectId),
        apiClient.listAnalyses(projectId, { onlyWithFindings: true }),
      ]);
      setFiles(fileList);
      setAnalyses(analysisList);
    } catch (err) {
      setDetailsError(
        err instanceof ApiClientError ? err.message : 'Failed to load project files and analyses.'
      );
    } finally {
      setLoadingDetails(false);
    }
  }, []);

  useEffect(() => {
    if (activeProjectId !== null) {
      void loadProjectDetails(activeProjectId);
    } else {
      setFiles([]);
      setAnalyses([]);
    }
    setSelectedFileIds([]);
    setLastAnalysisResult(null);
    setAnalysisError(null);
    setScanResult(null);
    setScanError(null);
  }, [activeProjectId, loadProjectDetails]);

  useEffect(() => {
    const activeIdSet = new Set(files.filter((f) => f.status === 'active').map((f) => f.id));
    setSelectedFileIds((prev) => prev.filter((id) => activeIdSet.has(id)));
  }, [files]);

  const handleScanFiles = async () => {
    if (activeProjectId === null) return;
    setIsScanning(true);
    setScanError(null);
    try {
      const res = await apiClient.scanProjectFiles(activeProjectId);
      setScanResult(res);
      await loadProjectDetails(activeProjectId);
    } catch (err) {
      setScanError(err instanceof ApiClientError ? err.message : 'File discovery scan failed.');
    } finally {
      setIsScanning(false);
    }
  };

  const handleStartAnalysis = async () => {
    if (activeProjectId === null) return;
    if (analysisScope === 'selected' && selectedFileIds.length === 0) {
      setAnalysisError('Select at least one file to run selected-file analysis.');
      return;
    }
    setIsAnalyzing(true);
    setAnalysisError(null);
    setLastAnalysisResult(null);
    try {
      const result = await apiClient.analyzeProject(
        activeProjectId,
        analysisScope === 'selected'
          ? { use_gemini: useGemini, file_ids: selectedFileIds }
          : { use_gemini: useGemini }
      );
      setLastAnalysisResult(result);
      await loadProjectDetails(activeProjectId);
      onAnalysisCompleted();
    } catch (err) {
      setAnalysisError(err instanceof ApiClientError ? err.message : 'Code analysis failed.');
    } finally {
      setIsAnalyzing(false);
    }
  };

  const toggleSelectedFile = (fileId: number) => {
    setSelectedFileIds((prev) =>
      prev.includes(fileId) ? prev.filter((id) => id !== fileId) : [...prev, fileId]
    );
  };

  const visibleAnalyses = analyses.filter(
    (run) => run.total_findings > 0 && run.status !== 'failed'
  );

  if (projects.length === 0) {
    return (
      <section className="card">
        <div className="empty-state">
          <div className="empty-icon">
            <SearchCode size={22} />
          </div>
          <h2 className="empty-title">No Projects Available</h2>
          <p className="empty-desc">
            Register a project inside an allowed workspace root before running file discovery and
            code analysis.
          </p>
          <button type="button" className="btn btn-primary" onClick={onGoToProjects}>
            Go to Projects
          </button>
        </div>
      </section>
    );
  }

  const activeFiles = files.filter((f) => f.status === 'active');
  const languages = Array.from(
    new Set(activeFiles.map((f) => f.language).filter((l): l is string => Boolean(l)))
  ).sort();

  return (
    <>
      <section className="card">
        <div className="card-header">
          <div className="card-title-group">
            <h2 className="card-title">
              <SearchCode size={17} />
              <span>Workspace File Discovery &amp; Code Analysis</span>
            </h2>
            <p className="card-subtitle">
              Safely index Python, JavaScript, and TypeScript files and run read-only bug detection
            </p>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap' }}>
            <label htmlFor="analysis-project-select" className="kv-label">
              Project
            </label>
            <select
              id="analysis-project-select"
              value={activeProjectId ?? ''}
              onChange={(e) => {
                setScanResult(null);
                setScanError(null);
                setAnalysisError(null);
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

        <div className="kv-list">
          <div className="kv-item">
            <span className="kv-label">Indexed Active Files</span>
            <span className="kv-value">{activeFiles.length}</span>
          </div>
          <div className="kv-item">
            <span className="kv-label">Detected Languages</span>
            <span className="kv-value">{languages.length > 0 ? languages.join(', ') : 'None yet'}</span>
          </div>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '16px', flexWrap: 'wrap' }}>
            <span className="kv-label">Analysis Scope:</span>
            <label style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', fontSize: '13px' }}>
              <input
                type="radio"
                name="analysis-scope"
                value="project"
                checked={analysisScope === 'project'}
                onChange={() => {
                  setAnalysisScope('project');
                  setAnalysisError(null);
                }}
              />
              <span>Full Project ({activeFiles.length} file(s))</span>
            </label>
            <label style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', fontSize: '13px' }}>
              <input
                type="radio"
                name="analysis-scope"
                value="selected"
                checked={analysisScope === 'selected'}
                onChange={() => {
                  setAnalysisScope('selected');
                  setAnalysisError(null);
                }}
              />
              <span>Selected Files ({selectedFileIds.length} selected)</span>
            </label>
          </div>

          {analysisScope === 'selected' && (
            <div
              className="kv-item"
              data-testid="analysis-file-selector"
              style={{ gap: '8px', padding: '12px' }}
            >
              <div
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  gap: '8px',
                  flexWrap: 'wrap',
                }}
              >
                <span className="kv-label">Choose files to analyze in this run</span>
                <div style={{ display: 'flex', gap: '8px' }}>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => setSelectedFileIds(activeFiles.map((f) => f.id))}
                    disabled={activeFiles.length === 0}
                  >
                    Select All
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => setSelectedFileIds([])}
                    disabled={selectedFileIds.length === 0}
                  >
                    Clear
                  </button>
                </div>
              </div>
              {activeFiles.length === 0 ? (
                <span className="card-subtitle">No active indexed files available.</span>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
                  {activeFiles.map((file) => (
                    <label
                      key={file.id}
                      style={{
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: '8px',
                        fontSize: '13px',
                      }}
                    >
                      <input
                        type="checkbox"
                        checked={selectedFileIds.includes(file.id)}
                        onChange={() => toggleSelectedFile(file.id)}
                      />
                      <span>{file.relative_path}</span>
                      <span className="card-subtitle">({file.language || 'Unknown'})</span>
                    </label>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => void handleScanFiles()}
            disabled={isScanning || isAnalyzing || activeProjectId === null}
          >
            {isScanning ? <Loader2 size={15} className="spin" /> : <FolderSearch size={15} />}
            <span>{isScanning ? 'Scanning Files...' : 'Scan Project Files'}</span>
          </button>

          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void handleStartAnalysis()}
            disabled={
              isAnalyzing ||
              isScanning ||
              activeFiles.length === 0 ||
              (analysisScope === 'selected' && selectedFileIds.length === 0)
            }
          >
            {isAnalyzing ? <Loader2 size={15} className="spin" /> : <Play size={15} />}
            <span>{isAnalyzing ? 'Analyzing Code...' : 'Start Analysis'}</span>
          </button>

          <label style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', fontSize: '13px' }}>
            <input
              type="checkbox"
              checked={useGemini}
              onChange={(e) => setUseGemini(e.target.checked)}
            />
            <span>Include Gemini AI Review</span>
          </label>
        </div>

        {detailsError && (
          <div className="alert alert-danger" role="alert">
            <div className="alert-body">
              <AlertCircle size={16} />
              <span>{detailsError}</span>
            </div>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => activeProjectId !== null && void loadProjectDetails(activeProjectId)}
            >
              <RefreshCw size={14} />
              <span>Retry</span>
            </button>
          </div>
        )}

        {scanError && (
          <div className="alert alert-danger" role="alert">
            <div className="alert-body">
              <AlertCircle size={16} />
              <span>{scanError}</span>
            </div>
          </div>
        )}

        {analysisError && (
          <div className="alert alert-danger" role="alert">
            <div className="alert-body">
              <AlertCircle size={16} />
              <span>{analysisError}</span>
            </div>
          </div>
        )}

        {lastAnalysisResult && (
          <div
            className={`alert ${
              lastAnalysisResult.status === 'failed'
                ? 'alert-danger'
                : lastAnalysisResult.total_findings === 0
                  ? 'alert-success'
                  : 'alert-warning'
            }`}
            role={lastAnalysisResult.status === 'failed' ? 'alert' : 'status'}
            data-testid="analysis-result"
          >
            <div className="alert-body">
              {lastAnalysisResult.status === 'failed' || lastAnalysisResult.total_findings > 0 ? (
                <AlertCircle size={16} />
              ) : (
                <CheckCircle2 size={16} />
              )}
              <div>
                <div className="alert-title">
                  {lastAnalysisResult.status === 'failed'
                    ? 'Analysis failed.'
                    : lastAnalysisResult.total_findings === 0
                      ? 'No bugs detected. Your code looks good.'
                      : `Analysis completed. ${lastAnalysisResult.total_findings} ${
                          lastAnalysisResult.total_findings === 1 ? 'bug' : 'bugs'
                        } detected across ${lastAnalysisResult.total_files_scanned} ${
                          lastAnalysisResult.total_files_scanned === 1 ? 'file' : 'files'
                        }.`}
                </div>
                {lastAnalysisResult.status === 'failed' && lastAnalysisResult.error_message && (
                  <div>{lastAnalysisResult.error_message}</div>
                )}
                {lastAnalysisResult.status !== 'failed' &&
                  (lastAnalysisResult.gemini_status === 'failed' ||
                    lastAnalysisResult.gemini_status === 'unavailable' ||
                    lastAnalysisResult.gemini_status === 'partial') && (
                    <div>
                      Gemini analysis was{' '}
                      {lastAnalysisResult.gemini_status === 'partial'
                        ? 'partially completed'
                        : 'unsuccessful'}{' '}
                      ({lastAnalysisResult.error_message || lastAnalysisResult.gemini_status}).
                      {lastAnalysisResult.total_findings > 0
                        ? ' Static analysis findings are preserved.'
                        : ' Static analysis found no bugs.'}
                    </div>
                  )}
              </div>
            </div>
          </div>
        )}

        {scanResult && (
          <div className="alert alert-success" data-testid="scan-summary">
            <div className="alert-body">
              <CheckCircle2 size={16} />
              <div>
                <div className="alert-title">
                  File Scan {scanResult.status} ({scanResult.scan_duration_ms} ms)
                </div>
                <div>
                  Indexed {scanResult.indexed_files} file(s): {scanResult.newly_added} added,{' '}
                  {scanResult.updated_files} updated, {scanResult.unchanged_files} unchanged,{' '}
                  {scanResult.removed_files} removed, {scanResult.excluded_files} excluded,{' '}
                  {scanResult.failed_files} failed.
                </div>
              </div>
            </div>
          </div>
        )}
      </section>

      <section className="card">
        <div className="card-header">
          <div className="card-title-group">
            <h2 className="card-title">Analysis History ({visibleAnalyses.length})</h2>
            <p className="card-subtitle">
              Displays only analysis runs where bugs or errors were detected
            </p>
          </div>
        </div>

        {loadingDetails ? (
          <div className="empty-state">
            <Loader2 size={20} className="spin" />
            <p className="empty-desc">Loading project analysis history...</p>
          </div>
        ) : visibleAnalyses.length === 0 ? (
          <div className="empty-state">
            <h3 className="empty-title">No Bugs Detected in History</h3>
            <p className="empty-desc">
              Clean analyses with zero findings are omitted from history. Run an analysis after
              scanning files to inspect any detected issues.
            </p>
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
            {visibleAnalyses.map((run) => (
              <div
                key={run.id}
                className="kv-item"
                style={{
                  flexDirection: 'row',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  gap: '12px',
                  flexWrap: 'wrap',
                }}
              >
                <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
                  <span className="kv-value">
                    Analysis #{run.id} · {run.total_files_scanned}{' '}
                    {run.total_files_scanned === 1 ? 'file' : 'files'} analyzed ·{' '}
                    {run.total_findings} {run.total_findings === 1 ? 'finding' : 'findings'}{' '}
                    detected
                  </span>
                  <span className="card-subtitle">
                    Scope: {run.trigger_source === 'selected_file' ? 'Selected Files' : 'Full Project'}{' '}
                    | Status: {run.status} | Gemini: {run.gemini_status}
                    {run.error_message ? ` | Note: ${run.error_message}` : ''}
                  </span>
                </div>

                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => onViewFindings(run.project_id, run.id)}
                >
                  View Findings
                </button>
              </div>
            ))}
          </div>
        )}
      </section>
    </>
  );
}
