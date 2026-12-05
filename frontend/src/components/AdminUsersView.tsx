import { AlertCircle, Loader2, RefreshCw, Search, Shield, UserCheck, UserX } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { ApiClientError, apiClient } from '../api/client';
import type { AdminUserRead } from '../types/api';

export function AdminUsersView() {
  const [users, setUsers] = useState<AdminUserRead[]>([]);
  const [search, setSearch] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);

  const loadUsers = useCallback(async (query?: string) => {
    setLoading(true);
    setError(null);
    try {
      const list = await apiClient.listAdminUsers(query);
      setUsers(list);
    } catch (err) {
      setError(
        err instanceof ApiClientError ? err.message : 'Failed to load registered users.'
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadUsers(search);
  }, [loadUsers, search]);

  const toggleStatus = async (u: AdminUserRead) => {
    if (u.role === 'admin') return;
    setBusyId(u.id);
    setError(null);
    try {
      const updated = await apiClient.updateAdminUserStatus(u.id, !u.is_active);
      setUsers((prev) => prev.map((row) => (row.id === u.id ? updated : row)));
    } catch (err) {
      setError(
        err instanceof ApiClientError ? err.message : 'Failed to update account status.'
      );
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="dashboard-stack">
      <div className="section-toolbar">
        <div>
          <h2 className="section-heading">User Management</h2>
          <p className="section-sub">
            Manage registered developer accounts. Single administrator account is protected.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => void loadUsers(search)}
          disabled={loading}
        >
          <RefreshCw size={14} className={loading ? 'spin' : ''} />
          <span>Refresh</span>
        </button>
      </div>

      <section className="card">
        <div className="admin-user-search">
          <Search size={15} />
          <input
            type="search"
            aria-label="Search users"
            placeholder="Search by full name or email..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>

        {error && (
          <div className="alert alert-danger" role="alert">
            <div className="alert-body">
              <AlertCircle size={16} />
              <span>{error}</span>
            </div>
          </div>
        )}

        {loading && users.length === 0 ? (
          <div className="empty-state">
            <Loader2 size={20} className="spin" />
            <span>Loading users...</span>
          </div>
        ) : users.length === 0 ? (
          <div className="empty-state">
            <span>No matching user accounts found.</span>
          </div>
        ) : (
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Email</th>
                  <th>Role</th>
                  <th>Status</th>
                  <th>Projects</th>
                  <th>Created</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {users.map((u) => (
                  <tr key={u.id}>
                    <td>{u.full_name}</td>
                    <td>{u.email}</td>
                    <td>
                      <span className={`role-pill role-${u.role}`}>{u.role}</span>
                    </td>
                    <td>{u.is_active ? 'Active' : 'Deactivated'}</td>
                    <td>{u.project_count}</td>
                    <td>{new Date(u.created_at).toLocaleDateString()}</td>
                    <td>
                      {u.role === 'admin' ? (
                        <span className="admin-protected-label">
                          <Shield size={13} />
                          <span>Protected</span>
                        </span>
                      ) : (
                        <button
                          type="button"
                          className="btn btn-secondary"
                          disabled={busyId === u.id}
                          onClick={() => void toggleStatus(u)}
                        >
                          {u.is_active ? (
                            <>
                              <UserX size={14} />
                              <span>Deactivate</span>
                            </>
                          ) : (
                            <>
                              <UserCheck size={14} />
                              <span>Activate</span>
                            </>
                          )}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
