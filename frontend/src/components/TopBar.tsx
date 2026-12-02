import { Menu, Plus, RefreshCw } from 'lucide-react';

interface TopBarProps {
  title: string;
  backendStatus: 'loading' | 'connected' | 'degraded' | 'error';
  onRefresh: () => void;
  onNewAnalysis: () => void;
  onOpenMenu: () => void;
  isRefreshing: boolean;
}

export function TopBar({
  title,
  backendStatus,
  onRefresh,
  onNewAnalysis,
  onOpenMenu,
  isRefreshing,
}: TopBarProps) {
  const statusConfig = {
    loading: { label: 'Checking Backend...', className: '' },
    connected: { label: 'Backend Connected', className: 'success' },
    degraded: { label: 'Backend Degraded', className: 'warning' },
    error: { label: 'Backend Offline', className: 'danger' },
  }[backendStatus];

  return (
    <header className="topbar">
      <div className="topbar-left">
        <button
          type="button"
          className="mobile-menu-btn"
          onClick={onOpenMenu}
          aria-label="Open navigation"
        >
          <Menu size={18} />
        </button>
        <h1 className="page-title">{title}</h1>
      </div>

      <div className="topbar-actions">
        <div className={`status-chip ${statusConfig.className}`} data-testid="topbar-backend-status">
          <span className="status-dot" />
          <span>{statusConfig.label}</span>
        </div>

        <button
          type="button"
          className="btn btn-secondary"
          onClick={onRefresh}
          disabled={isRefreshing}
          aria-label="Refresh system status"
        >
          <RefreshCw size={15} className={isRefreshing ? 'spin' : ''} />
          <span>Refresh</span>
        </button>

        <button type="button" className="btn btn-primary" onClick={onNewAnalysis}>
          <Plus size={15} />
          <span>New Analysis</span>
        </button>
      </div>
    </header>
  );
}
