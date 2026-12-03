import { useCallback, useEffect, useMemo, useRef, useState, type ChangeEvent, type FormEvent } from 'react';
import {
  AlertCircle,
  ArrowLeft,
  Bug,
  CheckCircle2,
  FileCode2,
  FilePlus2,
  FolderGit2,
  Loader2,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  SearchCode,
  Trash2,
  Upload,
} from 'lucide-react';
import { ApiClientError, apiClient } from '../api/client';
import type {
  FileContentResponse,
  ProjectCreate,
  ProjectFileRead,
  ProjectRead,
  ProjectUpdate,
} from '../types/api';

type SortOption = 'last_modified' | 'name_asc' | 'name_desc' | 'recently_created';

interface ProjectsViewProps {
  projects: ProjectRead[];
  loading: boolean;
  error: string | null;
  onCreateProject: (payload: ProjectCreate) => Promise<void>;
  onUpdateProject: (projectId: number, payload: ProjectUpdate) => Promise<void>;
  onDeleteProject: (projectId: number) => Promise<void>;
  onRetry: () => void;
  onRefreshProjects: () => Promise<void>;
  onOpenCodeAnalysis: (projectId: number) => void;
  onOpenBugDetection: (projectId: number) => void;
}

const LANGUAGE_OPTIONS = ['Python', 'JavaScript', 'TypeScript', 'General'] as const;

const EXTENSION_HINTS: Record<string, string> = {
  python: 'Suggested: main.py, app.py, utils/helper.py, README.md',
  javascript: 'Suggested: index.js, App.jsx, utils/helper.js, README.md',
  typescript: 'Suggested: index.ts, App.tsx, utils/helper.ts, README.md',
  general: 'Suggested: main.py, index.js, index.ts, README.md',
};

function getLanguageBadgeClass(language: string | null): string {
  const normalized = (language ?? 'General').trim().toUpperCase();
  return normalized === 'GENERAL' ? 'lang-badge lang-badge-green' : 'lang-badge lang-badge-blue';
}

function formatDate(isoString: string): string {
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return 'Unknown';
  return date.toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  });
}

export function ProjectsView({
  projects,
  loading,
  error,
  onCreateProject,
  onUpdateProject,
  onDeleteProject,
  onRetry,
  onRefreshProjects,
  onOpenCodeAnalysis,
  onOpenBugDetection,
}: ProjectsViewProps) {
  const [searchInput, setSearchInput] = useState('');
  const [appliedSearch, setAppliedSearch] = useState('');
  const [sortBy, setSortBy] = useState<SortOption>('last_modified');

  // New Project Modal
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [newName, setNewName] = useState('');
  const [newDescription, setNewDescription] = useState('');
  const [newLanguage, setNewLanguage] = useState<string>('Python');
  const [createSubmitting, setCreateSubmitting] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  // Edit Project Modal
  const [editingProject, setEditingProject] = useState<ProjectRead | null>(null);
  const [editName, setEditName] = useState('');
  const [editDescription, setEditDescription] = useState('');
  const [editLanguage, setEditLanguage] = useState<string>('Python');
  const [editSubmitting, setEditSubmitting] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);

  // Opened Project Workspace
  const [openedProjectId, setOpenedProjectId] = useState<number | null>(null);
  const [workspaceFiles, setWorkspaceFiles] = useState<ProjectFileRead[]>([]);
  const [loadingFiles, setLoadingFiles] = useState(false);
  const [filesError, setFilesError] = useState<string | null>(null);
  const [workspaceNotice, setWorkspaceNotice] = useState<string | null>(null);
  const [workspaceActionError, setWorkspaceActionError] = useState<string | null>(null);
  const [selectedFilePreview, setSelectedFilePreview] = useState<FileContentResponse | null>(null);
  const [loadingPreview, setLoadingPreview] = useState(false);

  // Create File Dialog
  const [showNewFileModal, setShowNewFileModal] = useState(false);
  const [newFileName, setNewFileName] = useState('');
  const [newFileContent, setNewFileContent] = useState('');
  const [creatingFile, setCreatingFile] = useState(false);
  const [newFileError, setNewFileError] = useState<string | null>(null);

  // Upload Files
  const [uploadingFiles, setUploadingFiles] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const openedProject = useMemo(
    () => projects.find((p) => p.id === openedProjectId) ?? null,
    [projects, openedProjectId]
  );

  const loadWorkspaceFiles = useCallback(async (projectId: number) => {
    setLoadingFiles(true);
    setFilesError(null);
    try {
      const list = await apiClient.listProjectFiles(projectId);
      setWorkspaceFiles(list.filter((f) => f.status === 'active'));
    } catch (err) {
      setFilesError(err instanceof ApiClientError ? err.message : 'Failed to load project files.');
    } finally {
      setLoadingFiles(false);
    }
  }, []);

  useEffect(() => {
    if (openedProjectId !== null) {
      void loadWorkspaceFiles(openedProjectId);
      setSelectedFilePreview(null);
      setWorkspaceNotice(null);
      setWorkspaceActionError(null);
    }
  }, [openedProjectId, loadWorkspaceFiles]);

  const filteredAndSortedProjects = useMemo(() => {
    const query = appliedSearch.trim().toLowerCase();
    const list = projects.filter((p) => {
      if (!query) return true;
      return (
        p.name.toLowerCase().includes(query) ||
        (p.description ?? '').toLowerCase().includes(query) ||
        (p.language ?? '').toLowerCase().includes(query)
      );
    });

    return [...list].sort((a, b) => {
      if (sortBy === 'name_asc') return a.name.localeCompare(b.name);
      if (sortBy === 'name_desc') return b.name.localeCompare(a.name);
      if (sortBy === 'recently_created') {
        return new Date(b.created_at).getTime() - new Date(a.created_at).getTime();
      }
      return new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime();
    });
  }, [projects, appliedSearch, sortBy]);

  const handleSearchSubmit = (event: FormEvent) => {
    event.preventDefault();
    setAppliedSearch(searchInput);
  };

  const handleCreateSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setCreateError(null);
    if (!newName.trim()) {
      setCreateError('Project name is required.');
      return;
    }

    setCreateSubmitting(true);
    try {
      await onCreateProject({
        name: newName.trim(),
        description: newDescription.trim() || null,
        language: newLanguage,
      });
      setNewName('');
      setNewDescription('');
      setNewLanguage('Python');
      setShowCreateModal(false);
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : 'Failed to create project.');
    } finally {
      setCreateSubmitting(false);
    }
  };

  const openEditModal = (project: ProjectRead) => {
    setEditingProject(project);
    setEditName(project.name);
    setEditDescription(project.description ?? '');
    setEditLanguage(project.language || 'General');
    setEditError(null);
  };

  const handleEditSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!editingProject) return;
    setEditError(null);
    if (!editName.trim()) {
      setEditError('Project name is required.');
      return;
    }

    setEditSubmitting(true);
    try {
      await onUpdateProject(editingProject.id, {
        name: editName.trim(),
        description: editDescription.trim() || null,
        language: editLanguage,
      });
      setEditingProject(null);
    } catch (err) {
      setEditError(err instanceof Error ? err.message : 'Failed to update project.');
    } finally {
      setEditSubmitting(false);
    }
  };

  const handleCreateFileSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!openedProject) return;
    setNewFileError(null);
    if (!newFileName.trim()) {
      setNewFileError('File name is required.');
      return;
    }

    setCreatingFile(true);
    try {
      const created = await apiClient.createManagedFile(openedProject.id, {
        relative_path: newFileName.trim(),
        content: newFileContent,
      });
      setShowNewFileModal(false);
      setNewFileName('');
      setNewFileContent('');
      setWorkspaceNotice(`Created '${created.relative_path}' in managed workspace.`);
      setWorkspaceActionError(null);
      await Promise.all([loadWorkspaceFiles(openedProject.id), onRefreshProjects()]);
    } catch (err) {
      setNewFileError(err instanceof ApiClientError ? err.message : 'Failed to create file.');
    } finally {
      setCreatingFile(false);
    }
  };

  const handleFileUploadChange = async (event: ChangeEvent<HTMLInputElement>) => {
    const fileList = event.target.files;
    if (!fileList || fileList.length === 0 || !openedProject) return;

    setUploadingFiles(true);
    setWorkspaceNotice(null);
    setWorkspaceActionError(null);

    try {
      const readFileAsText = (file: File): Promise<string> => {
        if (typeof file.text === 'function') {
          return file.text();
        }
        return new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(String(reader.result ?? ''));
          reader.onerror = () => reject(reader.error ?? new Error('Failed to read file.'));
          reader.readAsText(file);
        });
      };

      const items = await Promise.all(
        Array.from(fileList).map(async (file) => ({
          relative_path: file.webkitRelativePath || file.name,
          content: await readFileAsText(file),
        }))
      );
      const res = await apiClient.uploadManagedFiles(openedProject.id, { files: items });
      if (res.uploaded_count > 0) {
        setWorkspaceNotice(`Uploaded ${res.uploaded_count} file(s) successfully.`);
      }
      if (res.errors.length > 0) {
        setWorkspaceActionError(res.errors.join(' | '));
      }
      await Promise.all([loadWorkspaceFiles(openedProject.id), onRefreshProjects()]);
    } catch (err) {
      setWorkspaceActionError(
        err instanceof ApiClientError ? err.message : 'Failed to upload selected files.'
      );
    } finally {
      setUploadingFiles(false);
      event.target.value = '';
    }
  };

  const handlePreviewFile = async (file: ProjectFileRead) => {
    if (!openedProject) return;
    setLoadingPreview(true);
    setWorkspaceActionError(null);
    try {
      const data = await apiClient.readProjectFileContent(openedProject.id, file.id);
      setSelectedFilePreview(data);
    } catch (err) {
      setWorkspaceActionError(
        err instanceof ApiClientError ? err.message : 'Failed to load file contents.'
      );
    } finally {
      setLoadingPreview(false);
    }
  };

  const handleDeleteFile = async (file: ProjectFileRead) => {
    if (!openedProject) return;
    setWorkspaceActionError(null);
    try {
      await apiClient.deleteProjectFile(openedProject.id, file.id);
      if (selectedFilePreview?.id === file.id) {
        setSelectedFilePreview(null);
      }
      setWorkspaceNotice(`Deleted '${file.relative_path}'.`);
      await Promise.all([loadWorkspaceFiles(openedProject.id), onRefreshProjects()]);
    } catch (err) {
      setWorkspaceActionError(
        err instanceof ApiClientError ? err.message : 'Failed to delete file.'
      );
    }
  };

  // Opened Project Workspace View
  if (openedProject) {
    const langKey = (openedProject.language ?? 'general').toLowerCase();
    const extHint = EXTENSION_HINTS[langKey] ?? EXTENSION_HINTS.general;

    return (
      <>
        <section className="card">
          <div className="card-header" style={{ flexWrap: 'wrap' }}>
            <div className="card-title-group">
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap' }}>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => setOpenedProjectId(null)}
                >
                  <ArrowLeft size={15} />
                  <span>Back to Projects Directory</span>
                </button>
                <h2 className="card-title">{openedProject.name}</h2>
                <span className={getLanguageBadgeClass(openedProject.language)}>
                  {openedProject.language || 'General'}
                </span>
              </div>
              <p className="card-subtitle">
                {openedProject.description || 'Managed FIXMATE AI project workspace.'}
              </p>
            </div>

            <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => onOpenCodeAnalysis(openedProject.id)}
              >
                <SearchCode size={15} />
                <span>Code Analysis</span>
              </button>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => onOpenBugDetection(openedProject.id)}
              >
                <Bug size={15} />
                <span>Bug Detection</span>
              </button>
            </div>
          </div>

          <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap', alignItems: 'center' }}>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                setNewFileError(null);
                setNewFileName('');
                setNewFileContent('');
                setShowNewFileModal(true);
              }}
            >
              <FilePlus2 size={15} />
              <span>New File</span>
            </button>

            <button
              type="button"
              className="btn btn-secondary"
              disabled={uploadingFiles}
              onClick={() => fileInputRef.current?.click()}
            >
              {uploadingFiles ? <Loader2 size={15} className="spin" /> : <Upload size={15} />}
              <span>{uploadingFiles ? 'Uploading...' : 'Upload Files'}</span>
            </button>

            <input
              ref={fileInputRef}
              type="file"
              multiple
              accept=".py,.js,.jsx,.ts,.tsx,.md,.txt,.json"
              onChange={(e) => void handleFileUploadChange(e)}
              style={{ display: 'none' }}
              data-testid="upload-files-input"
            />
          </div>

          {workspaceNotice && (
            <div className="alert alert-success" role="status">
              <div className="alert-body">
                <CheckCircle2 size={16} />
                <span>{workspaceNotice}</span>
              </div>
            </div>
          )}

          {workspaceActionError && (
            <div className="alert alert-danger" role="alert">
              <div className="alert-body">
                <AlertCircle size={16} />
                <span>{workspaceActionError}</span>
              </div>
            </div>
          )}
        </section>

        <div className="grid-2">
          <section className="card">
            <div className="card-header">
              <div className="card-title-group">
                <h3 className="card-title">
                  <FileCode2 size={17} />
                  <span>Workspace Files ({workspaceFiles.length})</span>
                </h3>
                <p className="card-subtitle">Select a file to inspect its contents</p>
              </div>
            </div>

            {filesError && (
              <div className="alert alert-danger" role="alert">
                <span>{filesError}</span>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => void loadWorkspaceFiles(openedProject.id)}
                >
                  Retry
                </button>
              </div>
            )}

            {loadingFiles ? (
              <div className="empty-state">
                <Loader2 size={20} className="spin" />
                <p className="empty-desc">Loading workspace files...</p>
              </div>
            ) : workspaceFiles.length === 0 ? (
              <div className="empty-state">
                <div className="empty-icon">
                  <FileCode2 size={20} />
                </div>
                <h4 className="empty-title">Workspace is Empty</h4>
                <p className="empty-desc">
                  Create a new file or upload existing Python, JavaScript, or TypeScript source
                  files to begin analysis.
                </p>
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                {workspaceFiles.map((file) => (
                  <div
                    key={file.id}
                    className="kv-item"
                    style={{
                      flexDirection: 'row',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      border:
                        selectedFilePreview?.id === file.id
                          ? '1px solid var(--brand-primary)'
                          : '1px solid var(--border-color)',
                    }}
                  >
                    <button
                      type="button"
                      onClick={() => void handlePreviewFile(file)}
                      style={{
                        background: 'transparent',
                        border: 'none',
                        padding: 0,
                        textAlign: 'left',
                        flex: 1,
                        minWidth: 0,
                      }}
                    >
                      <div className="kv-value">{file.relative_path}</div>
                      <div className="card-subtitle">
                        {file.language || 'File'} · {file.size_bytes} bytes
                      </div>
                    </button>
                    <button
                      type="button"
                      className="icon-btn"
                      aria-label={`Delete file ${file.relative_path}`}
                      onClick={() => void handleDeleteFile(file)}
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="card">
            <div className="card-header">
              <div className="card-title-group">
                <h3 className="card-title">File Preview</h3>
                <p className="card-subtitle">
                  {selectedFilePreview ? selectedFilePreview.relative_path : 'No file selected'}
                </p>
              </div>
            </div>

            {loadingPreview ? (
              <div className="empty-state">
                <Loader2 size={20} className="spin" />
                <p className="empty-desc">Loading file content...</p>
              </div>
            ) : selectedFilePreview ? (
              <pre
                style={{
                  margin: 0,
                  padding: '14px',
                  borderRadius: '8px',
                  background: 'var(--bg-subtle)',
                  border: '1px solid var(--border-color)',
                  fontSize: '12.5px',
                  overflowX: 'auto',
                  maxHeight: '420px',
                }}
              >
                <code>{selectedFilePreview.content || '(Empty file)'}</code>
              </pre>
            ) : (
              <div className="empty-state">
                <p className="empty-desc">
                  Click any file in the Workspace Files list to preview its contents.
                </p>
              </div>
            )}
          </section>
        </div>

        {/* Create File Dialog */}
        {showNewFileModal && (
          <div
            className="modal-backdrop"
            role="dialog"
            aria-modal="true"
            aria-labelledby="create-file-title"
          >
            <div className="modal-card" style={{ maxWidth: '540px' }}>
              <h3 id="create-file-title" className="card-title">
                <FilePlus2 size={17} />
                <span>Create New File</span>
              </h3>
              <p className="card-subtitle">{extHint}</p>

              <form
                onSubmit={(e) => void handleCreateFileSubmit(e)}
                style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}
              >
                {newFileError && (
                  <div className="alert alert-danger" role="alert">
                    <span>{newFileError}</span>
                  </div>
                )}

                <label className="kv-item" style={{ gap: '6px' }}>
                  <span className="kv-label">File Name *</span>
                  <input
                    type="text"
                    value={newFileName}
                    onChange={(e) => setNewFileName(e.target.value)}
                    placeholder="e.g. main.py or utils/helper.py"
                    style={{
                      padding: '8px 10px',
                      borderRadius: '6px',
                      border: '1px solid var(--border-strong)',
                    }}
                  />
                </label>

                <label className="kv-item" style={{ gap: '6px' }}>
                  <span className="kv-label">Initial Content (Optional)</span>
                  <textarea
                    rows={6}
                    value={newFileContent}
                    onChange={(e) => setNewFileContent(e.target.value)}
                    placeholder="Write source code here..."
                    style={{
                      padding: '8px 10px',
                      borderRadius: '6px',
                      border: '1px solid var(--border-strong)',
                      fontFamily: 'monospace',
                      fontSize: '12.5px',
                    }}
                  />
                </label>

                <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px' }}>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => setShowNewFileModal(false)}
                  >
                    Cancel
                  </button>
                  <button type="submit" className="btn btn-primary" disabled={creatingFile}>
                    {creatingFile ? <Loader2 size={15} className="spin" /> : <FilePlus2 size={15} />}
                    <span>{creatingFile ? 'Creating...' : 'Create File'}</span>
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}
      </>
    );
  }

  // Projects Directory View
  return (
    <>
      <section className="card">
        <div className="card-header" style={{ alignItems: 'center', flexWrap: 'wrap' }}>
          <div className="card-title-group">
            <h2 className="card-title" style={{ fontSize: '20px' }}>
              Projects Directory
            </h2>
            <p className="card-subtitle">
              Manage source code repositories, explore project files, and launch code workspace
              sessions.
            </p>
          </div>

          <button
            type="button"
            className="btn btn-primary"
            onClick={() => {
              setCreateError(null);
              setShowCreateModal(true);
            }}
          >
            <Plus size={16} />
            <span>+ New Project</span>
          </button>
        </div>

        <div className="projects-toolbar">
          <form className="projects-search-group" onSubmit={handleSearchSubmit}>
            <div style={{ position: 'relative', flex: 1 }}>
              <Search
                size={15}
                style={{
                  position: 'absolute',
                  left: '11px',
                  top: '50%',
                  transform: 'translateY(-50%)',
                  color: 'var(--text-muted)',
                }}
              />
              <input
                type="text"
                aria-label="Search projects"
                placeholder="Search projects..."
                value={searchInput}
                onChange={(e) => {
                  setSearchInput(e.target.value);
                  setAppliedSearch(e.target.value);
                }}
                style={{
                  width: '100%',
                  padding: '8px 10px 8px 34px',
                  borderRadius: '8px',
                  border: '1px solid var(--border-strong)',
                }}
              />
            </div>
            <button type="submit" className="btn btn-secondary">
              Search
            </button>
          </form>

          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <label htmlFor="projects-sort" className="kv-label">
              Sort
            </label>
            <select
              id="projects-sort"
              aria-label="Sort projects"
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value as SortOption)}
              style={{
                padding: '8px 10px',
                borderRadius: '8px',
                border: '1px solid var(--border-strong)',
                background: 'var(--bg-surface)',
              }}
            >
              <option value="last_modified">Last Modified</option>
              <option value="name_asc">Name (A–Z)</option>
              <option value="name_desc">Name (Z–A)</option>
              <option value="recently_created">Recently Created</option>
            </select>
          </div>
        </div>
      </section>

      {error && (
        <div className="alert alert-danger" role="alert">
          <div className="alert-body">
            <AlertCircle size={16} />
            <span>{error}</span>
          </div>
          <button type="button" className="btn btn-secondary" onClick={onRetry}>
            <RefreshCw size={14} />
            <span>Retry</span>
          </button>
        </div>
      )}

      {loading && projects.length === 0 ? (
        <section className="card">
          <div className="empty-state">
            <Loader2 size={22} className="spin" />
            <h3 className="empty-title">Loading Projects Directory...</h3>
            <p className="empty-desc">Fetching registered projects from SQLite.</p>
          </div>
        </section>
      ) : filteredAndSortedProjects.length === 0 ? (
        <section className="card">
          <div className="empty-state">
            <div className="empty-icon">
              <FolderGit2 size={22} />
            </div>
            <h3 className="empty-title">
              {appliedSearch ? 'No Matching Projects' : 'No Projects Registered'}
            </h3>
            <p className="empty-desc">
              {appliedSearch
                ? 'Try clearing or adjusting your search query.'
                : 'Click "+ New Project" to create a managed workspace for your source code.'}
            </p>
          </div>
        </section>
      ) : (
        <div className="projects-grid">
          {filteredAndSortedProjects.map((project) => (
            <article key={project.id} className="project-card">
              <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: '8px',
                  }}
                >
                  <h3 className="project-card-title" title={project.name}>
                    {project.name}
                  </h3>
                  <span className={getLanguageBadgeClass(project.language)}>
                    {project.language || 'General'}
                  </span>
                </div>

                <p className="project-card-desc">
                  {project.description || 'No description provided.'}
                </p>
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    fontSize: '12px',
                    color: 'var(--text-muted)',
                    borderTop: '1px solid var(--border-color)',
                    paddingTop: '10px',
                  }}
                >
                  <span>{project.file_count} files</span>
                  <span>Updated {formatDate(project.updated_at)}</span>
                </div>

                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px' }}>
                  <button
                    type="button"
                    className="btn btn-primary"
                    style={{ flex: 1 }}
                    onClick={() => setOpenedProjectId(project.id)}
                  >
                    Open
                  </button>
                  <button
                    type="button"
                    className="icon-btn"
                    aria-label={`Edit ${project.name}`}
                    onClick={() => openEditModal(project)}
                  >
                    <Pencil size={15} />
                  </button>
                  <button
                    type="button"
                    className="icon-btn"
                    aria-label={`Delete ${project.name}`}
                    onClick={() => void onDeleteProject(project.id)}
                  >
                    <Trash2 size={15} />
                  </button>
                </div>
              </div>
            </article>
          ))}
        </div>
      )}

      {/* New Project Modal (No Root Path Field) */}
      {showCreateModal && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-labelledby="new-project-title"
        >
          <div className="modal-card">
            <h3 id="new-project-title" className="card-title">
              <Plus size={17} />
              <span>New Project</span>
            </h3>
            <p className="card-subtitle">
              Create a project with an automatically managed secure workspace.
            </p>

            <form
              onSubmit={(e) => void handleCreateSubmit(e)}
              style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}
            >
              {createError && (
                <div className="alert alert-danger" role="alert">
                  <span>{createError}</span>
                </div>
              )}

              <label className="kv-item" style={{ gap: '6px' }}>
                <span className="kv-label">Project Name *</span>
                <input
                  type="text"
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="Enter project name"
                  style={{
                    padding: '8px 10px',
                    borderRadius: '6px',
                    border: '1px solid var(--border-strong)',
                  }}
                />
              </label>

              <label className="kv-item" style={{ gap: '6px' }}>
                <span className="kv-label">Description</span>
                <textarea
                  rows={3}
                  value={newDescription}
                  onChange={(e) => setNewDescription(e.target.value)}
                  placeholder="Optional project description"
                  style={{
                    padding: '8px 10px',
                    borderRadius: '6px',
                    border: '1px solid var(--border-strong)',
                  }}
                />
              </label>

              <label className="kv-item" style={{ gap: '6px' }}>
                <span className="kv-label">Programming Language</span>
                <select
                  value={newLanguage}
                  onChange={(e) => setNewLanguage(e.target.value)}
                  style={{
                    padding: '8px 10px',
                    borderRadius: '6px',
                    border: '1px solid var(--border-strong)',
                    background: 'var(--bg-surface)',
                  }}
                >
                  {LANGUAGE_OPTIONS.map((lang) => (
                    <option key={lang} value={lang}>
                      {lang}
                    </option>
                  ))}
                </select>
              </label>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px' }}>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => setShowCreateModal(false)}
                >
                  Cancel
                </button>
                <button type="submit" className="btn btn-primary" disabled={createSubmitting}>
                  {createSubmitting ? <Loader2 size={15} className="spin" /> : <Plus size={15} />}
                  <span>{createSubmitting ? 'Creating...' : 'Create Project'}</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Edit Project Modal */}
      {editingProject && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-labelledby="edit-project-title"
        >
          <div className="modal-card">
            <h3 id="edit-project-title" className="card-title">
              <Pencil size={17} />
              <span>Edit Project</span>
            </h3>

            <form
              onSubmit={(e) => void handleEditSubmit(e)}
              style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}
            >
              {editError && (
                <div className="alert alert-danger" role="alert">
                  <span>{editError}</span>
                </div>
              )}

              <label className="kv-item" style={{ gap: '6px' }}>
                <span className="kv-label">Project Name *</span>
                <input
                  type="text"
                  value={editName}
                  onChange={(e) => setEditName(e.target.value)}
                  style={{
                    padding: '8px 10px',
                    borderRadius: '6px',
                    border: '1px solid var(--border-strong)',
                  }}
                />
              </label>

              <label className="kv-item" style={{ gap: '6px' }}>
                <span className="kv-label">Description</span>
                <textarea
                  rows={3}
                  value={editDescription}
                  onChange={(e) => setEditDescription(e.target.value)}
                  style={{
                    padding: '8px 10px',
                    borderRadius: '6px',
                    border: '1px solid var(--border-strong)',
                  }}
                />
              </label>

              <label className="kv-item" style={{ gap: '6px' }}>
                <span className="kv-label">Programming Language</span>
                <select
                  value={editLanguage}
                  onChange={(e) => setEditLanguage(e.target.value)}
                  style={{
                    padding: '8px 10px',
                    borderRadius: '6px',
                    border: '1px solid var(--border-strong)',
                    background: 'var(--bg-surface)',
                  }}
                >
                  {LANGUAGE_OPTIONS.map((lang) => (
                    <option key={lang} value={lang}>
                      {lang}
                    </option>
                  ))}
                </select>
              </label>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px' }}>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => setEditingProject(null)}
                >
                  Cancel
                </button>
                <button type="submit" className="btn btn-primary" disabled={editSubmitting}>
                  {editSubmitting ? 'Saving...' : 'Save Changes'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </>
  );
}
