import { Server, ShieldAlert } from 'lucide-react';
import { getApiBaseUrl } from '../api/client';
import type { AIStatusResponse, SystemInfoResponse } from '../types/api';

interface SettingsViewProps {
  systemInfo: SystemInfoResponse | null;
  aiStatus: AIStatusResponse | null;
}

export function SettingsView({ systemInfo, aiStatus }: SettingsViewProps) {
  return (
    <div className="grid-2">
      <section className="card">
        <div className="card-header">
          <div className="card-title-group">
            <h2 className="card-title">
              <Server size={17} />
              <span>Environment & API Configuration</span>
            </h2>
            <p className="card-subtitle">Active Phase 1 runtime parameters</p>
          </div>
        </div>

        <div className="kv-list">
          <div className="kv-item">
            <span className="kv-label">API Base URL</span>
            <span className="kv-value">{getApiBaseUrl()}</span>
          </div>
          <div className="kv-item">
            <span className="kv-label">Environment</span>
            <span className="kv-value">{systemInfo?.environment ?? 'Unavailable'}</span>
          </div>
          <div className="kv-item">
            <span className="kv-label">Database Engine</span>
            <span className="kv-value">{systemInfo?.database_engine ?? 'sqlite'}</span>
          </div>
          <div className="kv-item">
            <span className="kv-label">Allowed CORS</span>
            <span className="kv-value">
              {systemInfo?.cors_origins?.join(', ') ?? 'http://localhost:5173'}
            </span>
          </div>
        </div>
      </section>

      <section className="card">
        <div className="card-header">
          <div className="card-title-group">
            <h2 className="card-title">
              <ShieldAlert size={17} />
              <span>AI Security Policy</span>
            </h2>
            <p className="card-subtitle">Credential isolation and Gemini configuration</p>
          </div>
        </div>

        <div className="kv-list">
          <div className="kv-item">
            <span className="kv-label">Configured Model</span>
            <span className="kv-value">{aiStatus?.model ?? 'Unknown'}</span>
          </div>
          <div className="kv-item">
            <span className="kv-label">API Key Location</span>
            <span className="kv-value">Backend Environment Only</span>
          </div>
          <div className="kv-item">
            <span className="kv-label">Key Status</span>
            <span className="kv-value">
              {aiStatus ? (aiStatus.configured ? 'Configured' : 'Not Configured') : 'Unknown'}
            </span>
          </div>
          <div className="kv-item">
            <span className="kv-label">SDK</span>
            <span className="kv-value">{aiStatus?.sdk ?? 'google-genai'}</span>
          </div>
        </div>
      </section>
    </div>
  );
}
