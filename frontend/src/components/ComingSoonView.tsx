import { Clock } from 'lucide-react';

interface ComingSoonViewProps {
  moduleName: string;
  description: string;
  onReturnDashboard: () => void;
}

export function ComingSoonView({
  moduleName,
  description,
  onReturnDashboard,
}: ComingSoonViewProps) {
  return (
    <section className="card">
      <div className="empty-state">
        <div className="empty-icon">
          <Clock size={22} />
        </div>
        <span className="phase-pill">Coming Soon — Phase 2</span>
        <h2 className="empty-title">{moduleName}</h2>
        <p className="empty-desc">{description}</p>
        <button type="button" className="btn btn-secondary" onClick={onReturnDashboard}>
          Return to Dashboard
        </button>
      </div>
    </section>
  );
}
