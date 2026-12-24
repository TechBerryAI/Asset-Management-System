import type { ReactNode } from 'react';
import StatusBadge from './StatusBadge';
import { friendlyStatus } from '../format';
import { renewalStateLabel } from '../software';
import type { SoftwareProductDetail } from '../types';

function SnapshotFact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

/**
 * The current state of one software product, in the same place and shape as the hardware asset
 * snapshot. Each plan shows the server's effective status with its renewal state as small text.
 */
export default function SoftwareSnapshot({ product }: { product: SoftwareProductDetail }) {
  const allocated = product.subscriptions.reduce((sum, sub) => sum + (sub.open_allocated_quantity || 0), 0);

  return (
    <section className="panel asset-card asset-snapshot" aria-label="Software snapshot">
      <header className="asset-card-head">
        <span className="asset-card-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
            <rect x="3.5" y="4.5" width="17" height="15" rx="2" />
            <path d="m9 10-2 2 2 2M15 10l2 2-2 2M13 9l-2 6" />
          </svg>
        </span>
        <div className="snapshot-identity">
          <p className="asset-card-kicker">Software snapshot</p>
          <h2>{product.name}</h2>
          <p className="snapshot-code">
            {[product.category, product.software_type, product.version].filter(Boolean).join(' · ') || 'Product details'}
          </p>
        </div>
      </header>

      <dl className="snapshot-grid">
        <SnapshotFact label="Product status">
          <StatusBadge status={product.status} label={friendlyStatus(product.status)} />
        </SnapshotFact>
        <SnapshotFact label="Software version">{product.version?.trim() || 'Not specified'}</SnapshotFact>
        <SnapshotFact label="Category">{product.category?.trim() || 'Not specified'}</SnapshotFact>
        <SnapshotFact label="Software type">{product.software_type?.trim() || 'Not specified'}</SnapshotFact>
        {product.owner_name?.trim() ? <SnapshotFact label="Owner">{product.owner_name.trim()}</SnapshotFact> : null}
        <SnapshotFact label="Department">{product.department?.trim() || 'Not specified'}</SnapshotFact>
        <SnapshotFact label="Subscriptions">{product.subscriptions.length}</SnapshotFact>
        <SnapshotFact label="Allocated quantity">{allocated}</SnapshotFact>
        {product.subscriptions.length === 0 ? (
          <SnapshotFact label="Plans">
            <span className="muted">No subscriptions yet</span>
          </SnapshotFact>
        ) : (
          product.subscriptions.map((sub) => (
            <SnapshotFact key={sub.id} label={sub.plan_name}>
              <StatusBadge status={sub.effective_status} />
              {sub.renewal_state ? (
                <span className="snapshot-sub">{renewalStateLabel(sub.renewal_state)}</span>
              ) : null}
            </SnapshotFact>
          ))
        )}
      </dl>
    </section>
  );
}
