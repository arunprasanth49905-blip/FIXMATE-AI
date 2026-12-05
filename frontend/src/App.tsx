import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiClientError, apiClient } from './api/client';
import { AdminUsersView } from './components/AdminUsersView';
import { AnalyticsView } from './components/AnalyticsView';
import { AuthViews } from './components/AuthViews';
import { BugDetectionView } from './components/BugDetectionView';
import { CodeAnalysisView } from './components/CodeAnalysisView';
import { CodeRepairsView } from './components/CodeRepairsView';
import { ComingSoonView } from './components/ComingSoonView';
import { DashboardView } from './components/DashboardView';
import { ProjectsView } from './components/ProjectsView';
import { SettingsView } from './components/SettingsView';
import { NAV_ITEMS, Sidebar } from './components/Sidebar';
import { TopBar } from './components/TopBar';
import { UserDashboardView } from './components/UserDashboardView';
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
  UserRead,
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
};

export function App() {
  const [authChecking, setAuthChecking] = useState(true);
  const [currentUser, setCurrentUser] = useState<UserRead | null>(null);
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
  const [userDashboardRefreshKey, setUserDashboardRefreshKey] = useState(0);
  const [domainRefreshKey, setDomainRefreshKey] = useState(0);

  useEffect(() => {
    let active = true;
    apiClient
      .getMe()
      .then((user) => {
        if (active) setCurrentUser(user);
      })
      .catch(() => {
        if (active) setCurrentUser(null);
      })
      .finally(() => {
        if (active) setAuthChecking(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const loadDashboardData = useCallback(async () => {
    if (!currentUser) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      if (currentUser.role === 'admin') {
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
      } else {
        setUserDashboardRefreshKey((k) => k + 1);
        const [healthRes, projectsRes] = await Promise.all([
          apiClient.getHealth(),
          apiClient.listProjects(),
        ]);
        setHealth(healthRes);
        setSystemInfo(null);
        setAiStatus(null);
        setOverview(null);
        setProjects(projectsRes);
      }
    } catch (err) {
      if (err instanceof ApiClientError && err.status === 401) {
        setCurrentUser(null);
        return;
      }
      const message =
        err instanceof ApiClientError
          ? err.message
          : 'Failed to load workspace data from backend.';
      setError(message);
      setHealth(null);
      setSystemInfo(null);
      setAiStatus(null);
      setOverview(null);
      setProjects([]);
    } finally {
      setLoading(false);
    }
  }, [currentUser]);

  useEffect(() => {
    if (currentUser) {
      void loadDashboardData();
    }
  }, [currentUser, loadDashboardData]);

  const handleLogout = async () => {
    try {
      await apiClient.logout();
    } catch {
      // Ignore network errors during logout cleanup
    }
    setCurrentUser(null);
    setProjects([]);
    setSelectedProjectId(null);
    setSelectedAnalysisId(null);
    setSelectedRepairId(null);
    setOverview(null);
    setSystemInfo(null);
    setAiStatus(null);
    setAiTestResult(null);
    setActiveSection('dashboard');
  };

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

  if (authChecking) {
    return (
      <div className="auth-shell">
        <div className="auth-card">
          <p className="auth-desc">Restoring FIXMATE AI session...</p>
        </div>
      </div>
    );
  }

  if (!currentUser) {
    return (
      <AuthViews
        onAuthenticated={(user) => {
          setCurrentUser(user);
          setActiveSection('dashboard');
        }}
      />
    );
  }

  return (
    <div className="app-shell">
      <Sidebar
        activeSection={activeSection}
        userRole={currentUser.role}
        onSelectSection={handleNavigateSection}
        isOpen={mobileMenuOpen}
        onClose={() => setMobileMenuOpen(false)}
      />

      <div className="main-wrapper">
        <TopBar
          title={activeNav.label}
          backendStatus={backendStatus}
          currentUser={currentUser}
          onRefresh={() => void loadDashboardData()}
          onNewAnalysis={() => handleNavigateSection('code-analysis')}
          onLogout={() => void handleLogout()}
          onOpenMenu={() => setMobileMenuOpen(true)}
          isRefreshing={loading}
        />

        <main className="content-area">
          {activeSection === 'dashboard' && currentUser.role === 'admin' && (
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

          {activeSection === 'dashboard' && currentUser.role === 'user' && (
            <UserDashboardView
              user={currentUser}
              refreshTrigger={userDashboardRefreshKey}
              onNewAnalysis={() => setActiveSection('code-analysis')}
              onManageProjects={() => setActiveSection('projects')}
              onOpenBugDetection={() => setActiveSection('bug-detection')}
              onOpenRepairs={() => setActiveSection('code-repairs')}
              onOpenAnalytics={() => setActiveSection('analytics')}
              onUnauthorized={() => setCurrentUser(null)}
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
              onAnalysisCompleted={() => {
                setDomainRefreshKey((k) => k + 1);
                void loadDashboardData();
              }}
            />
          )}

          {activeSection === 'bug-detection' && (
            <BugDetectionView
              projects={projects}
              selectedProjectId={selectedProjectId}
              selectedAnalysisId={selectedAnalysisId}
              refreshTrigger={domainRefreshKey}
              onSelectProject={setSelectedProjectId}
              onClearAnalysisFilter={() => setSelectedAnalysisId(null)}
              onRepairGenerated={(repair) => {
                setSelectedProjectId(repair.project_id);
                setSelectedRepairId(repair.id);
                setDomainRefreshKey((k) => k + 1);
                setActiveSection('code-repairs');
              }}
              onFindingMutated={() => {
                setDomainRefreshKey((k) => k + 1);
                void loadDashboardData();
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
              onRepairMutated={() => {
                setDomainRefreshKey((k) => k + 1);
                void loadDashboardData();
              }}
            />
          )}

          {activeSection === 'analytics' && (
            <AnalyticsView
              projects={projects}
              selectedProjectId={selectedProjectId}
              overview={overview}
              refreshTrigger={domainRefreshKey}
              onSelectProject={setSelectedProjectId}
            />
          )}

          {activeSection === 'users' && currentUser.role === 'admin' && <AdminUsersView />}

          {activeSection === 'settings' && currentUser.role === 'admin' && (
            <SettingsView systemInfo={systemInfo} aiStatus={aiStatus} />
          )}

          {activeSection !== 'dashboard' &&
            activeSection !== 'projects' &&
            activeSection !== 'code-analysis' &&
            activeSection !== 'bug-detection' &&
            activeSection !== 'code-repairs' &&
            activeSection !== 'analytics' &&
            activeSection !== 'users' &&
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
