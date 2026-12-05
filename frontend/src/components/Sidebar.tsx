import {
  Activity,
  BarChart3,
  Bug,
  FolderGit2,
  LayoutDashboard,
  SearchCode,
  Settings,
  ShieldCheck,
  Users,
  Wrench,
  X,
} from 'lucide-react';
import type { ComponentType } from 'react';
import type { NavItem, NavSectionId, UserRole } from '../types/api';

export const NAV_ITEMS: NavItem[] = [
  { id: 'dashboard', label: 'Dashboard', phase: 1 },
  { id: 'projects', label: 'Projects', phase: 1 },
  { id: 'code-analysis', label: 'Code Analysis', phase: 1 },
  { id: 'bug-detection', label: 'Bug Detection', phase: 1 },
  { id: 'code-repairs', label: 'Code Repairs', phase: 1 },
  { id: 'analytics', label: 'Analytics', phase: 1 },
  { id: 'users', label: 'User Management', phase: 1 },
  { id: 'settings', label: 'Settings', phase: 1 },
];

const NAV_ICONS: Record<NavSectionId, ComponentType<{ size?: number }>> = {
  dashboard: LayoutDashboard,
  projects: FolderGit2,
  'code-analysis': SearchCode,
  'bug-detection': Bug,
  'code-repairs': Wrench,
  analytics: BarChart3,
  users: Users,
  settings: Settings,
};

interface SidebarProps {
  activeSection: NavSectionId;
  userRole: UserRole;
  onSelectSection: (section: NavSectionId) => void;
  isOpen: boolean;
  onClose: () => void;
}

export function Sidebar({
  activeSection,
  userRole,
  onSelectSection,
  isOpen,
  onClose,
}: SidebarProps) {
  const visibleItems = NAV_ITEMS.filter((item) =>
    userRole === 'admin' ? true : item.id !== 'users' && item.id !== 'settings'
  );
  return (
    <>
      <div
        className={`sidebar-overlay ${isOpen ? 'open' : ''}`}
        onClick={onClose}
        aria-hidden="true"
      />
      <aside className={`sidebar ${isOpen ? 'open' : ''}`} aria-label="Primary navigation">
        <div className="sidebar-header">
          <div className="brand">
            <div className="brand-icon" aria-hidden="true">
              <ShieldCheck size={18} />
            </div>
            <div className="brand-text">
              <span className="brand-name">FIXMATE AI</span>
              <span className="brand-sub">Developer Console</span>
            </div>
          </div>
          <button
            type="button"
            className="mobile-menu-btn"
            onClick={onClose}
            aria-label="Close navigation"
          >
            <X size={18} />
          </button>
        </div>

        <nav className="sidebar-nav">
          <div className="nav-section-label">Workspace</div>
          {visibleItems.map((item) => {
            const Icon = NAV_ICONS[item.id];
            const isActive = activeSection === item.id;
            return (
              <button
                key={item.id}
                type="button"
                className={`nav-item ${isActive ? 'active' : ''}`}
                onClick={() => {
                  onSelectSection(item.id);
                  onClose();
                }}
              >
                <span className="nav-item-left">
                  <Icon size={17} />
                  <span>{item.label}</span>
                </span>
                {item.phase === 2 && <span className="badge-soon">Soon</span>}
              </button>
            );
          })}
        </nav>

        <div className="sidebar-footer">
          <div className="phase-pill">
            <Activity size={13} />
            <span>Phase 3: Analysis &amp; Detection</span>
          </div>
        </div>
      </aside>
    </>
  );
}
