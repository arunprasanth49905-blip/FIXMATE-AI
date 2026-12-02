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
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [analysisError, setAnalysisError] = useState<string | null>(null);

  const activeProjectId = selectedProjectId ?? projects[0]?.id ?? null;

  const loadProjectDetails = useCallback(async (projectId: number) => {
    setLoadingDetails(true);
    setDetailsError(null);
    try {
      const [fileList, analysisList] = await Promise.all([
        apiClient.listProjectFiles(projectId),
        apiClient.listAnalyses(projectId),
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
  }, [activeProjectId, loadProjectDetails]);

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
    setIsAnalyzing(true);
    setAnalysisError(null);
    try {
      await apiClient.analyzeProject(activeProjectId, { use_gemini: useGemini });
      await loadProjectDetails(activeProjectId);
      onAnalysisCompleted();
    } catch (err) {
      setAnalysisError(err instanceof ApiClientError ? err.message : 'Code analysis failed.');
    } finally {
      setIsAnalyzing(false);
    }
  };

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
            disabled={isAnalyzing || isScanning || activeFiles.length === 0}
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
            <h2 className="card-title">Analysis History ({analyses.length})</h2>
            <p className="card-subtitle">Persistent CodeAnalysis runs stored in SQLite</p>
          </div>
        </div>

        {loadingDetails ? (
          <div className="empty-state">
            <Loader2 size={20} className="spin" />
            <p className="empty-desc">Loading project analysis history...</p>
          </div>
        ) : analyses.length === 0 ? (
          <div className="empty-state">
            <h3 className="empty-title">No Analyses Run Yet</h3>
            <p className="empty-desc">
              Click &ldquo;Scan Project Files&rdquo; first, then &ldquo;Start Analysis&rdquo; to
              detect bugs.
            </p>
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
            {analyses.map((run) => (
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
                    Analysis #{run.id} · {run.total_files_scanned} file(s) · {run.total_findings}{' '}
                    finding(s)
                  </span>
                  <span className="card-subtitle">
                    Status: {run.status} | Gemini: {run.gemini_status}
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
