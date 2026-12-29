import {
  IconAssign,
  IconDispose,
  IconFound,
  IconLost,
  IconReassign,
  IconRepair,
  IconReturnArrow,
} from '../components/icons';
import { useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api, downloadFile, fetchAuthorizedBlob, triggerBlobDownload } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { ASSET_CONDITIONS, formatAssetTypeName, formatBrandModel, formatDisplayDate, isLaptopOrDesktopType, todayIsoDate, warrantyPeriodLabel } from '../format';
import DateField from '../components/DateField';
import AssetHealth from '../components/AssetHealth';
import AssetSnapshot from '../components/AssetSnapshot';
import AssignmentTarget, { sameDepartment, type AssignmentKind } from '../components/AssignmentTarget';
import AttachmentDropzone, {
  AttachmentPreview,
  type PreviewState,
} from '../components/AttachmentDropzone';
import PageHeader from '../components/PageHeader';
import StatusBadge from '../components/StatusBadge';
import { useSilentRefresh } from '../refresh/useSilentRefresh';
import type { AssetAttachment, AssetAuditHistory, AssetDetail as AssetDetailType, AssetHealth as AssetHealthType, AssetSpec, AuditRecord, Employee, Inspection } from '../types';
import AuditTimeline from '../components/AuditTimeline';
import {
  ConditionCheckField,
  InspectionCompareView,
  InspectionSummary,
  conditionPayload,
  type ConditionDraft,
} from '../components/ConditionCheck';
import ModuleLink from '../components/ModuleLink';
import AssetRequests from '../components/AssetRequests';
import SourceInvoice from '../components/SourceInvoice';
import { useNotice } from '../notice/NoticeContext';
import AccessoryFields from '../components/AccessoryFields';
import { accessoriesFromForm, accessoryResult, formatAccessories } from '../accessories';

type Modal = 'return' | 'reassign' | 'repair' | 'dump' | 'lost' | 'found' | null;

function Fact({ label, children, className }: { label: string; children: ReactNode; className?: string }) {
  return (
    <div className={className}>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function IconInfoCard() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="5" y="3.5" width="14" height="17" rx="2" />
      <path d="M8.5 8.5h7M8.5 12h7M8.5 15.5h4.5" />
    </svg>
  );
}

function IconSpecCard() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="4" y="4" width="16" height="16" rx="2.5" />
      <path d="M9 4v3.5M15 4v3.5M9 16.5V20M15 16.5V20M4 9h3.5M16.5 9H20M4 15h3.5M16.5 15H20" />
      <rect x="9" y="9" width="6" height="6" rx="1" />
    </svg>
  );
}

const SPEC_SKIP = new Set(['id', 'asset_id', 'other_details']);

const SPEC_GROUPS: { heading: string; keys: string[] }[] = [
  {
    heading: 'CPU',
    keys: [
      'processor',
      'generation',
      'ram',
      'ram_type',
      'storage',
      'storage_type',
      'gpu',
      'gpu_memory',
      'operating_system',
    ],
  },
  {
    heading: 'Screen',
    keys: ['screen_brand', 'screen_model', 'screen_size', 'resolution', 'panel_type'],
  },
  {
    heading: 'Keyboard',
    keys: ['keyboard_brand', 'keyboard_model', 'keyboard_connection'],
  },
  {
    heading: 'Mouse',
    keys: ['mouse_brand', 'mouse_model', 'mouse_connection'],
  },
  {
    heading: 'Adapter',
    keys: ['adapter_brand', 'adapter_model', 'adapter_wattage', 'adapter_connector'],
  },
];

function specValueMap(spec: AssetSpec) {
  const values: Record<string, string> = {};
  for (const [key, value] of Object.entries(spec)) {
    if (SPEC_SKIP.has(key) || value == null || value === '') continue;
    if (typeof value === 'object') continue;
    values[key] = String(value);
  }
  for (const [key, value] of Object.entries(spec.other_details || {})) {
    if (value == null || String(value).trim() === '') continue;
    values[key] = String(value);
  }
  return values;
}

function specFieldLabel(key: string, heading: string) {
  const prefix = `${heading.toLowerCase()}_`;
  const raw = key.startsWith(prefix) ? key.slice(prefix.length) : key;
  return formatAssetTypeName(raw.replaceAll('_', ' '));
}

function groupedSpecifications(spec: AssetSpec | null) {
  if (!spec) return [];
  const values = specValueMap(spec);
  const used = new Set<string>();
  const groups: { heading: string; items: { key: string; label: string; value: string }[] }[] = [];

  for (const group of SPEC_GROUPS) {
    const items = group.keys
      .filter((key) => values[key])
      .map((key) => ({
        key,
        label: specFieldLabel(key, group.heading),
        value: values[key],
      }));
    if (!items.length) continue;
    const isComputer = Boolean(values.processor || values.generation || values.gpu);
    if (group.heading === 'CPU' && !isComputer) continue;
    groups.push({ heading: group.heading, items });
    items.forEach((item) => used.add(item.key));
  }

  const leftover = Object.keys(values)
    .filter((key) => !used.has(key))
    .map((key) => ({
      key,
      label: formatAssetTypeName(key.replaceAll('_', ' ')),
      value: values[key],
    }));
  if (leftover.length) {
    groups.push({ heading: groups.length ? 'Other' : '', items: leftover });
  }
  return groups;
}

export default function AssetDetail() {
  const { id } = useParams();
  const { canRead, canWrite, canHandlePhotoEvidence } = useAuth();
  const { notify } = useNotice();
  const [asset, setAsset] = useState<AssetDetailType | null>(null);
  const [health, setHealth] = useState<AssetHealthType | null>(null);
  const [healthLoading, setHealthLoading] = useState(true);
  const [healthError, setHealthError] = useState(false);
  const healthRef = useRef<AssetHealthType | null>(null);
  const healthRequest = useRef(0);
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [error, setError] = useState('');
  const [preview, setPreview] = useState<PreviewState | null>(null);
  const [modal, setModal] = useState<Modal>(null);
  const [busy, setBusy] = useState(false);
  const [newEmployeeId, setNewEmployeeId] = useState('');
  const [kind, setKind] = useState<AssignmentKind>('employee');
  const [teamDepartment, setTeamDepartment] = useState('');
  const [memberIds, setMemberIds] = useState<string[]>([]);
  const [editMembers, setEditMembers] = useState(false);
  const [savingMembers, setSavingMembers] = useState(false);
  const [showAllHistory, setShowAllHistory] = useState(false);
  const [audit, setAudit] = useState<AuditRecord[] | null>(null);
  const [auditNote, setAuditNote] = useState('');
  const [auditError, setAuditError] = useState('');
  // Condition check taken inside the open action window (return, repair, dump).
  const [check, setCheck] = useState<ConditionDraft | null>(null);
  const [inspections, setInspections] = useState<Inspection[] | null>(null);
  const [compareId, setCompareId] = useState<number | null>(null);

  async function loadInspections() {
    if (!id) return;
    // Condition photos are Admin / IT Admin evidence; nobody else asks for them.
    if (!canHandlePhotoEvidence) {
      setInspections([]);
      return;
    }
    try {
      setInspections(await api<Inspection[]>(`/api/assets/${id}/inspections`));
    } catch {
      setInspections([]);
    }
  }

  async function loadAudit() {
    if (!id) return;
    try {
      const payload = await api<AuditRecord[] | AssetAuditHistory>(`/api/assets/${id}/history`);
      if (Array.isArray(payload)) {
        setAudit(payload);
        setAuditNote('');
      } else {
        setAudit(payload.items);
        setAuditNote(
          payload.truncated
            ? `Showing the latest ${payload.limit.toLocaleString('en-IN')} of ${payload.total.toLocaleString('en-IN')} records. Older records are not in this list.`
            : '',
        );
      }
      setAuditError('');
    } catch (err) {
      setAuditNote('');
      setAuditError(err instanceof Error ? err.message : 'Could not load the audit trail');
    }
  }

  // An error belongs to the action window that caused it; opening or closing one starts clean.
  useEffect(() => {
    setError('');
    setCheck(null);
  }, [modal]);

  const teamEmployees = useMemo(
    () =>
      employees.filter(
        (e) =>
          e.status === 'Active' &&
          sameDepartment(e.department, asset?.current_assignment?.team_department),
      ),
    [employees, asset?.current_assignment?.team_department],
  );
  const allTeamSelected =
    teamEmployees.length > 0 && teamEmployees.every((emp) => memberIds.includes(String(emp.id)));
  const someTeamSelected = teamEmployees.some((emp) => memberIds.includes(String(emp.id)));

  function closePreview() {
    setPreview((current) => {
      if (current) URL.revokeObjectURL(current.url);
      return null;
    });
  }

  async function previewSaved(row: AssetAttachment) {
    if (!asset) return;
    const blob = await fetchAuthorizedBlob(`/api/assets/${asset.id}/attachments/${row.id}`);
    setPreview((current) => {
      if (current) URL.revokeObjectURL(current.url);
      return {
        name: row.original_filename,
        url: URL.createObjectURL(blob),
        contentType: blob.type || row.content_type,
      };
    });
  }

  async function previewInvoice(importId: number, name: string) {
    const blob = await fetchAuthorizedBlob(`/api/invoice-imports/${importId}/file`);
    setPreview((current) => {
      if (current) URL.revokeObjectURL(current.url);
      return { name, url: URL.createObjectURL(blob), contentType: blob.type || 'application/pdf' };
    });
  }

  async function load() {
    const data = await api<AssetDetailType>(`/api/assets/${id}`);
    setAsset(data);
    void loadAudit();
    void loadInspections();
  }

  async function loadHealth() {
    if (!id) return;
    const requestId = ++healthRequest.current;
    const showLoading = healthRef.current == null;
    if (showLoading) {
      setHealthLoading(true);
      setHealthError(false);
    }
    try {
      const data = await api<AssetHealthType>(`/api/assets/${id}/health`);
      if (requestId !== healthRequest.current) return;
      healthRef.current = data;
      setHealth(data);
      setHealthError(false);
    } catch {
      if (requestId !== healthRequest.current) return;
      if (healthRef.current == null) setHealthError(true);
    } finally {
      if (requestId === healthRequest.current && showLoading) setHealthLoading(false);
    }
  }

  useEffect(() => {
    setShowAllHistory(false);
    setAudit(null);
    setAuditNote('');
    healthRef.current = null;
    healthRequest.current += 1;
    setHealth(null);
    setHealthError(false);
    setHealthLoading(true);
    void loadHealth();
    const requests: Promise<unknown>[] = [load()];
    if (canRead('employees') || canWrite('assignments')) {
      requests.push(
        api<Employee[]>('/api/employees').then((emps) =>
          setEmployees(emps.filter((e) => e.status === 'Active')),
        ),
      );
    }
    Promise.all(requests).catch((e) => setError(e.message));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  useSilentRefresh(() => {
    if (!id) return;
    const requests: Promise<unknown>[] = [load()];
    if (canRead('employees') || canWrite('assignments')) {
      requests.push(
        api<Employee[]>('/api/employees').then((emps) =>
          setEmployees(emps.filter((e) => e.status === 'Active')),
        ),
      );
    }
    return Promise.all(requests)
      .then(() => {
        setError('');
        return loadHealth();
      })
      .catch(() => undefined);
  });

  async function submitReturn(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!asset) return;
    const fd = new FormData(e.currentTarget);
    setBusy(true);
    setError('');
    const issued = asset.current_assignment?.accessories ?? null;
    const returned = accessoriesFromForm(fd, issued);
    const body: Record<string, unknown> = {
      asset_id: asset.id,
      return_date: fd.get('return_date'),
      condition: fd.get('condition'),
      remarks: fd.get('remarks') || null,
      inspection_id: null as number | null,
    };
    if (returned) body.accessories = returned;
    try {
      Object.assign(
        body,
        await conditionPayload(check, { assetId: asset.id, stage: 'RETURN', employeeId: asset.current_assignment?.employee_id }),
      );
      const saved = await api<{ missing_accessories?: string[]; unexpected_accessories?: string[] }>(
        '/api/returns',
        {
          method: 'POST',
          body: JSON.stringify(body),
        },
      );
      const result = accessoryResult(saved.missing_accessories, saved.unexpected_accessories);
      setModal(null);
      await load();
      void loadHealth();
      notify(
        result
          ? `${asset.asset_code} returned. It is now available. ${result}`
          : `${asset.asset_code} returned. It is now available.`,
        'Asset returned',
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed');
    } finally {
      setBusy(false);
    }
  }

  async function submitReassign(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!asset) return;
    if (kind === 'employee' && !newEmployeeId) {
      setError('Please select an employee');
      return;
    }
    if (kind === 'team' && (!teamDepartment || memberIds.length === 0)) {
      setError('Select a team and at least one member');
      return;
    }
    const fd = new FormData(e.currentTarget);
    setBusy(true);
    setError('');
    try {
      const result = await api<{ employee_name: string | null }>('/api/reassign', {
        method: 'POST',
        body: JSON.stringify(
          kind === 'team'
            ? {
                asset_id: asset.id,
                kind: 'team',
                team_department: teamDepartment,
                member_ids: memberIds.map(Number).filter((id) => Number.isInteger(id) && id > 0),
                reassignment_date: fd.get('reassignment_date'),
                reason: fd.get('reason') || null,
                condition: fd.get('condition') || null,
              }
            : {
                asset_id: asset.id,
                kind: 'employee',
                new_employee_id: Number(newEmployeeId),
                reassignment_date: fd.get('reassignment_date'),
                reason: fd.get('reason') || null,
                condition: fd.get('condition') || null,
              },
        ),
      });
      setModal(null);
      await load();
      void loadHealth();
      notify(
        `${asset.asset_code} reassigned to ${result.employee_name || 'the new holder'}.`,
        'Asset reassigned',
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed');
    } finally {
      setBusy(false);
    }
  }

  async function saveMembers() {
    if (!asset?.current_assignment) return;
    if (memberIds.length === 0) {
      setError('Select at least one team member');
      return;
    }
    setSavingMembers(true);
    setError('');
    try {
      await api(`/api/assignments/${asset.current_assignment.id}/members`, {
        method: 'PATCH',
        body: JSON.stringify({
          member_ids: memberIds.map(Number).filter((id) => Number.isInteger(id) && id > 0),
        }),
      });
      setEditMembers(false);
      await load();
      void loadHealth();
      notify(`Team members for ${asset.asset_code} updated.`, 'Team updated');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed');
    } finally {
      setSavingMembers(false);
    }
  }

  async function submitRepair(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!asset) return;
    const fd = new FormData(e.currentTarget);
    setBusy(true);
    setError('');
    try {
      const evidence = await conditionPayload(check, { assetId: asset.id, stage: 'REPAIR_DISPATCH' });
      await api('/api/repairs', {
        method: 'POST',
        body: JSON.stringify({
          asset_id: asset.id,
          repair_date: fd.get('repair_date'),
          problem: fd.get('problem'),
          repair_vendor: fd.get('repair_vendor') || null,
          repair_cost: fd.get('repair_cost') ? Number(fd.get('repair_cost')) : null,
          remarks: fd.get('remarks') || null,
          ...evidence,
        }),
      });
      setModal(null);
      await load();
      void loadHealth();
      notify(`${asset.asset_code} sent for repair.`, 'Sent for repair');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed');
    } finally {
      setBusy(false);
    }
  }

  async function submitDump(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!asset) return;
    const fd = new FormData(e.currentTarget);
    setBusy(true);
    setError('');
    try {
      const evidence = await conditionPayload(check, { assetId: asset.id, stage: 'DISPOSAL' });
      await api('/api/dump', {
        method: 'POST',
        body: JSON.stringify({
          asset_id: asset.id,
          dump_date: fd.get('dump_date'),
          reason: fd.get('reason'),
          condition: fd.get('condition') || 'Damaged',
          remarks: fd.get('remarks') || null,
          ...evidence,
        }),
      });
      setModal(null);
      await load();
      void loadHealth();
      notify(`${asset.asset_code} dumped. It is retired and its history is kept.`, 'Asset dumped');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed');
    } finally {
      setBusy(false);
    }
  }

  async function submitLost(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!asset) return;
    const fd = new FormData(e.currentTarget);
    setBusy(true);
    setError('');
    try {
      await api('/api/lost', {
        method: 'POST',
        body: JSON.stringify({
          asset_id: asset.id,
          lost_date: fd.get('lost_date'),
          reason: fd.get('reason'),
          remarks: fd.get('remarks') || null,
        }),
      });
      setModal(null);
      await load();
      void loadHealth();
      notify(`${asset.asset_code} marked as lost.`, 'Asset marked lost');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed');
    } finally {
      setBusy(false);
    }
  }

  async function submitFound(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!asset) return;
    const fd = new FormData(e.currentTarget);
    setBusy(true);
    setError('');
    try {
      await api('/api/found', {
        method: 'POST',
        body: JSON.stringify({
          asset_id: asset.id,
          found_date: fd.get('found_date'),
          condition: fd.get('condition') || null,
          reason: fd.get('reason') || null,
          remarks: fd.get('remarks') || null,
        }),
      });
      setModal(null);
      await load();
      void loadHealth();
      notify(`${asset.asset_code} marked as found and is available again.`, 'Asset found');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed');
    } finally {
      setBusy(false);
    }
  }

  if (!asset && !error) return <p className="muted">Loading…</p>;
  if (!asset) return <div className="alert error">{error}</div>;

  const canReturn = asset.status === 'ASSIGNED';
  const canReassign = asset.status === 'ASSIGNED';
  const canRepair = !['DUMPED', 'UNDER_REPAIR', 'LOST'].includes(asset.status);
  const canDump = asset.status !== 'DUMPED';
  const canAssign = asset.status === 'AVAILABLE';
  const canMarkLost = ['AVAILABLE', 'ASSIGNED'].includes(asset.status);
  const canMarkFound = asset.status === 'LOST';
  const canEditDetails = !['DUMPED', 'LOST'].includes(asset.status);

  const today = todayIsoDate();
  const specGroups = groupedSpecifications(asset.specifications);

  const bills = (asset.attachments || []).filter((row) => row.kind === 'BILL');
  const sourceInvoice = asset.source_invoice ?? null;
  const invoiceFileName = `invoice-${(sourceInvoice?.invoice_no || sourceInvoice?.reference_no || 'original').replace(/[^\w.-]+/g, '-')}.pdf`;
  const cards = (asset.attachments || []).filter((row) => row.kind === 'WARRANTY_CARD');
  const assetId = asset.id;

  function attachmentItems(rows: AssetAttachment[]) {
    return rows.map((row) => ({
      key: String(row.id),
      name: row.original_filename,
      size: row.size_bytes,
      contentType: row.content_type,
      onView: () =>
        previewSaved(row).catch((err) => setError(err instanceof Error ? err.message : 'View failed')),
      onDownload: () =>
        downloadFile(`/api/assets/${assetId}/attachments/${row.id}`, row.original_filename).catch((err) =>
          setError(err instanceof Error ? err.message : 'Download failed'),
        ),
    }));
  }

  // The audit trail comes newest first; a few show at first and the rest on request.
  const AUDIT_PREVIEW = 5;
  const extraAudit = audit ? Math.max(0, audit.length - AUDIT_PREVIEW) : 0;
  const visibleAudit = audit ? (showAllHistory ? audit : audit.slice(0, AUDIT_PREVIEW)) : [];
  const warrantyTone =
    asset.warranty_status === 'EXPIRED'
      ? 'is-expired'
      : asset.warranty_status === 'EXPIRING_SOON'
        ? 'is-expiring'
        : asset.warranty_status === 'ACTIVE'
          ? 'is-active'
          : 'is-none';

  return (
    <div>
      <PageHeader
        title={asset.asset_code}
        subtitle={formatBrandModel(asset.brand, asset.model) || 'Not recorded'}
        actions={
          <>
            {canWrite('assets') && canEditDetails ? (
              <Link className="btn primary" to={`/assets/${asset.id}/edit`}>
                Edit details
              </Link>
            ) : null}
            <Link className="btn" to="/assets">
              Back to assets
            </Link>
          </>
        }
      />
      {error && !modal ? <div className="alert error">{error}</div> : null}

      <AssetSnapshot asset={asset} />
      <AssetHealth
        health={health}
        loading={healthLoading}
        error={healthError}
        onRetry={() => {
          healthRef.current = null;
          void loadHealth();
        }}
      />

      <div className="asset-hero panel">
        <div>
          <StatusBadge status={asset.status} />
          <p>
            {asset.current_assignment
              ? asset.current_assignment.assignment_kind === 'team'
                ? `Team: ${asset.current_assignment.team_department}`
                : `Employee: ${asset.current_assignment.employee_name} (${asset.current_assignment.employee_code})`
              : 'Not currently assigned'}
          </p>
        </div>
        <div className="action-row">
          <div className="action-group" data-label="Manage">
          {canAssign && canWrite('assignments') ? (
            <Link className="btn action-btn primary" to={`/assignments?asset_id=${asset.id}`}>
              <IconAssign />
              Assign
            </Link>
          ) : null}
          {canReturn && canWrite('returns') ? (
            <button type="button" className="btn action-btn" onClick={() => setModal('return')}>
              <IconReturnArrow />
              Return
            </button>
          ) : null}
          {canReassign && canWrite('assignments') ? (
            <button type="button" className="btn action-btn" onClick={() => {
              setNewEmployeeId('');
              setKind('employee');
              setTeamDepartment('');
              setMemberIds([]);
              setModal('reassign');
            }}>
              <IconReassign />
              Reassign
            </button>
          ) : null}
          {canRepair && canWrite('repairs') ? (
            <button type="button" className="btn action-btn" onClick={() => setModal('repair')}>
              <IconRepair />
              Repair
            </button>
          ) : null}
          </div>
          <div className="action-group" data-label="Record">
          {canMarkFound && canWrite('assets') ? (
            <button type="button" className="btn action-btn primary" onClick={() => setModal('found')}>
              <IconFound />
              Mark as found
            </button>
          ) : null}
          {canMarkLost && canWrite('assets') ? (
            <button type="button" className="btn action-btn warn" onClick={() => setModal('lost')}>
              <IconLost />
              Mark as lost
            </button>
          ) : null}
          {canDump && canWrite('assets') ? (
            <button type="button" className="btn action-btn danger-soft" onClick={() => setModal('dump')}>
              <IconDispose />
              Dispose asset
            </button>
          ) : null}
          </div>
        </div>
      </div>

      <AssetRequests assetId={asset.id} />

      <div className="asset-overview">
        <section className="panel asset-card">
          <header className="asset-card-head">
            <span className="asset-card-icon">
              <IconInfoCard />
            </span>
            <div>
              <p className="asset-card-kicker">Overview</p>
              <h2>Basic information</h2>
            </div>
          </header>

          <dl className={`warranty-banner ${warrantyTone}`}>
            <Fact label="Warranty">
              <StatusBadge status={asset.warranty_status || 'NONE'} />
            </Fact>
            <Fact label="Coverage">{warrantyPeriodLabel(asset.warranty_months)}</Fact>
            <Fact label="Expires">{formatDisplayDate(asset.warranty_expiry_date)}</Fact>
          </dl>

          <dl className="info-tiles">
            <Fact label="Type">{formatAssetTypeName(asset.asset_type.name)}</Fact>
            <Fact label="Serial">
              {asset.serial_number ? (
                <span className="fact-serial">{asset.serial_number}</span>
              ) : (
                <span className="muted">Not recorded</span>
              )}
            </Fact>
            <Fact label="Vendor">{asset.vendor_name || '—'}</Fact>
            <Fact label="Location">{asset.location || '—'}</Fact>
            <Fact label="Server room">{asset.in_server_room ? 'Yes' : 'No'}</Fact>
            {asset.in_server_room ? (
              <Fact label="Server room use">{asset.server_room_in_use ? 'In use' : 'Not in use'}</Fact>
            ) : null}
            <Fact label="Purchase">{formatDisplayDate(asset.purchase_date)}</Fact>
            <Fact label="Cost">{asset.purchase_cost != null ? `₹${asset.purchase_cost}` : '—'}</Fact>
            <Fact label="Received">{formatDisplayDate(asset.received_date)}</Fact>
            {isLaptopOrDesktopType(asset.asset_type.code) && asset.first_active_date ? (
              <Fact label="First active">{formatDisplayDate(asset.first_active_date)}</Fact>
            ) : null}
            {!isLaptopOrDesktopType(asset.asset_type.code) && asset.in_service_date ? (
              <Fact label="In-service">{formatDisplayDate(asset.in_service_date)}</Fact>
            ) : null}
            {asset.manufacturing_date ? (
              <Fact label="Manufactured">{formatDisplayDate(asset.manufacturing_date)}</Fact>
            ) : null}
            <Fact label="Condition">{asset.condition}</Fact>
            {asset.notes ? (
              <Fact label="Notes" className="full">
                <span className="fact-notes">{asset.notes}</span>
              </Fact>
            ) : null}
          </dl>
        </section>

        <section className="panel asset-card">
          <header className="asset-card-head">
            <span className="asset-card-icon">
              <IconSpecCard />
            </span>
            <div>
              <p className="asset-card-kicker">Hardware</p>
              <h2>Specifications</h2>
            </div>
          </header>
          {specGroups.length === 0 ? (
            <div className="info-empty">
              <p className="muted">No specifications recorded.</p>
            </div>
          ) : (
            <div className="spec-groups">
              {specGroups.map((group) => (
                <div key={group.heading || 'details'} className="spec-group">
                  {group.heading ? <h3 className="spec-group-title">{group.heading}</h3> : null}
                  <dl className="info-tiles">
                    {group.items.map((item) => (
                      <Fact key={item.key} label={item.label}>
                        {item.value}
                      </Fact>
                    ))}
                  </dl>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>

      {asset.current_assignment ? (
        <section className="panel">
          <div className="panel-toolbar">
            <h2>Current assignment</h2>
            {asset.current_assignment.assignment_kind === 'team' && canWrite('assignments') && !editMembers ? (
              <button
                type="button"
                className="btn compact"
                onClick={() => {
                  setMemberIds((asset.current_assignment?.members || []).map((m) => String(m.id)));
                  setEditMembers(true);
                }}
              >
                Edit members
              </button>
            ) : null}
          </div>
          {asset.current_assignment.assignment_kind === 'team' ? (
            <>
              <dl className="detail-list inline assignment-facts">
                <div>
                  <dt>Team</dt>
                  <dd>Team {asset.current_assignment.team_department}</dd>
                </div>
                <div>
                  <dt>Date</dt>
                  <dd>{formatDisplayDate(asset.current_assignment.assigned_date)}</dd>
                </div>
                <div>
                  <dt>Assignment</dt>
                  <dd>{asset.current_assignment.assignment_code}</dd>
                </div>
              </dl>
              {(asset.current_assignment.members || []).length > 0 && !editMembers ? (
                <div className="assignment-members">
                  <span className="field-label">
                    Members ({(asset.current_assignment.members || []).length})
                  </span>
                  <div className="member-chips">
                    {(asset.current_assignment.members || []).map((m) => (
                      <ModuleLink key={m.id} module="employees" className="member-chip" to={`/employees/${m.id}`}>
                        <span className="member-option-name">{m.name}</span>
                        {m.employee_code ? (
                          <span className="member-option-code">{m.employee_code}</span>
                        ) : null}
                      </ModuleLink>
                    ))}
                  </div>
                </div>
              ) : null}
            </>
          ) : (
            <dl className="detail-list inline">
              <div>
                <dt>Employee</dt>
                <dd>
                  {asset.current_assignment.employee_id ? (
                    <ModuleLink module="employees" to={`/employees/${asset.current_assignment.employee_id}`}>
                      {asset.current_assignment.employee_name}
                    </ModuleLink>
                  ) : (
                    asset.current_assignment.employee_name
                  )}
                </dd>
              </div>
              <div>
                <dt>Code</dt>
                <dd>{asset.current_assignment.employee_code}</dd>
              </div>
              <div>
                <dt>Date</dt>
                <dd>{formatDisplayDate(asset.current_assignment.assigned_date)}</dd>
              </div>
              <div>
                <dt>Assignment</dt>
                <dd>{asset.current_assignment.assignment_code}</dd>
              </div>
            </dl>
          )}
          <p className="muted">Accessories issued: {formatAccessories(asset.current_assignment.accessories)}</p>
          {asset.current_assignment.assignment_kind === 'team' && canWrite('assignments') ? (
            editMembers ? (
              <div className="member-editor">
                <div className="member-picker">
                  {teamEmployees.length > 0 ? (
                    <label className="checkbox member-select-all">
                      <input
                        type="checkbox"
                        checked={allTeamSelected}
                        ref={(el) => {
                          if (el) el.indeterminate = someTeamSelected && !allTeamSelected;
                        }}
                        onChange={() =>
                          setMemberIds(allTeamSelected ? [] : teamEmployees.map((emp) => String(emp.id)))
                        }
                      />
                      <span className="member-option-name">Select all</span>
                    </label>
                  ) : null}
                  <div className="member-picker-list">
                    {teamEmployees.map((emp) => {
                      const id = String(emp.id);
                      const checked = memberIds.includes(id);
                      return (
                        <label key={emp.id} className="checkbox">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() =>
                              setMemberIds(
                                checked ? memberIds.filter((item) => item !== id) : [...memberIds, id],
                              )
                            }
                          />
                          <span className="member-option-text">
                            <span className="member-option-code">{emp.employee_code}</span>
                            <span className="member-option-name">{emp.name}</span>
                          </span>
                        </label>
                      );
                    })}
                  </div>
                </div>
                <div className="form-actions">
                  <button type="button" className="btn primary" disabled={savingMembers} onClick={() => void saveMembers()}>
                    Save members
                  </button>
                  <button type="button" className="btn" onClick={() => setEditMembers(false)}>
                    Cancel
                  </button>
                </div>
              </div>
            ) : null
          ) : null}
        </section>
      ) : null}

      {inspections && inspections.length > 0 ? (
        <section className="panel" id="condition-checks">
          <div className="panel-toolbar">
            <h2>Condition checks</h2>
            <span className="muted">{inspections.length} check{inspections.length === 1 ? '' : 's'} with photos</span>
          </div>
          <div className="inspection-list">
            {inspections.slice(0, 6).map((inspection) => (
              <div key={inspection.id} className="inspection-card">
                <InspectionSummary inspection={inspection} onOpen={() => setCompareId(inspection.id)} />
                <button type="button" className="btn compact" onClick={() => setCompareId(inspection.id)}>
                  Compare with previous
                </button>
              </div>
            ))}
          </div>
        </section>
      ) : null}
      {compareId ? <InspectionCompareView inspectionId={compareId} onClose={() => setCompareId(null)} /> : null}

      <section className="panel" id="audit-trail">
        <div className="panel-toolbar">
          <h2>Audit trail</h2>
          {audit && audit.length > 0 ? (
            <span className="muted">
              {audit.length} record{audit.length === 1 ? '' : 's'}
            </span>
          ) : null}
        </div>
        {auditError ? <div className="alert error">{auditError}</div> : null}
        {audit === null && !auditError ? <p className="muted">Loading audit trail…</p> : null}
        {audit ? (
          <>
            <p className="muted warranty-hint">
              Every change with who made it, old and new values and the reason. Times are IST. Records cannot be
              edited or deleted. This list shows at most the 2,000 newest records.
            </p>
            {auditNote ? <div className="alert warning">{auditNote}</div> : null}
            <div className={`timeline-scroll${showAllHistory && extraAudit > 0 ? ' is-expanded' : ''}`}>
              <AuditTimeline records={visibleAudit} />
            </div>
            {extraAudit > 0 ? (
              <button
                type="button"
                className="btn compact timeline-more"
                onClick={() => setShowAllHistory((open) => !open)}
              >
                {showAllHistory ? 'Show less' : `Show more (${extraAudit} more)`}
              </button>
            ) : null}
          </>
        ) : null}
      </section>

      <section className="panel attachment-section" id="attachments">
        <h2>Attachments</h2>
        <p className="muted warranty-hint">
          Open a bill or warranty card here, or download a copy. Use Edit details to add or remove files.
        </p>
        {sourceInvoice ? (
          <SourceInvoice
            invoice={sourceInvoice}
            onView={() =>
              previewInvoice(sourceInvoice.import_id, invoiceFileName).catch((err) =>
                setError(err instanceof Error ? err.message : 'View failed'),
              )
            }
            onDownload={() =>
              downloadFile(`/api/invoice-imports/${sourceInvoice.import_id}/file`, invoiceFileName).catch((err) =>
                setError(err instanceof Error ? err.message : 'Download failed'),
              )
            }
          />
        ) : null}
        <div className="attachment-grid">
          <AttachmentDropzone
            title="Purchase bills"
            description="Invoices and receipts"
            emptyText="No purchase bills on this asset."
            items={attachmentItems(bills)}
          />
          <AttachmentDropzone
            title="Warranty card"
            description="Warranty card or extra pages"
            emptyText="No warranty card on this asset."
            items={attachmentItems(cards)}
          />
        </div>
      </section>

      {modal ? (
        <div className="modal-backdrop" onClick={() => setModal(null)}>
          <div className="modal action-modal" onClick={(e) => e.stopPropagation()}>
            {error ? <div className="alert error">{error}</div> : null}
            {modal === 'return' ? (
              <form onSubmit={submitReturn}>
                <div className="action-modal-head">
                  <h3>Return asset</h3>
                  <p className="muted">
                    {asset.asset_code}
                    {asset.current_assignment?.employee_name
                      ? ` · currently with ${asset.current_assignment.employee_name}`
                      : ''}
                  </p>
                </div>
                <div className="action-modal-grid">
                  <label>
                    Return date
                    <DateField name="return_date" defaultValue={today} required />
                  </label>
                  <label>
                    Condition
                    <select name="condition" defaultValue={asset.condition}>
                      {ASSET_CONDITIONS.map((value) => (
                        <option key={value}>{value}</option>
                      ))}
                    </select>
                  </label>
                </div>
                <AccessoryFields
                  key={asset.current_assignment?.id ?? 'return'}
                  issued={asset.current_assignment?.accessories ?? null}
                />
                <label>
                  Remarks
                  <textarea name="remarks" rows={3} />
                </label>
                <ConditionCheckField
                  assetId={asset.id}
                  stage="RETURN"
                  employeeId={asset.current_assignment?.employee_id ?? null}
                  value={check}
                  onChange={setCheck}
                />
                <div className="form-actions">
                  <button type="button" className="btn" onClick={() => setModal(null)}>
                    Cancel
                  </button>
                  <button className="btn primary" disabled={busy}>
                    {busy ? 'Saving…' : 'Confirm return'}
                  </button>
                </div>
              </form>
            ) : null}

            {modal === 'reassign' ? (
              <form onSubmit={submitReassign}>
                <h3>Reassign asset</h3>
                <p className="muted">
                  Current: {asset.current_assignment?.employee_name || '—'}
                </p>
                <AssignmentTarget
                  employees={employees}
                  kind={kind}
                  employeeId={newEmployeeId}
                  teamDepartment={teamDepartment}
                  memberIds={memberIds}
                  excludeEmployeeId={asset.current_assignment?.employee_id}
                  onKindChange={(next) => {
                    setKind(next);
                    setNewEmployeeId('');
                    setTeamDepartment('');
                    setMemberIds([]);
                  }}
                  onEmployeeIdChange={setNewEmployeeId}
                  onTeamDepartmentChange={setTeamDepartment}
                  onMemberIdsChange={setMemberIds}
                />
                <label>
                  Reassignment date
                  <DateField name="reassignment_date" defaultValue={today} required />
                </label>
                <label>
                  Reason
                  <input name="reason" placeholder="Employee Exit" />
                </label>
                <label>
                  Condition
                  <select name="condition" defaultValue={asset.condition}>
                    {ASSET_CONDITIONS.map((value) => (
                      <option key={value}>{value}</option>
                    ))}
                  </select>
                </label>
                <div className="form-actions">
                  <button type="button" className="btn" onClick={() => setModal(null)}>
                    Cancel
                  </button>
                  <button className="btn primary" disabled={busy}>
                    {busy ? 'Saving…' : 'Confirm reassign'}
                  </button>
                </div>
              </form>
            ) : null}

            {modal === 'repair' ? (
              <form onSubmit={submitRepair}>
                <h3>Send for repair</h3>
                <label>
                  Repair date
                  <DateField name="repair_date" defaultValue={today} required />
                </label>
                <label>
                  Problem
                  <textarea name="problem" rows={3} required />
                </label>
                <label>
                  Repair vendor
                  <input name="repair_vendor" />
                </label>
                <label>
                  Estimated cost
                  <input name="repair_cost" type="number" step="0.01" min="0" />
                </label>
                <label>
                  Remarks
                  <textarea name="remarks" rows={2} />
                </label>
                <ConditionCheckField assetId={asset.id} stage="REPAIR_DISPATCH" value={check} onChange={setCheck} />
                <div className="form-actions">
                  <button type="button" className="btn" onClick={() => setModal(null)}>
                    Cancel
                  </button>
                  <button className="btn primary" disabled={busy}>
                    {busy ? 'Saving…' : 'Send to repair'}
                  </button>
                </div>
              </form>
            ) : null}

            {modal === 'dump' ? (
              <form onSubmit={submitDump}>
                <h3>Dispose asset</h3>
                <p className="alert warning">
                  Disposing of this asset retires it for good: it can no longer be assigned, repaired or edited, and this
                  cannot be undone. Its record and history are kept.
                  {asset.current_assignment ? ' The current assignment will be closed.' : ''}
                </p>
                <label>
                  Disposal date
                  <DateField name="dump_date" defaultValue={today} required />
                </label>
                <label>
                  Reason
                  <input name="reason" required placeholder="Beyond Repair" />
                </label>
                <label>
                  Condition
                  <select name="condition" defaultValue="Damaged">
                    <option>Damaged</option>
                    <option>Beyond Repair</option>
                    <option>Obsolete</option>
                  </select>
                </label>
                <label>
                  Remarks
                  <textarea name="remarks" rows={2} />
                </label>
                <ConditionCheckField assetId={asset.id} stage="DISPOSAL" value={check} onChange={setCheck} />
                <div className="form-actions">
                  <button type="button" className="btn" onClick={() => setModal(null)}>
                    Cancel
                  </button>
                  <button className="btn danger" disabled={busy}>
                    {busy ? 'Saving…' : 'Confirm disposal'}
                  </button>
                </div>
              </form>
            ) : null}

            {modal === 'lost' ? (
              <form onSubmit={submitLost}>
                <h3>Mark asset as lost</h3>
                <p className="alert warning">
                  {asset.current_assignment
                    ? 'The current assignment will be closed. You can mark the asset as found later.'
                    : 'You can mark the asset as found later.'}
                </p>
                <label>
                  Lost date
                  <DateField name="lost_date" defaultValue={today} required />
                </label>
                <label>
                  Reason
                  <input name="reason" required placeholder="Not returned by employee" />
                </label>
                <label>
                  Remarks
                  <textarea name="remarks" rows={2} />
                </label>
                <div className="form-actions">
                  <button type="button" className="btn" onClick={() => setModal(null)}>
                    Cancel
                  </button>
                  <button className="btn danger" disabled={busy}>
                    {busy ? 'Saving…' : 'Confirm lost'}
                  </button>
                </div>
              </form>
            ) : null}

            {modal === 'found' ? (
              <form onSubmit={submitFound}>
                <h3>Mark asset as found</h3>
                <p className="muted">The asset will be set back to Available.</p>
                <label>
                  Found date
                  <DateField name="found_date" defaultValue={today} required />
                </label>
                <label>
                  Condition
                  <select name="condition" defaultValue="">
                    <option value="">Keep current ({asset.condition})</option>
                    <option>New</option>
                    <option>Refurbished</option>
                    <option>Fair</option>
                    <option>Damaged</option>
                    <option>Beyond Repair</option>
                    <option>Obsolete</option>
                  </select>
                </label>
                <label>
                  Reason (required)
                  <textarea
                    name="reason"
                    rows={2}
                    required
                    placeholder="Where and how the asset turned up"
                  />
                </label>
                <label>
                  Remarks
                  <textarea name="remarks" rows={2} />
                </label>
                <div className="form-actions">
                  <button type="button" className="btn" onClick={() => setModal(null)}>
                    Cancel
                  </button>
                  <button className="btn primary" disabled={busy}>
                    {busy ? 'Saving…' : 'Confirm found'}
                  </button>
                </div>
              </form>
            ) : null}
          </div>
        </div>
      ) : null}
      <AttachmentPreview
        preview={preview}
        onClose={closePreview}
        onDownload={() => {
          if (!preview) return;
          void fetch(preview.url)
            .then((res) => res.blob())
            .then((blob) => triggerBlobDownload(blob, preview.name));
        }}
      />
    </div>
  );
}
