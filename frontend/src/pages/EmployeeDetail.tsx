import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api } from '../api/client';
import PageHeader from '../components/PageHeader';
import StatusBadge from '../components/StatusBadge';
import { assignedAssetTypeName, formatBrandModel, formatDisplayDate } from '../format';
import { useSilentRefresh } from '../refresh/useSilentRefresh';
import type { EmployeeDetail as EmployeeDetailType, SoftwareAllocation } from '../types';
import ModuleLink from '../components/ModuleLink';
import { useAuth } from '../auth/AuthContext';
import { ALLOCATION_TARGET_LABELS } from '../software';
import { workDeviceLabel } from '../workDevice';

export default function EmployeeDetail() {
  const { id } = useParams();
  const { canRead } = useAuth();
  const showSoftware = canRead('software');
  const [emp, setEmp] = useState<EmployeeDetailType | null>(null);
  const [error, setError] = useState('');
  const [software, setSoftware] = useState<SoftwareAllocation[] | null>(null);
  const [softwareError, setSoftwareError] = useState('');

  // Software is its own endpoint, so an employee-only reader never receives software data.
  function loadSoftware() {
    if (!id || !showSoftware) return Promise.resolve();
    return api<SoftwareAllocation[]>(`/api/software/allocations?employee_id=${encodeURIComponent(id)}`)
      .then((rows) => {
        setSoftware(rows.filter((row) => row.is_open));
        setSoftwareError('');
      })
      .catch((e) => setSoftwareError(e instanceof Error ? e.message : 'Failed to load software'));
  }

  useEffect(() => {
    api<EmployeeDetailType>(`/api/employees/${id}`)
      .then(setEmp)
      .catch((e) => setError(e.message));
    void loadSoftware();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, showSoftware]);

  useSilentRefresh(() => {
    if (!id) return;
    void loadSoftware();
    return api<EmployeeDetailType>(`/api/employees/${id}`)
      .then((next) => {
        setEmp(next);
        setError('');
      })
      .catch(() => undefined);
  });

  if (error) return <div className="alert error">{error}</div>;
  if (!emp) return <p className="muted">Loading…</p>;

  return (
    <div>
      <PageHeader
        title={emp.name}
        subtitle={`${emp.employee_code} · ${emp.department} · ${emp.designation}`}
        actions={
          <Link className="btn" to="/employees">
            Back
          </Link>
        }
      />
      <div className="employee-detail">
        <section className="panel employee-profile">
          <h2>Profile</h2>
          <dl className="detail-list">
            <div>
              <dt>Email</dt>
              <dd>{emp.email}</dd>
            </div>
            <div>
              <dt>Location</dt>
              <dd>{emp.location}</dd>
            </div>
            <div>
              <dt>Joining date</dt>
              <dd>{formatDisplayDate(emp.joining_date)}</dd>
            </div>
            <div>
              <dt>Status</dt>
              <dd>
                <StatusBadge status={emp.status} />
              </dd>
            </div>
            <div>
              <dt>Work device</dt>
              <dd>
                {emp.work_device ? (
                  <StatusBadge status={emp.work_device} label={workDeviceLabel(emp.work_device)} />
                ) : (
                  '—'
                )}
              </dd>
            </div>
          </dl>
        </section>
        <section className="panel">
          <h2>Assigned assets</h2>
          {emp.work_device === 'PERSONAL' || emp.work_device === 'CLIENT' ? (
            <p className="muted">
              {emp.work_device === 'PERSONAL'
                ? 'This employee uses a personal laptop. It is not company inventory.'
                : 'This employee was given a device by the client company. It is not company inventory.'}
            </p>
          ) : null}
          {emp.assigned_assets.length === 0 ? (
            emp.work_device === 'PERSONAL' || emp.work_device === 'CLIENT' ? null : (
              <p className="muted">No assets currently assigned.</p>
            )
          ) : (
            <table className="employee-assets-table">
              <thead>
                <tr>
                  <th>Asset</th>
                  <th>Assigned as</th>
                  <th>Assigned</th>
                </tr>
              </thead>
              <tbody>
                {emp.assigned_assets.map((a) => (
                  <tr key={a.asset_id}>
                    <td>
                      <ModuleLink module="assets" to={`/assets/${a.asset_id}`}>{a.asset_code}</ModuleLink>
                      <div className="muted">
                        {[assignedAssetTypeName(a), formatBrandModel(a.brand, a.model)]
                          .filter(Boolean)
                          .join(' · ')}
                      </div>
                    </td>
                    <td>
                      <span className={`assignment-kind ${a.team_department ? 'is-team' : 'is-personal'}`}>
                        {a.team_department ? `Team ${a.team_department}` : 'Employee only'}
                      </span>
                    </td>
                    <td>{formatDisplayDate(a.assigned_date)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
        {showSoftware ? (
          <section className="panel" aria-label="Software allocations">
            <h2>Software/Application</h2>
            {softwareError ? (
              <div className="alert error">{softwareError}</div>
            ) : software == null ? (
              <p className="muted">Loading…</p>
            ) : software.length === 0 ? (
              <p className="muted">No software currently allocated.</p>
            ) : (
              <table className="employee-assets-table">
                <thead>
                  <tr>
                    <th>Software/Application</th>
                    <th>Plan</th>
                    <th>Allocated as</th>
                    <th>Allocated</th>
                  </tr>
                </thead>
                <tbody>
                  {software.map((a) => (
                    <tr key={a.id}>
                      <td>
                        {a.product_id ? (
                          <ModuleLink module="software" to={`/software/${a.product_id}`}>
                            {a.product_name || `Product ${a.product_id}`}
                          </ModuleLink>
                        ) : (
                          a.product_name || '—'
                        )}
                      </td>
                      <td>{a.plan_name || '—'}</td>
                      <td>{ALLOCATION_TARGET_LABELS[a.target_type] ?? a.target_type}</td>
                      <td>{formatDisplayDate(a.allocated_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        ) : null}
      </div>
    </div>
  );
}
