import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api/client';
import { SHORT_TYPE, requestProgress } from '../approvalFormat';
import { useAuth } from '../auth/AuthContext';
import { formatDisplayDate } from '../format';
import type { ApprovalRequestRow, AssetTicketRow } from '../types';
import StatusBadge from './StatusBadge';

/**
 * The asset page's view of approval requests and tickets raised for this asset.
 * The full workflow (approve, reject, comment) stays on the request and ticket pages.
 */
export default function AssetRequests({ assetId, refreshKey = 0 }: { assetId: number; refreshKey?: number }) {
  const { canRead } = useAuth();
  const seeAllRequests = canRead('approvals');
  const seeTickets = canRead('tickets');
  const [requests, setRequests] = useState<ApprovalRequestRow[] | null>(null);
  const [tickets, setTickets] = useState<AssetTicketRow[] | null>(null);

  useEffect(() => {
    let alive = true;
    // Without Approvals access a person still sees the requests they raised themselves.
    const requestUrl = seeAllRequests ? `/api/approvals?asset_id=${assetId}` : '/api/approvals/mine';
    api<ApprovalRequestRow[]>(requestUrl)
      .then((rows) => alive && setRequests(rows.filter((r) => r.asset_id === assetId)))
      .catch(() => alive && setRequests([]));
    if (seeTickets) {
      api<AssetTicketRow[]>(`/api/tickets?asset_id=${assetId}`)
        .then((rows) => alive && setTickets(rows))
        .catch(() => alive && setTickets([]));
    }
    return () => {
      alive = false;
    };
  }, [assetId, refreshKey, seeAllRequests, seeTickets]);

  const noRequests = requests !== null && requests.length === 0;
  const noTickets = !seeTickets || (tickets !== null && tickets.length === 0);
  if (noRequests && noTickets) return null;
  if (requests === null) return null;

  return (
    <section className="panel" id="requests">
      <h2>Requests and tickets</h2>
      {requests.length ? (
        <ul className="request-list">
          {requests.map((req) => {
            const progress = requestProgress(req);
            return (
              <li key={req.id}>
                <div className="request-line">
                  <Link to={`/approvals/${req.id}`}>{req.reference_no ?? 'Draft'}</Link>
                  <span>
                    {SHORT_TYPE[req.request_type]} · {req.title}
                  </span>
                  <StatusBadge status={req.status} />
                </div>
                <small className="muted">
                  Raised by {req.requested_by_name} on {formatDisplayDate(req.submitted_at ?? req.created_at)}
                  {progress ? ` · ${progress}` : ''}
                </small>
              </li>
            );
          })}
        </ul>
      ) : null}
      {seeTickets && tickets && tickets.length ? (
        <ul className="request-list">
          {tickets.map((t) => (
            <li key={t.id}>
              <div className="request-line">
                <Link to={`/tickets/${t.id}`}>{t.ticket_no ?? `Ticket ${t.id}`}</Link>
                <span>Ticket · {t.title}</span>
                <StatusBadge status={t.status} />
              </div>
              <small className="muted">
                {t.reporter_name ? `Reported by ${t.reporter_name}` : `Raised by ${t.created_by ?? 'someone'}`} on{' '}
                {formatDisplayDate(t.created_at)}
                {t.resolution ? ` · ${t.resolution}` : ''}
              </small>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}
