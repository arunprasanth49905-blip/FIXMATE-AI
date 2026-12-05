import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiClientError, apiClient } from './api/client';
import { AnalyticsView } from './components/AnalyticsView';
import { BugDetectionView } from './components/BugDetectionView';
import { CodeAnalysisView } from './components/CodeAnalysisView';
import { CodeRepairsView } from './components/CodeRepairsView';
import { ComingSoonView } from './components/ComingSoonView';
import { DashboardView } from './components/DashboardView';
import { ProjectsView } from './components/ProjectsView';
import { SettingsView } from './components/SettingsView';
import { NAV_ITEMS, Sidebar } from './components/Sidebar';
import { TopBar } from './components/TopBar';
import type {
  AIStatusResponse,
  AITestResponse,
  DashboardOverviewResponse,
  HealthResponse,
  NavSectionId,
  ProjectCreate,
  ProjectRead,
  ProjectUpdate,
  SystemInfoResponse,
} from './types/api';

const COMING_SOON_DESCRIPTIONS: Record<string, string> = {
  projects:
    'Repository registration, local path indexing, and GitHub workspace syncing are scheduled for Phase 2.',
  'code-analysis':
    'AST parsing, static code analysis, and Gemini-assisted code understanding are scheduled for Phase 2.',
  'bug-detection':
    'Automated defect localization, severity scoring, and root-cause diagnostics are scheduled for Phase 2.',
  'code-repairs':
    'Autonomous patch generation, diff review, and test-verified code repair are scheduled for Phase 2.',
  history:
    'Audit logs of past scans, applied patches, and rollback checkpoints are scheduled for Phase 2.',
};

export function App() {
  const [activeSection, setActiveSection] = useState<NavSectionId>('dashboard');
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [selectedProjectId, setSelectedProjectId] = useState<number | null>(null);
  const [selectedAnalysisId, setSelectedAnalysisId] = useState<number | null>(null);
  const [selectedRepairId, setSelectedRepairId] = useState<number | null>(null);
  const [externalEditorTarget, setExternalEditorTarget] = useState<{
    projectId: number;
    fileId: number;
  } | null>(null);
  const [hasUnsavedEditorChanges, setHasUnsavedEditorChanges] = useState(false);
  const projectsNavGuardRef = useRef<((label: string, proceed: () => void) => void) | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [systemInfo, setSystemInfo] = useState<SystemInfoResponse | null>(null);
  const [aiStatus, setAiStatus] = useState<AIStatusResponse | null>(null);
  const [overview, setOverview] = useState<DashboardOverviewResponse | null>(null);
  const [projects, setProjects] = useState<ProjectRead[]>([]);

  const [isTestingAI, setIsTestingAI] = useState(false);
  const [aiTestResult, setAiTestResult] = useState<AITestResponse | null>(null);
  const [aiTestError, setAiTestError] = useState<string | null>(null);

  const loadDashboardData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [healthRes, infoRes, aiStatusRes, overviewRes, projectsRes] = await Promise.all([
        apiClient.getHealth(),
        apiClient.getSystemInfo(),
        apiClient.getAIStatus(),
        apiClient.getSystemOverview(),
        apiClient.listProjects(),
      ]);
      setHealth(healthRes);
      setSystemInfo(infoRes);
      setAiStatus(aiStatusRes);
      setOverview(overviewRes);
      setProjects(projectsRes);
    } catch (err) {
      const message =
        err instanceof ApiClientError
          ? err.message
          : 'Failed to load system diagnostics from backend.';
      setError(message);
      setHealth(null);
      setSystemInfo(null);
      setAiStatus(null);
      setOverview(null);
      setProjects([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadDashboardData();
  }, [loadDashboardData]);

  const handleTestGemini = async () => {
    setIsTestingAI(true);
    setAiTestError(null);
    try {
      const result = await apiClient.testAIConnection();
      setAiTestResult(result);
      const refreshedStatus = await apiClient.getAIStatus();
      setAiStatus(refreshedStatus);
    } catch (err) {
      const message =
        err instanceof ApiClientError ? err.message : 'Failed to execute Gemini connectivity test.';
      setAiTestError(message);
    } finally {
      setIsTestingAI(false);
    }
  };

  const handleCreateProject = async (payload: ProjectCreate) => {
    await apiClient.createProject(payload);
    await loadDashboardData();
  };

  const handleUpdateProject = async (projectId: number, payload: ProjectUpdate) => {
    await apiClient.updateProject(projectId, payload);
    await loadDashboardData();
  };

  const handleDeleteProject = async (projectId: number) => {
    await apiClient.deleteProject(projectId);
    await loadDashboardData();
  };

  const backendStatus: 'loading' | 'connected' | 'degraded' | 'error' = loading && !health && !error
    ? 'loading'
    : error || !health
      ? 'error'
      : health.status === 'healthy'
        ? 'connected'
        : 'degraded';

  const activeNav = NAV_ITEMS.find((item) => item.id === activeSection) ?? NAV_ITEMS[0];

  const handleNavigateSection = (nextSection: NavSectionId) => {
    if (
      activeSection === 'projects' &&
      nextSection !== 'projects' &&
      hasUnsavedEditorChanges &&
      projectsNavGuardRef.current
    ) {
      projectsNavGuardRef.current(
        'Save unsaved editor changes before navigating away?',
        () => {
          setHasUnsavedEditorChanges(false);
          setActiveSection(nextSection);
        }
      );
      return;
    }
    setActiveSection(nextSection);
  };

  return (
    <div className="app-shell">
      <Sidebar
        activeSection={activeSection}
        onSelectSection={handleNavigateSection}
        isOpen={mobileMenuOpen}
        onClose={() => setMobileMenuOpen(false)}
      />

      <div className="main-wrapper">
        <TopBar
          title={activeNav.label}
          backendStatus={backendStatus}
          onRefresh={() => void loadDashboardData()}
          onNewAnalysis={() => handleNavigateSection('code-analysis')}
          onOpenMenu={() => setMobileMenuOpen(true)}
          isRefreshing={loading}
        />

        <main className="content-area">
          {activeSection === 'dashboard' && (
            <DashboardView
              loading={loading}
              error={error}
              health={health}
              systemInfo={systemInfo}
              aiStatus={aiStatus}
              overview={overview}
              projects={projects}
              aiTestResult={aiTestResult}
              aiTestError={aiTestError}
              isTestingAI={isTestingAI}
              onRetry={() => void loadDashboardData()}
              onTestGemini={() => void handleTestGemini()}
              onNewAnalysis={() => setActiveSection('code-analysis')}
              onManageProjects={() => setActiveSection('projects')}
            />
          )}

          {activeSection === 'projects' && (
            <ProjectsView
              projects={projects}
              loading={loading}
              error={error}
              onCreateProject={handleCreateProject}
              onUpdateProject={handleUpdateProject}
              onDeleteProject={handleDeleteProject}
              onRetry={() => void loadDashboardData()}
              onRefreshProjects={loadDashboardData}
              onDirtyStateChange={setHasUnsavedEditorChanges}
              navigationGuardRef={projectsNavGuardRef}
              externalOpenTarget={externalEditorTarget}
              onExternalOpenHandled={() => setExternalEditorTarget(null)}
              onOpenCodeAnalysis={(projectId) => {
                setSelectedProjectId(projectId);
                setHasUnsavedEditorChanges(false);
                setActiveSection('code-analysis');
              }}
              onOpenBugDetection={(projectId) => {
                setSelectedProjectId(projectId);
                setSelectedAnalysisId(null);
                setHasUnsavedEditorChanges(false);
                setActiveSection('bug-detection');
              }}
            />
          )}

          {activeSection === 'code-analysis' && (
            <CodeAnalysisView
              projects={projects}
              selectedProjectId={selectedProjectId}
              onSelectProject={setSelectedProjectId}
              onGoToProjects={() => setActiveSection('projects')}
              onViewFindings={(projectId, analysisId) => {
                setSelectedProjectId(projectId);
                setSelectedAnalysisId(analysisId);
                setActiveSection('bug-detection');
              }}
              onAnalysisCompleted={() => void loadDashboardData()}
            />
          )}

          {activeSection === 'bug-detection' && (
            <BugDetectionView
              projects={projects}
              selectedProjectId={selectedProjectId}
              selectedAnalysisId={selectedAnalysisId}
              onSelectProject={setSelectedProjectId}
              onClearAnalysisFilter={() => setSelectedAnalysisId(null)}
              onRepairGenerated={(repair) => {
                setSelectedProjectId(repair.project_id);
                setSelectedRepairId(repair.id);
                setActiveSection('code-repairs');
              }}
            />
          )}

          {activeSection === 'code-repairs' && (
            <CodeRepairsView
              projects={projects}
              selectedProjectId={selectedProjectId}
              selectedRepairId={selectedRepairId}
              hasUnsavedEditorChanges={hasUnsavedEditorChanges}
              onSelectProject={setSelectedProjectId}
              onSelectRepair={setSelectedRepairId}
              onReturnToFindings={() => setActiveSection('bug-detection')}
              onOpenInEditor={(projectId, fileId) => {
                setExternalEditorTarget({ projectId, fileId });
                setActiveSection('projects');
              }}
              onRepairMutated={() => void loadDashboardData()}
            />
          )}

          {activeSection === 'analytics' && (
            <AnalyticsView
              projects={projects}
              selectedProjectId={selectedProjectId}
              overview={overview}
              onSelectProject={setSelectedProjectId}
            />
          )}

          {activeSection === 'settings' && (
            <SettingsView systemInfo={systemInfo} aiStatus={aiStatus} />
          )}

          {activeSection !== 'dashboard' &&
            activeSection !== 'projects' &&
            activeSection !== 'code-analysis' &&
            activeSection !== 'bug-detection' &&
            activeSection !== 'code-repairs' &&
            activeSection !== 'analytics' &&
            activeSection !== 'settings' && (
            <ComingSoonView
              moduleName={activeNav.label}
              description={
                COMING_SOON_DESCRIPTIONS[activeSection] ??
                'This module is planned for a future phase.'
              }
              onReturnDashboard={() => setActiveSection('dashboard')}
            />
          )}
        </main>
      </div>
    </div>
  );
}

export default App;
