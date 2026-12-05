import { LogOut, Menu, Plus, RefreshCw } from 'lucide-react';
import type { UserRead } from '../types/api';

interface TopBarProps {
  title: string;
  backendStatus: 'loading' | 'connected' | 'degraded' | 'error';
  currentUser: UserRead;
  onRefresh: () => void;
  onNewAnalysis: () => void;
  onLogout: () => void;
  onOpenMenu: () => void;
  isRefreshing: boolean;
}

export function TopBar({
  title,
  backendStatus,
  currentUser,
  onRefresh,
  onNewAnalysis,
  onLogout,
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

        <div className="topbar-user-pill" data-testid="topbar-user-info">
          <span className="topbar-user-name">{currentUser.full_name}</span>
          <span className={`role-pill role-${currentUser.role}`}>{currentUser.role}</span>
        </div>

        <button
          type="button"
          className="btn btn-secondary"
          onClick={onLogout}
          aria-label="Logout"
        >
          <LogOut size={15} />
          <span>Logout</span>
        </button>
      </div>
    </header>
  );
}
