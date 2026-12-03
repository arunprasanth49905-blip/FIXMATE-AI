import { useEffect, useRef } from 'react';
import Editor, { type OnMount } from '@monaco-editor/react';
import { ensureLocalMonacoConfigured } from './monacoSetup';

ensureLocalMonacoConfigured();
import {
  AlertCircle,
  CheckCircle2,
  FileCode2,
  Loader2,
  RefreshCw,
  Save,
  X,
} from 'lucide-react';

export interface EditorTabState {
  fileId: number;
  relativePath: string;
  language: string | null;
  content: string;
  savedContent: string;
  sha256Hash: string;
}

interface CodeEditorPanelProps {
  tabs: EditorTabState[];
  activeFileId: number | null;
  loadingFile: boolean;
  isSaving: boolean;
  saveError: string | null;
  isStaleConflict: boolean;
  saveNotice: string | null;
  onSelectTab: (fileId: number) => void;
  onCloseTab: (fileId: number) => void;
  onChangeContent: (fileId: number, value: string) => void;
  onSaveActive: () => void;
  onReloadActive: () => void;
}

export function getMonacoLanguage(relativePath: string, backendLanguage: string | null): string {
  const lower = relativePath.toLowerCase();
  if (lower.endsWith('.py')) return 'python';
  if (lower.endsWith('.ts') || lower.endsWith('.tsx')) return 'typescript';
  if (lower.endsWith('.js') || lower.endsWith('.jsx')) return 'javascript';
  if (lower.endsWith('.json')) return 'json';
  if (lower.endsWith('.md')) return 'markdown';
  if (lower.endsWith('.txt')) return 'plaintext';

  const lang = (backendLanguage ?? '').toLowerCase();
  if (lang === 'python') return 'python';
  if (lang === 'typescript') return 'typescript';
  if (lang === 'javascript') return 'javascript';
  if (lang === 'json') return 'json';
  if (lang === 'markdown') return 'markdown';
  return 'plaintext';
}

export function CodeEditorPanel({
  tabs,
  activeFileId,
  loadingFile,
  isSaving,
  saveError,
  isStaleConflict,
  saveNotice,
  onSelectTab,
  onCloseTab,
  onChangeContent,
  onSaveActive,
  onReloadActive,
}: CodeEditorPanelProps) {
  const activeTab = tabs.find((t) => t.fileId === activeFileId) ?? null;
  const isDirty = activeTab !== null && activeTab.content !== activeTab.savedContent;

  const saveRef = useRef(onSaveActive);
  saveRef.current = onSaveActive;

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
        if (activeTab !== null) {
          event.preventDefault();
          saveRef.current();
        }
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [activeTab]);

  const handleEditorMount: OnMount = (editor, monaco) => {
    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => {
      saveRef.current();
    });
  };

  return (
    <section className="card" aria-label="Project Code Editor">
      <div className="card-header" style={{ flexWrap: 'wrap', alignItems: 'center' }}>
        <div className="card-title-group">
          <h3 className="card-title">
            <FileCode2 size={17} />
            <span>{activeTab ? activeTab.relativePath : 'Code Editor'}</span>
            {activeTab && (
              <span className="lang-badge lang-badge-blue">
                {activeTab.language || getMonacoLanguage(activeTab.relativePath, null)}
              </span>
            )}
          </h3>
          <p className="card-subtitle">
            {activeTab
              ? isDirty
                ? 'Unsaved changes · Press Ctrl+S or click Save'
                : 'All changes saved'
              : 'Select a file from the explorer or create a new file to start editing'}
          </p>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
          {activeTab && (
            <span
              className={`status-chip ${isDirty ? 'warning' : 'success'}`}
              data-testid="editor-dirty-indicator"
            >
              <span className="status-dot" />
              <span>{isDirty ? 'Unsaved' : 'Saved'}</span>
            </span>
          )}

          <button
            type="button"
            className="btn btn-primary"
            disabled={!isDirty || isSaving || loadingFile}
            onClick={onSaveActive}
          >
            {isSaving ? <Loader2 size={15} className="spin" /> : <Save size={15} />}
            <span>{isSaving ? 'Saving...' : 'Save'}</span>
          </button>
        </div>
      </div>

      {tabs.length > 0 && (
        <div className="editor-tabs-bar" role="tablist" aria-label="Open files">
          {tabs.map((tab) => {
            const tabDirty = tab.content !== tab.savedContent;
            const isActive = tab.fileId === activeFileId;
            return (
              <div
                key={tab.fileId}
                role="tab"
                aria-selected={isActive}
                className={`editor-tab ${isActive ? 'active' : ''}`}
              >
                <button
                  type="button"
                  onClick={() => onSelectTab(tab.fileId)}
                  style={{
                    background: 'transparent',
                    border: 'none',
                    padding: 0,
                    color: 'inherit',
                    fontWeight: 'inherit',
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: '6px',
                  }}
                >
                  <span>{tab.relativePath}</span>
                  {tabDirty && (
                    <span title="Unsaved changes" aria-label="Unsaved changes">
                      ●
                    </span>
                  )}
                </button>
                <button
                  type="button"
                  aria-label={`Close ${tab.relativePath}`}
                  onClick={() => onCloseTab(tab.fileId)}
                  style={{
                    background: 'transparent',
                    border: 'none',
                    padding: '2px',
                    display: 'inline-flex',
                    color: 'var(--text-muted)',
                  }}
                >
                  <X size={13} />
                </button>
              </div>
            );
          })}
        </div>
      )}

      {saveNotice && (
        <div className="alert alert-success" role="status">
          <div className="alert-body">
            <CheckCircle2 size={16} />
            <span>{saveNotice}</span>
          </div>
        </div>
      )}

      {saveError && (
        <div className="alert alert-danger" role="alert">
          <div className="alert-body">
            <AlertCircle size={16} />
            <span>{saveError}</span>
          </div>
          <div style={{ display: 'flex', gap: '8px' }}>
            {isStaleConflict && (
              <button type="button" className="btn btn-secondary" onClick={onReloadActive}>
                <RefreshCw size={14} />
                <span>Reload Latest</span>
              </button>
            )}
            <button type="button" className="btn btn-secondary" onClick={onSaveActive}>
              <RefreshCw size={14} />
              <span>Retry Save</span>
            </button>
          </div>
        </div>
      )}

      {loadingFile ? (
        <div className="empty-state">
          <Loader2 size={22} className="spin" />
          <p className="empty-desc">Loading file into editor...</p>
        </div>
      ) : activeTab ? (
        <div className="editor-surface">
          <Editor
            height="460px"
            theme="light"
            path={activeTab.relativePath}
            language={getMonacoLanguage(activeTab.relativePath, activeTab.language)}
            value={activeTab.content}
            onChange={(value) => onChangeContent(activeTab.fileId, value ?? '')}
            onMount={handleEditorMount}
            options={{
              minimap: { enabled: false },
              fontSize: 13.5,
              lineNumbers: 'on',
              scrollBeyondLastLine: false,
              automaticLayout: true,
              tabSize: 2,
              wordWrap: 'on',
            }}
          />
        </div>
      ) : (
        <div className="empty-state">
          <div className="empty-icon">
            <FileCode2 size={22} />
          </div>
          <h4 className="empty-title">No File Open</h4>
          <p className="empty-desc">
            Select a file in the explorer on the left or click &ldquo;New File&rdquo; to write a
            new program.
          </p>
        </div>
      )}
    </section>
  );
}
