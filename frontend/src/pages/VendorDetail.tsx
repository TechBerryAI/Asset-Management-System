import { useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api } from '../api/client';
import PageHeader from '../components/PageHeader';
import StatusBadge from '../components/StatusBadge';
import TableRowLink from '../components/TableRowLink';
import { assignedAssetTypeName, formatBrandModel, formatDisplayDate, formatDisplayDateTime } from '../format';
import { useSilentRefresh } from '../refresh/useSilentRefresh';
import type { OutboxEmail, VendorDetail as VendorDetailType, VendorPurchasedAsset } from '../types';
import { EmailHistory } from '../components/VendorEmail';
import { useAuth } from '../auth/AuthContext';
import ModuleLink from '../components/ModuleLink';

function groupPurchasedAssets(assets: VendorPurchasedAsset[]) {
  const groups = new Map<string, VendorPurchasedAsset[]>();
  for (const asset of assets) {
    const type = assignedAssetTypeName(asset);
    const list = groups.get(type) ?? [];
    list.push(asset);
    groups.set(type, list);
  }
  return [...groups.entries()].sort(([left], [right]) => left.localeCompare(right));
}

export default function VendorDetail() {
  const { id } = useParams();
  const [vendor, setVendor] = useState<VendorDetailType | null>(null);
  const [error, setError] = useState('');
  const [showAllHistory, setShowAllHistory] = useState(false);
  const { canWrite } = useAuth();
  const [emails, setEmails] = useState<OutboxEmail[] | null>(null);

  function loadEmails() {
    api<OutboxEmail[]>(`/api/vendors/${id}/emails`)
      .then(setEmails)
      .catch(() => setEmails([]));
  }

  useEffect(() => {
    api<VendorDetailType>(`/api/vendors/${id}`)
      .then(setVendor)
      .catch((e) => setError(e.message));
    loadEmails();
    // loadEmails reads only the id.
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  useSilentRefresh(() => {
    if (!id) return;
    return api<VendorDetailType>(`/api/vendors/${id}`)
      .then((next) => {
        setVendor(next);
        setError('');
      })
      .catch(() => undefined);
  });

  const groupedAssets = useMemo(
    () => (vendor ? groupPurchasedAssets(vendor.assets) : []),
    [vendor],
  );
  const history = vendor?.history ?? [];
  const visibleHistory = showAllHistory ? history : history.slice(0, 3);
  const extraHistory = Math.max(0, history.length - 3);

  if (error) return <div className="alert error">{error}</div>;
  if (!vendor) return <p className="muted">Loading…</p>;

  return (
    <div>
      <PageHeader
        title={vendor.name}
        subtitle={`${vendor.vendor_code}${vendor.contact_person ? ` · ${vendor.contact_person}` : ''}`}
        actions={
          <Link className="btn" to="/vendors">
            Back
          </Link>
        }
      />
      <div className="vendor-detail">
        <section className="panel vendor-profile">
          <h2>Vendor details</h2>
          <dl className="detail-list">
            <div>
              <dt>Contact person</dt>
              <dd>{vendor.contact_person || '—'}</dd>
            </div>
            <div>
              <dt>Email</dt>
              <dd>{vendor.email || '—'}</dd>
            </div>
            <div>
              <dt>Phone</dt>
              <dd>{vendor.phone || '—'}</dd>
            </div>
            <div>
              <dt>Address</dt>
              <dd>{vendor.address || '—'}</dd>
            </div>
            <div>
              <dt>GST</dt>
              <dd>{vendor.gst_number || '—'}</dd>
            </div>
            <div>
              <dt>Status</dt>
              <dd>
                <StatusBadge status={vendor.status} />
              </dd>
            </div>
          </dl>
        </section>

        <section className="panel">
          <div className="panel-toolbar">
            <h2>Purchased assets</h2>
            {vendor.assets.length > 0 ? (
              <span className="muted">
                {vendor.assets.length} asset{vendor.assets.length === 1 ? '' : 's'} bought from this vendor
              </span>
            ) : null}
          </div>
          {vendor.assets.length === 0 ? (
            <p className="muted">No assets have been bought from this vendor.</p>
          ) : (
            groupedAssets.map(([type, assets]) => (
              <div key={type} className="vendor-asset-group">
                <h3>
                  {type}
                  <span className="muted">
                    {assets.length} {assets.length === 1 ? 'item' : 'items'}
                  </span>
                </h3>
                <div className="table-scroll">
                  <table className="vendor-assets-table">
                    <thead>
                      <tr>
                        <th>Asset</th>
                        <th>Purchase date</th>
                        <th>Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {assets.map((asset) => (
                        <TableRowLink key={asset.asset_id} module="assets" to={`/assets/${asset.asset_id}`}>
                          <td>
                            <ModuleLink module="assets" to={`/assets/${asset.asset_id}`}>{asset.asset_code}</ModuleLink>
                            <div className="muted">{formatBrandModel(asset.brand, asset.model) || '—'}</div>
                          </td>
                          <td>{formatDisplayDate(asset.purchase_date)}</td>
                          <td>
                            <StatusBadge status={asset.status} />
                          </td>
                        </TableRowLink>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            ))
          )}
        </section>

        <section className="panel">
          <div className="panel-toolbar">
            <h2>Purchase history</h2>
            {history.length > 0 ? (
              <span className="muted">
                {history.length} event{history.length === 1 ? '' : 's'}
              </span>
            ) : null}
          </div>
          {history.length === 0 ? (
            <p className="muted">No purchase or receive events recorded for this vendor.</p>
          ) : (
            <>
              <div className={`timeline-scroll${showAllHistory && extraHistory > 0 ? ' is-expanded' : ''}`}>
                <ol className="timeline">
                  {visibleHistory.map((event) => (
                    <li key={event.id}>
                      <div className="timeline-body">
                        <div className="timeline-meta">
                          <strong>{event.action.replaceAll('_', ' ')}</strong>
                          <span className="timeline-date">
                            {event.timestamp ? formatDisplayDateTime(event.timestamp) : '—'}
                          </span>
                        </div>
                        <p>
                          <ModuleLink module="assets" to={`/assets/${event.asset_id}`}>{event.asset_code}</ModuleLink>
                          {` · ${assignedAssetTypeName(event)}`}
                          {formatBrandModel(event.brand, event.model)
                            ? ` · ${formatBrandModel(event.brand, event.model)}`
                            : ''}
                        </p>
                        <p>{event.description}</p>
                        {event.performed_by ? (
                          <small className="muted">by {event.performed_by}</small>
                        ) : null}
                      </div>
                    </li>
                  ))}
                </ol>
              </div>
              {extraHistory > 0 ? (
                <button
                  type="button"
                  className="btn compact timeline-more"
                  onClick={() => setShowAllHistory((open) => !open)}
                >
                  {showAllHistory ? 'Show less' : `Show more (${extraHistory} more)`}
                </button>
              ) : null}
            </>
                    )}
        </section>
      </div>
      <section className="panel">
        <div className="panel-toolbar">
          <h2>Emails</h2>
          <span className="muted">
            Repairs: {vendor.repair_email || vendor.email || 'no address'} · Sales: {vendor.sales_email || vendor.email || 'no address'}
            {vendor.cc_emails ? ` · CC ${vendor.cc_emails}` : ''}
          </span>
        </div>
        {emails === null ? (
          <p className="muted">Loading…</p>
        ) : (
          <EmailHistory emails={emails} canAct={canWrite('vendors') || canWrite('repairs')} onChanged={loadEmails} />
        )}
      </section>
    </div>
  );
}
