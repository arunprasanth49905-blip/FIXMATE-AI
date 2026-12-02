import {
  Activity,
  AlertCircle,
  CheckCircle2,
  Cpu,
  FolderGit2,
  Loader2,
  Play,
  RefreshCw,
  Server,
  Sparkles,
} from 'lucide-react';
import type {
  AIStatusResponse,
  AITestResponse,
  HealthResponse,
  SystemInfoResponse,
} from '../types/api';

interface DashboardViewProps {
  loading: boolean;
  error: string | null;
  health: HealthResponse | null;
  systemInfo: SystemInfoResponse | null;
  aiStatus: AIStatusResponse | null;
  aiTestResult: AITestResponse | null;
  aiTestError: string | null;
  isTestingAI: boolean;
  onRetry: () => void;
  onTestGemini: () => void;
  onNewAnalysis: () => void;
}

export function DashboardView({
  loading,
  error,
  health,
  systemInfo,
  aiStatus,
  aiTestResult,
  aiTestError,
  isTestingAI,
  onRetry,
  onTestGemini,
  onNewAnalysis,
}: DashboardViewProps) {
  if (loading && !health && !error) {
    return (
      <section className="card" aria-live="polite">
        <div className="empty-state">
          <div className="empty-icon">
            <Loader2 size={22} className="spin" />
          </div>
          <h2 className="empty-title">Connecting to FIXMATE AI Backend...</h2>
          <p className="empty-desc">
            Verifying health, system metadata, and Gemini configuration from the FastAPI server.
          </p>
        </div>
      </section>
    );
  }

  return (
    <>
      {error && (
        <div className="alert alert-danger" role="alert">
          <div className="alert-body">
            <AlertCircle size={18} />
            <div>
              <div className="alert-title">Backend Connection Error</div>
              <div>{error}</div>
            </div>
          </div>
          <button type="button" className="btn btn-secondary" onClick={onRetry}>
            <RefreshCw size={14} />
            <span>Retry</span>
          </button>
        </div>
      )}

      <div className="grid-2">
        {/* Backend & System Health Card */}
        <section className="card">
          <div className="card-header">
            <div className="card-title-group">
              <h2 className="card-title">
                <Server size={17} />
                <span>Backend & System Health</span>
              </h2>
              <p className="card-subtitle">Live status from /api/v1/health and /api/v1/system/info</p>
            </div>
            {health ? (
              <span
                className={`status-chip ${health.status === 'healthy' ? 'success' : 'warning'}`}
              >
                <span className="status-dot" />
                <span>{health.status === 'healthy' ? 'Healthy' : 'Degraded'}</span>
              </span>
            ) : (
              <span className="status-chip danger">
                <span className="status-dot" />
                <span>Disconnected</span>
              </span>
            )}
          </div>

          <div className="kv-list">
            <div className="kv-item">
              <span className="kv-label">Service</span>
              <span className="kv-value">
                {health ? `${health.service} v${health.version}` : 'Unavailable'}
              </span>
            </div>
            <div className="kv-item">
              <span className="kv-label">Phase</span>
              <span className="kv-value">{systemInfo?.phase ?? health?.phase ?? 'Phase 1'}</span>
            </div>
            <div className="kv-item">
              <span className="kv-label">SQLite Database</span>
              <span className="kv-value">
                {health
                  ? `${health.database.status} (v${health.database.sqlite_version})`
                  : 'Unavailable'}
              </span>
            </div>
            <div className="kv-item">
              <span className="kv-label">Uptime / Runtime</span>
              <span className="kv-value">
                {health
                  ? `${health.uptime_seconds}s · Python ${systemInfo?.python_version ?? ''}`
                  : 'Unavailable'}
              </span>
            </div>
          </div>
        </section>

        {/* Gemini AI Integration Card */}
        <section className="card">
          <div className="card-header">
            <div className="card-title-group">
              <h2 className="card-title">
                <Sparkles size={17} />
                <span>Gemini AI Integration</span>
              </h2>
              <p className="card-subtitle">
                Official google-genai SDK diagnostics (on-demand testing only)
              </p>
            </div>
            {aiStatus ? (
              <span
                className={`status-chip ${aiStatus.configured ? 'success' : 'warning'}`}
                data-testid="gemini-config-chip"
              >
                <span className="status-dot" />
                <span>{aiStatus.configured ? 'Configured' : 'Not Configured'}</span>
              </span>
            ) : (
              <span className="status-chip">
                <span className="status-dot" />
                <span>Unknown</span>
              </span>
            )}
          </div>

          <div className="kv-list">
            <div className="kv-item">
              <span className="kv-label">Active Model</span>
              <span className="kv-value">{aiStatus?.model ?? 'Unavailable'}</span>
            </div>
            <div className="kv-item">
              <span className="kv-label">SDK Status</span>
              <span className="kv-value">
                {aiStatus
                  ? `${aiStatus.sdk} (${aiStatus.sdk_available ? 'Ready' : 'Missing'})`
                  : 'Unavailable'}
              </span>
            </div>
          </div>

          {aiStatus && (
            <div className={`alert ${aiStatus.configured ? 'alert-info' : 'alert-warning'}`}>
              <div className="alert-body">
                <Cpu size={16} />
                <span>{aiStatus.message}</span>
              </div>
            </div>
          )}

          {aiTestError && (
            <div className="alert alert-danger" role="alert">
              <div className="alert-body">
                <AlertCircle size={16} />
                <span>{aiTestError}</span>
              </div>
            </div>
          )}

          {aiTestResult && (
            <div
              className={`alert ${aiTestResult.success ? 'alert-success' : 'alert-danger'}`}
              data-testid="gemini-test-result"
            >
              <div className="alert-body">
                {aiTestResult.success ? <CheckCircle2 size={16} /> : <AlertCircle size={16} />}
                <div>
                  <div className="alert-title">
                    {aiTestResult.success
                      ? `Connected (${aiTestResult.latency_ms ?? 0} ms)`
                      : `Test Failed (${aiTestResult.error_code ?? aiTestResult.status})`}
                  </div>
                  <div>{aiTestResult.message}</div>
                </div>
              </div>
            </div>
          )}

          <div>
            <button
              type="button"
              className="btn btn-primary"
              onClick={onTestGemini}
              disabled={isTestingAI || !health}
            >
              {isTestingAI ? <Loader2 size={15} className="spin" /> : <Play size={15} />}
              <span>{isTestingAI ? 'Testing Gemini...' : 'Test Gemini Connection'}</span>
            </button>
          </div>
        </section>
      </div>

      <div className="grid-2">
        {/* Project Overview Empty State */}
        <section className="card">
          <div className="card-header">
            <div className="card-title-group">
              <h2 className="card-title">
                <FolderGit2 size={17} />
                <span>Project Overview</span>
              </h2>
              <p className="card-subtitle">Connected repositories and workspaces</p>
            </div>
            <span className="badge-soon">Phase 2</span>
          </div>

          <div className="empty-state">
            <div className="empty-icon">
              <FolderGit2 size={20} />
            </div>
            <h3 className="empty-title">No Projects Registered</h3>
            <p className="empty-desc">
              Project ingestion and repository indexing will be enabled in Phase 2. Start a new
              analysis preview to view upcoming workflow capabilities.
            </p>
            <button type="button" className="btn btn-secondary" onClick={onNewAnalysis}>
              New Analysis
            </button>
          </div>
        </section>

        {/* Recent Activity Empty State */}
        <section className="card">
          <div className="card-header">
            <div className="card-title-group">
              <h2 className="card-title">
                <Activity size={17} />
                <span>Recent Activity</span>
              </h2>
              <p className="card-subtitle">Bug detection scans and autonomous repair logs</p>
            </div>
            <span className="badge-soon">Phase 2</span>
          </div>

          <div className="empty-state">
            <div className="empty-icon">
              <Activity size={20} />
            </div>
            <h3 className="empty-title">No Analysis Activity Yet</h3>
            <p className="empty-desc">
              Scan history, detected defects, and generated patches will appear here once Phase 2
              analysis pipelines are active.
            </p>
          </div>
        </section>
      </div>
    </>
  );
}
