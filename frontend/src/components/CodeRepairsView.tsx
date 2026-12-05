import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  Code2,
  FileDiff,
  History,
  Loader2,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Wrench,
  XCircle,
} from 'lucide-react';
import { ApiClientError, apiClient } from '../api/client';
import type {
  ProjectRead,
  RepairHistoryRead,
  RepairPreviewResponse,
  RepairRead,
  RepairVerifyResponse,
} from '../types/api';

interface CodeRepairsViewProps {
  projects: ProjectRead[];
  selectedProjectId: number | null;
  selectedRepairId: number | null;
  hasUnsavedEditorChanges: boolean;
  onSelectProject: (projectId: number | null) => void;
  onSelectRepair: (repairId: number | null) => void;
  onReturnToFindings: () => void;
  onOpenInEditor: (projectId: number, fileId: number) => void;
  onRepairMutated: () => void;
}

function formatDateTime(iso: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  return d.toLocaleString();
}

function badgeClassForApproval(status: string): string {
  if (status === 'approved') return 'success';
  if (status === 'rejected') return 'danger';
  return 'warning';
}

function badgeClassForApplication(status: string): string {
  if (status === 'applied') return 'success';
  if (status === 'apply_failed') return 'danger';
  if (status === 'rolled_back') return 'warning';
  return '';
}

function badgeClassForVerification(status: string): string {
  if (status === 'passed') return 'success';
  if (status === 'failed') return 'danger';
  if (status === 'inconclusive') return 'warning';
  return '';
}

export function CodeRepairsView({
  projects,
  selectedProjectId,
  selectedRepairId,
  hasUnsavedEditorChanges,
  onSelectProject,
  onSelectRepair,
  onReturnToFindings,
  onOpenInEditor,
  onRepairMutated,
}: CodeRepairsViewProps) {
  const [repairs, setRepairs] = useState<RepairRead[]>([]);
  const [loadingList, setLoadingList] = useState(false);
  const [listError, setListError] = useState<string | null>(null);

  const [approvalFilter, setApprovalFilter] = useState<string>('all');
  const [applicationFilter, setApplicationFilter] = useState<string>('all');

  const [preview, setPreview] = useState<RepairPreviewResponse | null>(null);
  const [history, setHistory] = useState<RepairHistoryRead[]>([]);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [previewMode, setPreviewMode] = useState<'diff' | 'side-by-side'>('diff');

  const [actionBusy, setActionBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);
  const [verifyResult, setVerifyResult] = useState<RepairVerifyResponse | null>(null);
  const [pendingConfirm, setPendingConfirm] = useState<'approve' | 'apply' | 'rollback' | null>(null);

  const listReqIdRef = useRef(0);
  const detailReqIdRef = useRef(0);

  const loadRepairs = useCallback(async () => {
    const reqId = ++listReqIdRef.current;
    setLoadingList(true);
    setListError(null);
    try {
      const data = await apiClient.listRepairs({
        projectId: selectedProjectId ?? undefined,
        approvalStatus: approvalFilter !== 'all' ? approvalFilter : undefined,
        applicationStatus: applicationFilter !== 'all' ? applicationFilter : undefined,
      });
      if (reqId !== listReqIdRef.current) return;
      setRepairs(data);
      if (selectedRepairId === null && data.length > 0) {
        onSelectRepair(data[0].id);
      } else if (
        selectedRepairId !== null &&
        data.length > 0 &&
        !data.some((r) => r.id === selectedRepairId)
      ) {
        onSelectRepair(data[0].id);
      } else if (data.length === 0) {
        onSelectRepair(null);
      }
    } catch (err) {
      if (reqId !== listReqIdRef.current) return;
      setListError(err instanceof ApiClientError ? err.message : 'Failed to load repair history.');
      setRepairs([]);
    } finally {
      if (reqId === listReqIdRef.current) {
        setLoadingList(false);
      }
    }
  }, [
    selectedProjectId,
    approvalFilter,
    applicationFilter,
    selectedRepairId,
    onSelectRepair,
  ]);

  const loadRepairDetail = useCallback(async (repairId: number | null) => {
    const reqId = ++detailReqIdRef.current;
    setPendingConfirm(null);
    setActionError(null);
    setVerifyResult(null);
    if (repairId === null) {
      setPreview(null);
      setHistory([]);
      setDetailError(null);
      return;
    }

    setLoadingDetail(true);
    setDetailError(null);
    try {
      const [prevRes, histRes] = await Promise.all([
        apiClient.getRepairPreview(repairId),
        apiClient.listRepairHistory(repairId),
      ]);
      if (reqId !== detailReqIdRef.current) return;
      setPreview(prevRes);
      setHistory(histRes);
    } catch (err) {
      if (reqId !== detailReqIdRef.current) return;
      setDetailError(
        err instanceof ApiClientError ? err.message : 'Failed to load repair preview.'
      );
      setPreview(null);
      setHistory([]);
    } finally {
      if (reqId === detailReqIdRef.current) {
        setLoadingDetail(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadRepairs();
  }, [loadRepairs]);

  useEffect(() => {
    void loadRepairDetail(selectedRepairId);
  }, [selectedRepairId, loadRepairDetail]);

  const activeRepair = preview?.repair ?? repairs.find((r) => r.id === selectedRepairId) ?? null;

  const refreshAfterMutation = async (repairId: number) => {
    await Promise.all([loadRepairs(), loadRepairDetail(repairId)]);
    onRepairMutated();
  };

  const handleApprove = async () => {
    if (!activeRepair) return;
    setActionBusy('approve');
    setActionError(null);
    setActionNotice(null);
    try {
      await apiClient.approveRepair(activeRepair.id);
      setPendingConfirm(null);
      setActionNotice(`Repair #${activeRepair.id} approved. Ready for explicit application.`);
      await refreshAfterMutation(activeRepair.id);
    } catch (err) {
      setActionError(err instanceof ApiClientError ? err.message : 'Failed to approve repair.');
    } finally {
      setActionBusy(null);
    }
  };

  const handleReject = async () => {
    if (!activeRepair) return;
    setActionBusy('reject');
    setActionError(null);
    setActionNotice(null);
    try {
      await apiClient.rejectRepair(activeRepair.id);
      setPendingConfirm(null);
      setActionNotice(`Repair #${activeRepair.id} rejected. Source file was not modified.`);
      await refreshAfterMutation(activeRepair.id);
    } catch (err) {
      setActionError(err instanceof ApiClientError ? err.message : 'Failed to reject repair.');
    } finally {
      setActionBusy(null);
    }
  };

  const handleApply = async () => {
    if (!activeRepair) return;
    if (hasUnsavedEditorChanges) {
      setActionError(
        'You have unsaved changes in the Monaco Code Editor. Save or discard editor changes before applying a repair.'
      );
      setPendingConfirm(null);
      return;
    }
    if (!activeRepair.original_sha256) {
      setActionError('Missing original source SHA-256; cannot apply safely.');
      return;
    }
    setActionBusy('apply');
    setActionError(null);
    setActionNotice(null);
    try {
      await apiClient.applyRepair(activeRepair.id, {
        expected_original_sha256: activeRepair.original_sha256,
      });
      setPendingConfirm(null);
      setActionNotice(
        `Repair #${activeRepair.id} atomically applied to '${activeRepair.relative_path ?? 'file'}'.`
      );
      await refreshAfterMutation(activeRepair.id);
    } catch (err) {
      setActionError(err instanceof ApiClientError ? err.message : 'Failed to apply repair.');
    } finally {
      setActionBusy(null);
    }
  };

  const handleVerify = async () => {
    if (!activeRepair) return;
    setActionBusy('verify');
    setActionError(null);
    setActionNotice(null);
    try {
      const res = await apiClient.verifyRepair(activeRepair.id);
      setVerifyResult(res);
      if (res.verification_status === 'passed') {
        setActionNotice(
          `Repair verified successfully. The bug has been marked as resolved. ${res.summary}`
        );
      } else if (res.verification_status === 'failed') {
        setActionError(
          `Repair verification failed. The finding remains unresolved. ${res.summary}`
        );
      } else {
        setActionNotice(`Verification ${res.verification_status}: ${res.summary}`);
      }
      await Promise.all([loadRepairs(), loadRepairDetail(activeRepair.id)]);
      setVerifyResult(res);
      onRepairMutated();
    } catch (err) {
      setActionError(err instanceof ApiClientError ? err.message : 'Failed to verify repair.');
    } finally {
      setActionBusy(null);
    }
  };

  const handleRollback = async () => {
    if (!activeRepair || !activeRepair.proposed_sha256) return;
    if (hasUnsavedEditorChanges) {
      setActionError(
        'You have unsaved changes in the Monaco Code Editor. Save or discard editor changes before rolling back.'
      );
      setPendingConfirm(null);
      return;
    }
    setActionBusy('rollback');
    setActionError(null);
    setActionNotice(null);
    try {
      await apiClient.rollbackRepair(activeRepair.id, {
        expected_current_sha256: activeRepair.proposed_sha256,
      });
      setPendingConfirm(null);
      setActionNotice(
        `Repair #${activeRepair.id} rolled back. Original source restored for '${activeRepair.relative_path ?? 'file'}'.`
      );
      await refreshAfterMutation(activeRepair.id);
    } catch (err) {
      setActionError(err instanceof ApiClientError ? err.message : 'Failed to roll back repair.');
    } finally {
      setActionBusy(null);
    }
  };

  return (
    <>
      <section className="card">
        <div className="card-header" style={{ flexWrap: 'wrap' }}>
          <div className="card-title-group">
            <h2 className="card-title">
              <Wrench size={17} />
              <span>AI-Assisted Code Repairs &amp; Audit History</span>
            </h2>
            <p className="card-subtitle">
              Inspect diffs, explicitly approve, atomically apply, verify, and roll back AI repairs
            </p>
          </div>

          <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', alignItems: 'center' }}>
            <button type="button" className="btn btn-secondary" onClick={onReturnToFindings}>
              <ArrowLeft size={14} />
              <span>Return to Findings</span>
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => void loadRepairs()}
              disabled={loadingList}
            >
              <RefreshCw size={14} />
              <span>Refresh</span>
            </button>
          </div>
        </div>

        <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap', alignItems: 'center' }}>
          <select
            aria-label="Filter repairs by project"
            value={selectedProjectId ?? 'all'}
            onChange={(e) => {
              const val = e.target.value;
              onSelectRepair(null);
              onSelectProject(val === 'all' ? null : Number(val));
            }}
            style={{
              padding: '7px 10px',
              borderRadius: '8px',
              border: '1px solid var(--border-strong)',
              background: 'var(--bg-surface)',
            }}
          >
            <option value="all">All Projects</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter repairs by approval status"
            value={approvalFilter}
            onChange={(e) => setApprovalFilter(e.target.value)}
            style={{
              padding: '7px 10px',
              borderRadius: '8px',
              border: '1px solid var(--border-strong)',
              background: 'var(--bg-surface)',
            }}
          >
            <option value="all">All Approval States</option>
            <option value="awaiting_approval">Awaiting Approval</option>
            <option value="approved">Approved</option>
            <option value="rejected">Rejected</option>
          </select>

          <select
            aria-label="Filter repairs by application status"
            value={applicationFilter}
            onChange={(e) => setApplicationFilter(e.target.value)}
            style={{
              padding: '7px 10px',
              borderRadius: '8px',
              border: '1px solid var(--border-strong)',
              background: 'var(--bg-surface)',
            }}
          >
            <option value="all">All Application States</option>
            <option value="not_applied">Not Applied</option>
            <option value="applied">Applied</option>
            <option value="rolled_back">Rolled Back</option>
          </select>
        </div>

        {listError && (
          <div className="alert alert-danger" role="alert">
            <div className="alert-body">
              <AlertCircle size={16} />
              <span>{listError}</span>
            </div>
          </div>
        )}
      </section>

      {loadingList ? (
        <section className="card">
          <div className="empty-state">
            <Loader2 size={20} className="spin" />
            <p className="empty-desc">Loading repair history...</p>
          </div>
        </section>
      ) : repairs.length === 0 ? (
        <section className="card">
          <div className="empty-state">
            <div className="empty-icon">
              <Wrench size={22} />
            </div>
            <h3 className="empty-title">No Code Repairs Yet</h3>
            <p className="empty-desc">
              Open Bug Detection, select a finding, and click &ldquo;Generate AI Repair&rdquo; to
              create a reviewable repair proposal.
            </p>
            <button type="button" className="btn btn-primary" onClick={onReturnToFindings}>
              Go to Bug Detection
            </button>
          </div>
        </section>
      ) : (
        <div className="grid-2" style={{ alignItems: 'start' }}>
          {/* Repair History List */}
          <section className="card">
            <h3 className="card-title">Repair History ({repairs.length})</h3>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              {repairs.map((item) => {
                const isSelected = activeRepair?.id === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => onSelectRepair(item.id)}
                    className="kv-item"
                    style={{
                      textAlign: 'left',
                      border: isSelected
                        ? '1px solid var(--brand-primary)'
                        : '1px solid var(--border-color)',
                      background: isSelected ? 'var(--brand-soft)' : 'var(--bg-subtle)',
                    }}
                  >
                    <div
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        gap: '8px',
                        alignItems: 'center',
                        flexWrap: 'wrap',
                      }}
                    >
                      <span className="kv-value">
                        Repair #{item.id} · {item.relative_path ?? `Finding #${item.bug_finding_id}`}
                      </span>
                      <span className={`status-chip ${badgeClassForApproval(item.approval_status)}`}>
                        {item.approval_status}
                      </span>
                    </div>
                    <span className="card-subtitle">{item.summary}</span>
                    <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                      {item.project_name && <span className="lang-badge lang-badge-blue">{item.project_name}</span>}
                      <span className={`status-chip ${badgeClassForApplication(item.application_status)}`}>
                        {item.application_status}
                      </span>
                      <span className={`status-chip ${badgeClassForVerification(item.verification_status)}`}>
                        verify: {item.verification_status}
                      </span>
                    </div>
                    <span className="card-subtitle">
                      Finding: {item.finding_title ?? `#${item.bug_finding_id}`} · Created{' '}
                      {formatDateTime(item.created_at)}
                    </span>
                  </button>
                );
              })}
            </div>
          </section>

          {/* Repair Details & Preview */}
          <section className="card">
            {loadingDetail ? (
              <div className="empty-state">
                <Loader2 size={20} className="spin" />
                <p className="empty-desc">Loading repair preview...</p>
              </div>
            ) : detailError ? (
              <div className="alert alert-danger" role="alert">
                <div className="alert-body">
                  <AlertCircle size={16} />
                  <span>{detailError}</span>
                </div>
              </div>
            ) : !activeRepair || !preview ? (
              <div className="empty-state">
                <p className="empty-desc">Select a repair from Repair History to inspect details.</p>
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
                <div className="card-header" style={{ flexWrap: 'wrap' }}>
                  <div className="card-title-group">
                    <h3 className="card-title">
                      <FileDiff size={17} />
                      <span>
                        Repair #{activeRepair.id} — {activeRepair.relative_path ?? 'Source File'}
                      </span>
                    </h3>
                    <p className="card-subtitle">
                      Target Finding: {activeRepair.finding_title ?? `#${activeRepair.bug_finding_id}`}
                      {activeRepair.finding_rule_id ? ` (${activeRepair.finding_rule_id})` : ''}
                      {activeRepair.finding_line_start ? ` · Line ${activeRepair.finding_line_start}` : ''}
                    </p>
                  </div>

                  {activeRepair.project_id && activeRepair.project_file_id && (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() =>
                        onOpenInEditor(activeRepair.project_id!, activeRepair.project_file_id!)
                      }
                    >
                      <Code2 size={14} />
                      <span>Open in Editor</span>
                    </button>
                  )}
                </div>

                {actionNotice && (
                  <div className="alert alert-success" role="status">
                    <div className="alert-body">
                      <CheckCircle2 size={16} />
                      <span>{actionNotice}</span>
                    </div>
                  </div>
                )}

                {actionError && (
                  <div className="alert alert-danger" role="alert">
                    <div className="alert-body">
                      <AlertCircle size={16} />
                      <span>{actionError}</span>
                    </div>
                  </div>
                )}

                {/* Statuses & Hashes */}
                <div className="kv-list">
                  <div className="kv-item">
                    <span className="kv-label">Approval / Application / Verification</span>
                    <span className="kv-value">
                      {activeRepair.approval_status} · {activeRepair.application_status} ·{' '}
                      {activeRepair.verification_status}
                    </span>
                  </div>
                  <div className="kv-item">
                    <span className="kv-label">Diff Summary</span>
                    <span className="kv-value">
                      +{preview.added_lines} added / -{preview.removed_lines} removed
                    </span>
                  </div>
                  <div className="kv-item">
                    <span className="kv-label">Original SHA-256</span>
                    <span className="kv-value" style={{ fontFamily: 'monospace', fontSize: '12px' }}>
                      {activeRepair.original_sha256 ?? 'N/A'}
                    </span>
                  </div>
                </div>

                {/* Explanation & Risk */}
                {activeRepair.explanation && (
                  <div className="kv-item">
                    <span className="kv-label">AI Repair Explanation</span>
                    <span className="kv-value" style={{ fontWeight: 400 }}>
                      {activeRepair.explanation}
                    </span>
                  </div>
                )}
                {activeRepair.potential_risks && (
                  <div className="kv-item">
                    <span className="kv-label">Potential Risks</span>
                    <span className="kv-value" style={{ fontWeight: 400 }}>
                      {activeRepair.potential_risks}
                    </span>
                  </div>
                )}
                {activeRepair.verification_recommendations && (
                  <div className="kv-item">
                    <span className="kv-label">Verification Recommendations</span>
                    <span className="kv-value" style={{ fontWeight: 400 }}>
                      {activeRepair.verification_recommendations}
                    </span>
                  </div>
                )}

                {/* Explicit Action Controls */}
                <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                  {activeRepair.approval_status === 'awaiting_approval' && (
                    <>
                      <button
                        type="button"
                        className="btn btn-primary"
                        disabled={actionBusy !== null}
                        onClick={() => setPendingConfirm('approve')}
                      >
                        <CheckCircle2 size={14} />
                        <span>Approve Repair</span>
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        disabled={actionBusy !== null}
                        onClick={() => void handleReject()}
                      >
                        <XCircle size={14} />
                        <span>{actionBusy === 'reject' ? 'Rejecting...' : 'Reject Repair'}</span>
                      </button>
                    </>
                  )}

                  {activeRepair.approval_status === 'approved' &&
                    activeRepair.application_status === 'not_applied' && (
                      <button
                        type="button"
                        className="btn btn-primary"
                        disabled={actionBusy !== null}
                        onClick={() => setPendingConfirm('apply')}
                      >
                        <Wrench size={14} />
                        <span>Apply Repair</span>
                      </button>
                    )}

                  {activeRepair.application_status === 'applied' && (
                    <>
                      <button
                        type="button"
                        className="btn btn-primary"
                        disabled={actionBusy !== null}
                        onClick={() => void handleVerify()}
                      >
                        {actionBusy === 'verify' ? (
                          <Loader2 size={14} className="spin" />
                        ) : (
                          <ShieldCheck size={14} />
                        )}
                        <span>{actionBusy === 'verify' ? 'Verifying...' : 'Verify Repair'}</span>
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        disabled={actionBusy !== null}
                        onClick={() => setPendingConfirm('rollback')}
                      >
                        <RotateCcw size={14} />
                        <span>Rollback Repair</span>
                      </button>
                    </>
                  )}
                </div>

                {/* Confirmation Prompt */}
                {pendingConfirm && (
                  <div className="alert alert-warning" role="dialog" aria-label="Confirm repair action">
                    <div className="alert-body" style={{ flexDirection: 'column', alignItems: 'flex-start', gap: '8px' }}>
                      <div className="alert-title">
                        {pendingConfirm === 'approve' && 'Confirm Approval'}
                        {pendingConfirm === 'apply' && 'Confirm Atomic File Application'}
                        {pendingConfirm === 'rollback' && 'Confirm Rollback to Original Source'}
                      </div>
                      <span>
                        {pendingConfirm === 'approve' &&
                          'Approving marks this proposal ready for application. Files will not be modified until you click Apply Repair.'}
                        {pendingConfirm === 'apply' &&
                          `This will atomically write the proposed repair to '${activeRepair.relative_path ?? 'target file'}' after verifying SHA-256.`}
                        {pendingConfirm === 'rollback' &&
                          `This will restore the pre-repair source of '${activeRepair.relative_path ?? 'target file'}' if no manual edits occurred after application.`}
                      </span>
                      <div style={{ display: 'flex', gap: '8px' }}>
                        <button
                          type="button"
                          className="btn btn-primary"
                          disabled={actionBusy !== null}
                          onClick={() => {
                            if (pendingConfirm === 'approve') void handleApprove();
                            else if (pendingConfirm === 'apply') void handleApply();
                            else void handleRollback();
                          }}
                        >
                          {actionBusy ? 'Working...' : 'Confirm'}
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          disabled={actionBusy !== null}
                          onClick={() => setPendingConfirm(null)}
                        >
                          Cancel
                        </button>
                      </div>
                    </div>
                  </div>
                )}

                {/* Verification Outcome Details */}
                {(verifyResult || activeRepair.verification_summary) && (
                  <div className="kv-item" data-testid="repair-verification-result">
                    <span className="kv-label">Verification Result</span>
                    <span className="kv-value">
                      {verifyResult?.summary ?? activeRepair.verification_summary}
                    </span>
                    {verifyResult && verifyResult.findings.length > 0 && (
                      <div style={{ marginTop: '6px', display: 'flex', flexDirection: 'column', gap: '4px' }}>
                        <span className="card-subtitle">
                          Remaining static findings ({verifyResult.remaining_findings_count}):
                        </span>
                        {verifyResult.findings.map((f, idx) => (
                          <span key={`${f.rule_id}-${idx}`} className="card-subtitle">
                            • [{f.severity}] {f.title}
                            {f.line_start ? ` (Line ${f.line_start})` : ''}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {/* Preview Tabs */}
                <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
                  <button
                    type="button"
                    className={`btn ${previewMode === 'diff' ? 'btn-primary' : 'btn-secondary'}`}
                    onClick={() => setPreviewMode('diff')}
                  >
                    Unified Diff
                  </button>
                  <button
                    type="button"
                    className={`btn ${previewMode === 'side-by-side' ? 'btn-primary' : 'btn-secondary'}`}
                    onClick={() => setPreviewMode('side-by-side')}
                  >
                    Original vs Proposed
                  </button>
                </div>

                {previewMode === 'diff' ? (
                  <pre
                    data-testid="repair-unified-diff"
                    style={{
                      maxHeight: '320px',
                      overflow: 'auto',
                      padding: '12px',
                      borderRadius: '8px',
                      border: '1px solid var(--border-color)',
                      background: 'var(--bg-subtle)',
                      fontSize: '12px',
                      lineHeight: 1.5,
                      margin: 0,
                    }}
                  >
                    {preview.unified_diff || 'No diff lines generated.'}
                  </pre>
                ) : (
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
                    <div>
                      <div className="kv-label" style={{ marginBottom: '4px' }}>
                        Original Code
                      </div>
                      <pre
                        data-testid="repair-original-code"
                        style={{
                          maxHeight: '300px',
                          overflow: 'auto',
                          padding: '10px',
                          borderRadius: '8px',
                          border: '1px solid var(--border-color)',
                          background: 'var(--bg-subtle)',
                          fontSize: '12px',
                          margin: 0,
                        }}
                      >
                        {preview.original_content}
                      </pre>
                    </div>
                    <div>
                      <div className="kv-label" style={{ marginBottom: '4px' }}>
                        Proposed Code
                      </div>
                      <pre
                        data-testid="repair-proposed-code"
                        style={{
                          maxHeight: '300px',
                          overflow: 'auto',
                          padding: '10px',
                          borderRadius: '8px',
                          border: '1px solid var(--border-color)',
                          background: 'var(--bg-subtle)',
                          fontSize: '12px',
                          margin: 0,
                        }}
                      >
                        {preview.proposed_content}
                      </pre>
                    </div>
                  </div>
                )}

                {/* Audit History */}
                <div className="kv-item">
                  <span className="kv-label" style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
                    <History size={13} />
                    <span>Repair Audit Trail ({history.length})</span>
                  </span>
                  {history.length === 0 ? (
                    <span className="card-subtitle">No audit events recorded.</span>
                  ) : (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '4px', marginTop: '4px' }}>
                      {history.map((h) => (
                        <span key={h.id} className="card-subtitle">
                          [{formatDateTime(h.created_at)}] <strong>{h.action}</strong> → {h.new_status}
                          {h.notes ? ` — ${h.notes}` : ''}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            )}
          </section>
        </div>
      )}
    </>
  );
}
