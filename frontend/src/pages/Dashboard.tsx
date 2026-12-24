import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { formatAssetTypeName, formatDisplayDateTime } from '../format';
import StatusBadge from '../components/StatusBadge';
import { IconAssign, IconAudit, IconInventory, IconLifecycle, IconRepair } from '../components/login/icons';
import { useSilentRefresh } from '../refresh/useSilentRefresh';
import type { DashboardData, DashboardTypeCount, ModuleKey } from '../types';

function IconCheck() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M20 7.5 9.75 17.2 4.5 12.2" />
    </svg>
  );
}

function IconDump() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M4 7h16M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2M7 7l1 13h8l1-13" />
    </svg>
  );
}

function IconLost() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="11" cy="11" r="6.5" />
      <path d="m20 20-4.4-4.4M9.2 9.2a2 2 0 1 1 2.6 2.3c-.5.2-.8.6-.8 1.1v.3M11 15.2h.01" />
    </svg>
  );
}

const TYPE_STATUS_SEGMENTS: {
  key: keyof Pick<DashboardTypeCount, 'available' | 'assigned' | 'under_repair' | 'dumped' | 'lost'>;
  label: string;
  className: string;
}[] = [
  { key: 'available', label: 'Available', className: 'is-available' },
  { key: 'assigned', label: 'Assigned', className: 'is-assigned' },
  { key: 'under_repair', label: 'Under repair', className: 'is-repair' },
  { key: 'dumped', label: 'Dumped', className: 'is-dumped' },
  { key: 'lost', label: 'Lost', className: 'is-lost' },
];

function TypeStatusBar({ type }: { type: DashboardTypeCount }) {
  if (!type.count) {
    return <div className="dash-type-bar" aria-hidden="true" />;
  }
  const segments = TYPE_STATUS_SEGMENTS.map((seg) => ({ ...seg, count: type[seg.key] ?? 0 })).filter(
    (seg) => seg.count > 0,
  );
  return (
    <div
      className="dash-type-bar"
      role="img"
      aria-label={segments.map((seg) => `${seg.label} ${seg.count}`).join(', ')}
    >
      {segments.map((seg) => (
        <span
          key={seg.key}
          className={`dash-type-seg ${seg.className}`}
          style={{ width: `${(seg.count / type.count) * 100}%` }}
          title={`${seg.label}: ${seg.count}`}
        />
      ))}
    </div>
  );
}

const STATS: {
  key: string;
  label: string;
  icon: ReactNode;
  href: string;
}[] = [
  { key: 'TOTAL', label: 'Total assets', icon: <IconInventory />, href: '/assets' },
  { key: 'AVAILABLE', label: 'Available', icon: <IconCheck />, href: '/assets?status=AVAILABLE' },
  { key: 'ASSIGNED', label: 'Assigned', icon: <IconAssign />, href: '/assets?status=ASSIGNED' },
  { key: 'UNDER_REPAIR', label: 'Under repair', icon: <IconRepair />, href: '/assets?status=UNDER_REPAIR' },
  { key: 'DUMPED', label: 'Dumped', icon: <IconDump />, href: '/assets?status=DUMPED' },
  { key: 'LOST', label: 'Lost', icon: <IconLost />, href: '/assets?status=LOST' },
];

const ACTIVITY_LABELS: Record<string, string> = {
  PURCHASED: 'Purchased',
  RECEIVED: 'Received',
  ADDED_TO_INVENTORY: 'Added',
  ASSIGNED: 'Assigned',
  RETURNED: 'Returned',
  REASSIGNED: 'Reassigned',
  SENT_FOR_REPAIR: 'Sent for repair',
  RECEIVED_FROM_REPAIR: 'Back from repair',
  REPAIR_CANCELLED: 'Repair cancelled',
  DUMPED: 'Dumped',
  LOST: 'Lost',
  FOUND: 'Found',
  UPDATED: 'Updated',
  HEALTH_CHANGED: 'Health changed',
  SERVER_ROOM_ASSIGNED: 'Assigned to server room',
  SERVER_ROOM_REMOVED: 'Returned from server room',
};

const HEALTH_LINKS: {
  key: 'critical' | 'attention' | 'healthy' | 'out_of_service';
  label: string;
  status: string;
}[] = [
  { key: 'critical', label: 'Critical', status: 'CRITICAL' },
  { key: 'attention', label: 'Attention', status: 'ATTENTION' },
  { key: 'healthy', label: 'Healthy', status: 'HEALTHY' },
  { key: 'out_of_service', label: 'Out of service', status: 'OUT_OF_SERVICE' },
];

function IconHeart() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 20s-7-4.4-7-9a4 4 0 0 1 7-2 4 4 0 0 1 7 2c0 4.6-7 9-7 9z" />
    </svg>
  );
}

function activityLabel(action: string) {
  return (
    ACTIVITY_LABELS[action] ||
    action
      .toLowerCase()
      .replaceAll('_', ' ')
      .replace(/^\w/, (letter) => letter.toUpperCase())
  );
}

function relativeTime(iso: string) {
  const delta = Date.now() - new Date(iso).getTime();
  const minutes = Math.max(0, Math.floor(delta / 60000));
  if (minutes < 1) return 'Just now';
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 7) return `${days}d ago`;
  return formatDisplayDateTime(iso);
}

export default function Dashboard() {
  const { canRead, canWrite } = useAuth();
  const [data, setData] = useState<DashboardData | null>(null);
  const [error, setError] = useState('');
  const canOpenAssets = canRead('assets');

  useEffect(() => {
    api<DashboardData>('/api/dashboard')
      .then(setData)
      .catch((e) => setError(e.message));
  }, []);

  useSilentRefresh(() =>
    api<DashboardData>('/api/dashboard')
      .then((next) => {
        setData(next);
        setError('');
      })
      .catch(() => undefined),
  );

  const counts = useMemo(() => {
    const map = Object.fromEntries((data?.by_status || []).map((s) => [s.status, s.count]));
    return {
      TOTAL: data?.total_assets ?? 0,
      AVAILABLE: map.AVAILABLE || 0,
      ASSIGNED: map.ASSIGNED || 0,
      UNDER_REPAIR: map.UNDER_REPAIR || 0,
      DUMPED: map.DUMPED || 0,
      LOST: map.LOST || 0,
    };
  }, [data]);

  const typeRows = useMemo(
    () =>
      [...(data?.by_type || [])]
        .filter(
          (t) =>
            t.type_code.toUpperCase() !== 'OTHER' && t.type_name.trim().toLowerCase() !== 'other',
        )
        .sort((a, b) => b.count - a.count || a.type_name.localeCompare(b.type_name)),
    [data],
  );

  const quickLinks: { to: string; label: string; hint: string; icon: ReactNode; module: ModuleKey }[] = [
    {
      to: canWrite('assets') ? '/assets/new' : '/assets',
      label: canWrite('assets') ? 'Add asset' : 'Assets',
      hint: canWrite('assets') ? 'Register a new item' : 'Browse inventory',
      icon: <IconInventory />,
      module: 'assets',
    },
    { to: '/assignments', label: 'Assignments', hint: 'Issue to employees', icon: <IconAssign />, module: 'assignments' },
    { to: '/repairs', label: 'Repairs', hint: 'Track service work', icon: <IconRepair />, module: 'repairs' },
    { to: '/returns', label: 'Returns', hint: 'Take items back', icon: <IconLifecycle />, module: 'returns' },
    { to: '/reports', label: 'Reports', hint: 'Export records', icon: <IconAudit />, module: 'reports' },
  ];
  const visibleQuick = quickLinks.filter((link) => canRead(link.module));

  return (
    <div className="dashboard">
      <header className="dash-intro">
        <h1>Dashboard</h1>
      </header>

      {error ? <div className="alert error">{error}</div> : null}

      <section className="dash-stats" aria-label="Asset status">
        {STATS.map((item) => {
          const className = 'dash-stat';
          const inner = (
            <>
              <span className="dash-stat-top">
                <span className="dash-stat-icon">{item.icon}</span>
                <span className="dash-stat-label">{item.label}</span>
              </span>
              <strong>{data ? counts[item.key as keyof typeof counts] : '—'}</strong>
            </>
          );
          return canOpenAssets ? (
            <Link className={className} to={item.href} key={item.key}>
              {inner}
            </Link>
          ) : (
            <article className={className} key={item.key}>
              {inner}
            </article>
          );
        })}
      </section>

      {visibleQuick.length > 0 ? (
        <section className="dash-quick-block">
          <header className="dash-quick-head">
            <h2>Quick access</h2>
          </header>
          <nav className="dash-quick" aria-label="Quick access">
            {visibleQuick.map((link) => (
              <Link to={link.to} key={link.to}>
                <span className="dash-quick-icon">{link.icon}</span>
                <span>
                  <strong>{link.label}</strong>
                  <small>{link.hint}</small>
                </span>
              </Link>
            ))}
          </nav>
        </section>
      ) : null}

      <section className="dash-health" aria-label="Asset health">
        <header className="dash-card-head">
          <span className="dash-kicker">
            <IconHeart />
            Health
          </span>
          <h2>Needs attention</h2>
        </header>
        <ul className="dash-health-counts" aria-label="Health counts">
          {HEALTH_LINKS.map((item) => {
            const count = data?.health_counts ? data.health_counts[item.key] : null;
            const className = `dash-health-count is-${item.key}`;
            const inner = (
              <>
                <span className="dash-health-count-label">{item.label}</span>
                <strong>{count ?? '—'}</strong>
              </>
            );
            return (
              <li key={item.key}>
                {canOpenAssets ? (
                  <Link className={className} to={`/assets?health=${item.status}`}>
                    {inner}
                  </Link>
                ) : (
                  <span className={className}>{inner}</span>
                )}
              </li>
            );
          })}
        </ul>
        {!data ? (
          <p className="muted">Loading…</p>
        ) : (data.needs_attention ?? []).length === 0 ? (
          <p className="muted">All tracked assets are healthy.</p>
        ) : (
          <ul className="dash-health-list">
            {(data.needs_attention ?? []).map((item) => {
              const className = `dash-health-item is-${item.health_status.toLowerCase()}`;
              const body = (
                <>
                  <span className="dash-health-asset">
                    <strong>
                      {item.brand} {item.model}
                    </strong>
                    <code>{item.asset_code}</code>
                  </span>
                  <span className="dash-health-reason">{item.reason || '—'}</span>
                  <StatusBadge status={item.health_status} />
                </>
              );
              return (
                <li key={item.asset_id}>
                  {canOpenAssets ? (
                    <Link className={className} to={`/assets/${item.asset_id}`}>
                      {body}
                    </Link>
                  ) : (
                    <div className={className}>{body}</div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <section className="dash-panels">
        <article className="dash-card">
          <header className="dash-card-head">
            <span className="dash-kicker">
              <IconInventory />
              Catalogue
            </span>
            <h2>Asset types</h2>
            <ul className="dash-type-legend" aria-label="Status colors">
              {TYPE_STATUS_SEGMENTS.map((seg) => (
                <li key={seg.key}>
                  <span className={`dash-type-dot ${seg.className}`} />
                  {seg.label}
                </li>
              ))}
            </ul>
          </header>
          {!data ? (
            <div className="dash-card-scroll">
              <p className="muted">Loading…</p>
            </div>
          ) : (
            <div className="dash-card-scroll">
              <ul className="dash-types">
                {typeRows.map((t) => (
                  <li key={t.type_code}>
                    <div className="dash-type-row">
                      <span>{formatAssetTypeName(t.type_name)}</span>
                      <em>{t.count}</em>
                    </div>
                    <TypeStatusBar type={t} />
                  </li>
                ))}
              </ul>
            </div>
          )}
        </article>

        <article className="dash-card">
          <header className="dash-card-head">
            <span className="dash-kicker">
              <IconAudit />
              Timeline
            </span>
            <h2>Recent activity</h2>
          </header>
          <div className="dash-card-scroll">
            {!data ? (
              <p className="muted">Loading…</p>
            ) : data.recent_activity.length === 0 ? (
              <p className="muted">No activity yet.</p>
            ) : (
              <ul className="dash-feed">
                {data.recent_activity.map((a) => {
                  const body = (
                    <>
                      <div className="dash-feed-head">
                        <strong>
                          {a.brand} {a.model}
                        </strong>
                        <StatusBadge status={a.action} label={activityLabel(a.action)} />
                      </div>
                      <code>{a.asset_code}</code>
                      <p>{a.description}</p>
                      <time dateTime={a.timestamp}>{relativeTime(a.timestamp)}</time>
                    </>
                  );
                  return (
                    <li key={a.id}>
                      {canOpenAssets ? (
                        <Link className="dash-feed-item" to={`/assets/${a.asset_id}`}>
                          {body}
                        </Link>
                      ) : (
                        <div className="dash-feed-item">{body}</div>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </article>
      </section>
    </div>
  );
}
