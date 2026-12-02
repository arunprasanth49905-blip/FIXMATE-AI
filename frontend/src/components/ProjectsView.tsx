import { useState, type FormEvent } from 'react';
import { FolderGit2, Loader2, Plus, Trash2 } from 'lucide-react';
import type { ProjectCreate, ProjectRead } from '../types/api';

interface ProjectsViewProps {
  projects: ProjectRead[];
  loading: boolean;
  error: string | null;
  onCreateProject: (payload: ProjectCreate) => Promise<void>;
  onDeleteProject: (projectId: number) => Promise<void>;
  onRetry: () => void;
}

export function ProjectsView({
  projects,
  loading,
  error,
  onCreateProject,
  onDeleteProject,
  onRetry,
}: ProjectsViewProps) {
  const [name, setName] = useState('');
  const [rootPath, setRootPath] = useState('');
  const [language, setLanguage] = useState('');
  const [repositoryUrl, setRepositoryUrl] = useState('');
  const [description, setDescription] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setFormError(null);
    if (!name.trim() || !rootPath.trim()) {
      setFormError('Project name and root path are required.');
      return;
    }

    setSubmitting(true);
    try {
      await onCreateProject({
        name: name.trim(),
        root_path: rootPath.trim(),
        language: language.trim() || null,
        repository_url: repositoryUrl.trim() || null,
        description: description.trim() || null,
      });
      setName('');
      setRootPath('');
      setLanguage('');
      setRepositoryUrl('');
      setDescription('');
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Failed to register project.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="grid-2">
      <section className="card">
        <div className="card-header">
          <div className="card-title-group">
            <h2 className="card-title">
              <Plus size={17} />
              <span>Register Project</span>
            </h2>
            <p className="card-subtitle">Persist project metadata in SQLite via /api/v1/projects</p>
          </div>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
          {formError && (
            <div className="alert alert-danger" role="alert">
              <span>{formError}</span>
            </div>
          )}

          <label className="kv-item" style={{ gap: '6px' }}>
            <span className="kv-label">Project Name *</span>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. payment-service"
              style={{ padding: '8px 10px', borderRadius: '6px', border: '1px solid var(--border-strong)' }}
            />
          </label>

          <label className="kv-item" style={{ gap: '6px' }}>
            <span className="kv-label">Root Path *</span>
            <input
              type="text"
              value={rootPath}
              onChange={(e) => setRootPath(e.target.value)}
              placeholder="e.g. D:\repos\payment-service"
              style={{ padding: '8px 10px', borderRadius: '6px', border: '1px solid var(--border-strong)' }}
            />
          </label>

          <label className="kv-item" style={{ gap: '6px' }}>
            <span className="kv-label">Primary Language</span>
            <input
              type="text"
              value={language}
              onChange={(e) => setLanguage(e.target.value)}
              placeholder="e.g. Python, TypeScript"
              style={{ padding: '8px 10px', borderRadius: '6px', border: '1px solid var(--border-strong)' }}
            />
          </label>

          <label className="kv-item" style={{ gap: '6px' }}>
            <span className="kv-label">Repository URL</span>
            <input
              type="text"
              value={repositoryUrl}
              onChange={(e) => setRepositoryUrl(e.target.value)}
              placeholder="https://github.com/org/repo"
              style={{ padding: '8px 10px', borderRadius: '6px', border: '1px solid var(--border-strong)' }}
            />
          </label>

          <label className="kv-item" style={{ gap: '6px' }}>
            <span className="kv-label">Description</span>
            <input
              type="text"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Optional summary"
              style={{ padding: '8px 10px', borderRadius: '6px', border: '1px solid var(--border-strong)' }}
            />
          </label>

          <div>
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              {submitting ? <Loader2 size={15} className="spin" /> : <Plus size={15} />}
              <span>{submitting ? 'Saving...' : 'Register Project'}</span>
            </button>
          </div>
        </form>
      </section>

      <section className="card">
        <div className="card-header">
          <div className="card-title-group">
            <h2 className="card-title">
              <FolderGit2 size={17} />
              <span>Registered Projects ({projects.length})</span>
            </h2>
            <p className="card-subtitle">Live records from SQLite</p>
          </div>
        </div>

        {error && (
          <div className="alert alert-danger" role="alert">
            <span>{error}</span>
            <button type="button" className="btn btn-secondary" onClick={onRetry}>
              Retry
            </button>
          </div>
        )}

        {loading ? (
          <div className="empty-state">
            <Loader2 size={20} className="spin" />
            <p className="empty-desc">Loading projects...</p>
          </div>
        ) : projects.length === 0 ? (
          <div className="empty-state">
            <div className="empty-icon">
              <FolderGit2 size={20} />
            </div>
            <h3 className="empty-title">No Projects Registered</h3>
            <p className="empty-desc">
              Register a project using the form to persist it in the SQLite database.
            </p>
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
            {projects.map((project) => (
              <div
                key={project.id}
                className="kv-item"
                style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}
              >
                <div style={{ display: 'flex', flexDirection: 'column', gap: '2px' }}>
                  <span className="kv-value">{project.name}</span>
                  <span className="card-subtitle">{project.root_path}</span>
                  {project.language && <span className="kv-label">{project.language}</span>}
                </div>
                <button
                  type="button"
                  className="btn btn-secondary"
                  aria-label={`Delete ${project.name}`}
                  onClick={() => void onDeleteProject(project.id)}
                >
                  <Trash2 size={14} />
                </button>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
