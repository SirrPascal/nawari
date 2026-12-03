import React from 'react';

interface EmptyStateProps {
  title: string;
  icon?: string;
  description: string;
  prerequisites: string[];
  suggestedAction?: {
    label: string;
    onClick: () => void;
  };
}

export const EmptyState: React.FC<EmptyStateProps> = ({
  title,
  icon = '📡',
  description,
  prerequisites,
  suggestedAction,
}) => {
  return (
    <div className="empty-state-card" role="region" aria-label={title}>
      <div className="empty-state-icon">{icon}</div>
      <h2 className="empty-state-title">{title}</h2>
      <p className="empty-state-desc">{description}</p>

      <div className="empty-state-prereqs">
        <h3>Prerequisites to Activate Telemetry</h3>
        <ul>
          {prerequisites.map((req, idx) => (
            <li key={idx}>
              <span className="req-bullet">▪</span>
              <span>{req}</span>
            </li>
          ))}
        </ul>
      </div>

      <div className="empty-state-authenticity-note">
        <strong>Data Authenticity Guarantee</strong>
        <p>
          Nawari strictly adheres to evidence-grounded observability. We never fabricate synthetic or placeholder
          measurements for unconfigured data sources.
        </p>
      </div>

      {suggestedAction && (
        <button className="btn btn-primary empty-state-action" onClick={suggestedAction.onClick}>
          {suggestedAction.label}
        </button>
      )}
    </div>
  );
};
