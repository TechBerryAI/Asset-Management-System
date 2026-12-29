import { useEffect, useMemo, useState } from 'react';
import { api } from '../api/client';
import FilterMenu from '../components/FilterMenu';
import PageHeader from '../components/PageHeader';
import SearchBar from '../components/SearchBar';
import StatusBadge from '../components/StatusBadge';
import { formatAssetTypeName, isOtherAssetType } from '../format';
import { profileFor } from './AssetForm';
import { matchesSearch } from '../search';
import { useSilentRefresh } from '../refresh/useSilentRefresh';
import type { AssetType } from '../types';

function isStatusColumn(name: string) {
  return name.toLowerCase().includes('status');
}

function isMembersColumn(name: string) {
  return name.toLowerCase() === 'members';
}

const MEMBERS_PREVIEW_COUNT = 2;

function columnLabel(name: string) {
  const labels: Record<string, string> = {
    ram: 'RAM',
    ssd: 'SSD',
    generation: 'Generation',
  };
  if (labels[name]) return labels[name];
  const text = name.replaceAll('_', ' ');
  return text.charAt(0).toUpperCase() + text.slice(1);
}

type ReportRow = {
  spec_details?: Record<string, string>;
  [key: string]: string | Record<string, string> | undefined;
};

const GENERIC_SPEC_COLUMNS = new Set(['ram', 'ssd', 'generation']);

function profileFields(code: string) {
  const profile = profileFor(code);
  const fields: { key: string; label: string; section?: string }[] = [];
  const seen = new Set<string>();
  const add = (field: { key: string; label: string }, section?: string) => {
    if (seen.has(field.key)) return;
    seen.add(field.key);
    fields.push({ key: field.key, label: field.label, section });
  };
  for (const field of profile.specs) add(field);
  for (const section of profile.sections ?? []) {
    for (const field of section.fields) add(field, section.heading);
  }
  return fields;
}

function headerFor(name: string, code?: string) {
  if (!code) return columnLabel(name);
  const profile = profileFor(code);
  if (name === 'brand') return profile.brandLabel;
  if (name === 'model') return profile.modelLabel;
  if (name === 'serial_number') return profile.serialLabel;
  const fields = profileFields(code);
  const field = fields.find((item) => item.key === name);
  if (!field) return columnLabel(name);
  const shared = fields.filter((item) => item.label === field.label);
  if (shared.length > 1 && field.section) return `${field.section} ${field.label.toLowerCase()}`;
  return field.label;
}

/** Columns that stay on a type-specific report. Dates, cost, and calculated value do not. */
const TYPED_CONTEXT_COLUMNS = new Set([
  'asset_code',
  'asset_type',
  'brand',
  'model',
  'serial_number',
  'vendor',
  'status',
  'health',
  'employee',
  'employee_code',
  'employee_name',
  'department',
  'location',
  'team',
  'members',
  'member_count',
  'assignment_type',
  'dump_reason',
]);

function columnsForType(base: string[], code?: string) {
  if (!code) return base;
  const fields = profileFields(code).map((field) => field.key);
  const context = base.filter((key) => TYPED_CONTEXT_COLUMNS.has(key));
  const slot = base.findIndex((key) => GENERIC_SPEC_COLUMNS.has(key));
  const contextBeforeSlot =
    slot >= 0 ? base.slice(0, slot).filter((key) => TYPED_CONTEXT_COLUMNS.has(key)).length : -1;
  const afterModel = context.indexOf('model');
  const afterType = context.indexOf('asset_type');
  const insertAt =
    contextBeforeSlot >= 0
      ? contextBeforeSlot
      : afterModel >= 0
        ? afterModel + 1
        : afterType >= 0
          ? afterType + 1
          : context.length;
  const seen = new Set<string>();
  return [...context.slice(0, insertAt), ...fields, ...context.slice(insertAt)].filter((key) => {
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function textValue(row: ReportRow, key: string) {
  const value = row[key];
  return typeof value === 'string' ? value : '';
}

function cellText(row: ReportRow, key: string, preferDetails: boolean) {
  if (preferDetails) {
    const detail = row.spec_details?.[key];
    if (typeof detail === 'string') return detail;
  }
  return textValue(row, key);
}

function rowSearchValues(row: ReportRow) {
  const values = Object.entries(row)
    .filter(([key, value]) => key !== 'spec_details' && typeof value === 'string')
    .map(([, value]) => value as string);
  if (row.spec_details) values.push(...Object.values(row.spec_details));
  return values;
}

const REPORTS = [
  {
    key: 'complete-assets',
    tab: 'All assets',
    title: 'Complete Asset Report',
    description: 'Assets by type, location, vendor, and status. A period limits this to assets purchased or registered in that window.',
  },
  {
    key: 'employee-assets',
    tab: 'By employee',
    title: 'Employee Asset Report',
    description:
      'Open assignments, one row per employee. A team asset is listed once for each member, so do not add the rows to count physical assets. A period keeps assignments that are still open and were issued in that window.',
  },
  {
    key: 'team-assets',
    tab: 'By Team',
    title: 'Team Asset Report',
    description:
      'One row per team asset that is still out. A period keeps assignments that are still open and were issued in that window.',
  },
  {
    key: 'vendor-assets',
    tab: 'By vendor',
    title: 'Vendor Asset Report',
    description: 'Assets grouped by purchase vendor and cost',
  },
  {
    key: 'repairs',
    tab: 'Repairs',
    title: 'Repair Report',
    description: 'Repair tickets with problem, cost, and status',
  },
  {
    key: 'dumped',
    tab: 'Dumped',
    title: 'Dumped Asset Report',
    description: 'Disposed assets with dump reason',
  },
] as const;

type ReportKey = (typeof REPORTS)[number]['key'];

const REPORTS_WITH_TYPE = new Set<ReportKey>([
  'complete-assets',
  'employee-assets',
  'team-assets',
  'vendor-assets',
  'dumped',
]);

function sortAssetTypes(types: AssetType[]) {
  const normal = types.filter((type) => !isOtherAssetType(type));
  const other = types.filter((type) => isOtherAssetType(type));
  normal.sort((a, b) => formatAssetTypeName(a.name).localeCompare(formatAssetTypeName(b.name)));
  return [...normal, ...other];
}

function reportQuery(
  key: ReportKey,
  format?: string,
  filters?: { assetType?: string; status?: string; q?: string },
) {
  const params = new URLSearchParams({ period: 'all' });
  if (format) params.set('format', format);
  if (filters?.assetType) params.set('asset_type', filters.assetType);
  if (filters?.status) params.set('status', filters.status);
  const term = filters?.q?.trim();
  if (term) params.set('q', term);
  return `/api/reports/${key}?${params}`;
}

export default function Reports() {
  const [active, setActive] = useState<ReportKey>('complete-assets');
  const [rows, setRows] = useState<ReportRow[]>([]);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [downloadOpen, setDownloadOpen] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [q, setQ] = useState('');
  const [typeFilter, setTypeFilter] = useState('');
  const [types, setTypes] = useState<AssetType[]>([]);
  const [statusFilter, setStatusFilter] = useState('');
  const [expandedMembers, setExpandedMembers] = useState<Set<string>>(new Set());

  async function refreshTypes() {
    try {
      const next = await api<AssetType[]>('/api/assets/types');
      setTypes(sortAssetTypes(next));
    } catch {
      // Keep the catalog already loaded so a brief failure does not hide Health.
    }
  }

  async function load(key: ReportKey, silent = false) {
    if (!silent) {
      setActive(key);
      if (key !== active) setQ('');
      setTypeFilter('');
      setStatusFilter('');
      setLoading(true);
      setError('');
      setExpandedMembers(new Set());
    }
    try {
      const [data] = await Promise.all([api<ReportRow[]>(reportQuery(key)), refreshTypes()]);
      setRows(data);
      if (silent) setError('');
    } catch (err) {
      if (silent) return;
      setError(err instanceof Error ? err.message : 'Failed');
      setRows([]);
    } finally {
      if (!silent) setLoading(false);
    }
  }

  function toggleMembers(rowKey: string) {
    setExpandedMembers((prev) => {
      const next = new Set(prev);
      if (next.has(rowKey)) next.delete(rowKey);
      else next.add(rowKey);
      return next;
    });
  }

  useEffect(() => {
    void load('complete-assets');
  }, []);

  useSilentRefresh(() => load(active, true));

  async function download(format: 'xlsx' | 'pdf') {
    setDownloadOpen(false);
    setDownloading(true);
    setError('');
    try {
      const blob = await api<Blob>(
        reportQuery(active, format, {
          assetType: typeLabel,
          status: statusFilter,
          q,
        }),
      );
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${active.replaceAll('-', '_')}.${format}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Download failed');
    } finally {
      setDownloading(false);
    }
  }

  const current = REPORTS.find((r) => r.key === active);
  const columns = useMemo(
    () => (rows[0] ? Object.keys(rows[0]).filter((key) => key !== 'spec_details') : []),
    [rows],
  );
  const selectedType = useMemo(() => {
    if (!typeFilter) return undefined;
    return (
      types.find((type) => String(type.id) === typeFilter) ??
      types.find((type) => formatAssetTypeName(type.name) === typeFilter)
    );
  }, [types, typeFilter]);
  const typeByName = useMemo(() => {
    const map = new Map<string, AssetType>();
    for (const type of types) map.set(formatAssetTypeName(type.name), type);
    return map;
  }, [types]);
  const showHealthColumn = useMemo(() => {
    if (!columns.includes('health')) return false;
    if (selectedType) return selectedType.track_lifecycle !== false;
    if (types.length === 0) return true;
    return rows.some((row) => {
      const type = typeByName.get(formatAssetTypeName(textValue(row, 'asset_type')));
      return !type || type.track_lifecycle !== false;
    });
  }, [columns, selectedType, types.length, rows, typeByName]);
  const displayColumns = useMemo(() => {
    const next = columnsForType(columns, selectedType?.code);
    return showHealthColumn ? next : next.filter((key) => key !== 'health');
  }, [columns, selectedType, showHealthColumn]);
  const showTypeFilter = REPORTS_WITH_TYPE.has(active);
  const typeColumn = showTypeFilter && columns.includes('asset_type') ? 'asset_type' : '';
  const typeOptions = useMemo(() => {
    const fromCatalog = types.map((type) => ({
      value: String(type.id),
      label: formatAssetTypeName(type.name),
    }));
    const source = fromCatalog.length
      ? fromCatalog
      : [...new Set(rows.map((row) => textValue(row, 'asset_type')).filter(Boolean))]
          .sort((a, b) => a.localeCompare(b))
          .map((name) => ({ value: name, label: name }));
    return [{ value: '', label: 'All' }, ...source];
  }, [types, rows]);
  const typeLabel = typeFilter
    ? (typeOptions.find((option) => option.value === typeFilter)?.label ?? '')
    : '';
  const filterNote = [
    typeLabel,
    statusFilter ? statusFilter.replaceAll('_', ' ') : '',
    q.trim() ? `matching “${q.trim()}”` : '',
  ]
    .filter(Boolean)
    .join(', ');
  const statusColumn = useMemo(() => columns.find(isStatusColumn), [columns]);
  const statusOptions = useMemo(() => {
    if (!statusColumn) return [];
    const values = new Set<string>();
    for (const row of rows) {
      const status = textValue(row, statusColumn);
      if (status) values.add(status);
    }
    return [...values].sort();
  }, [rows, statusColumn]);
  const visible = useMemo(
    () =>
      rows.filter((row) => {
        if (typeColumn && typeLabel && formatAssetTypeName(textValue(row, typeColumn)) !== typeLabel) return false;
        if (statusColumn && statusFilter && textValue(row, statusColumn) !== statusFilter) return false;
        return matchesSearch(q, rowSearchValues(row));
      }),
    [rows, q, typeColumn, typeLabel, statusColumn, statusFilter],
  );
  return (
    <div>
      <PageHeader title="Reports" subtitle="Operational reports you can view and download" />
      {error ? <div className="alert error">{error}</div> : null}

      <section className="panel report-panel">
        <div className="report-tabs" role="tablist" aria-label="Report type">
          {REPORTS.map((r) => (
            <button
              key={r.key}
              type="button"
              role="tab"
              aria-selected={active === r.key}
              className={active === r.key ? 'active' : ''}
              onClick={() => void load(r.key)}
            >
              {r.tab}
            </button>
          ))}
        </div>

        <div className="report-body">
          <div className="panel-toolbar">
            <div>
              <h2>{current?.title}</h2>
              <p className="muted">{current?.description}</p>
            </div>
          </div>

          <SearchBar value={q} onChange={setQ} placeholder="Search this report">
            {showTypeFilter ? (
              <FilterMenu
                label="Type"
                value={typeFilter}
                options={typeOptions}
                onChange={setTypeFilter}
                disabled={loading}
              />
            ) : null}
            {statusColumn ? (
              <FilterMenu
                label="Status"
                value={statusFilter}
                options={[
                  { value: '', label: 'All' },
                  ...statusOptions.map((s) => ({ value: s, label: s.replaceAll('_', ' ') })),
                ]}
                onChange={setStatusFilter}
                disabled={loading}
              />
            ) : null}
            <button type="button" className="btn" onClick={() => void load(active)} disabled={loading}>
              Refresh
            </button>
            <button
              type="button"
              className="btn primary"
              onClick={() => setDownloadOpen(true)}
              disabled={!visible.length || downloading || loading}
            >
              {downloading ? 'Downloading…' : 'Download'}
            </button>
          </SearchBar>

          {loading ? (
            <p className="report-empty">Loading report…</p>
          ) : rows.length === 0 ? (
            <p className="report-empty">No rows in this report.</p>
          ) : (
            <>
              <p className="muted page-stats-count report-count">
                Showing {visible.length} of {rows.length} {rows.length === 1 ? 'row' : 'rows'}
                {q.trim() ? ` matching “${q.trim()}”` : ''}
                {typeLabel ? ` · ${typeLabel}` : ''}
                {statusFilter ? ` · ${statusFilter.replaceAll('_', ' ')}` : ''}
              </p>
              <div className="table-scroll report-table">
                <table className="table-align-center">
                  <thead>
                    <tr>
                      {displayColumns.map((c) => (
                        <th key={c}>{headerFor(c, selectedType?.code)}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {visible.length === 0 ? (
                      <tr>
                        <td colSpan={displayColumns.length} className="muted">
                          No rows found.
                        </td>
                      </tr>
                    ) : (
                      visible.map((row, idx) => {
                        const rowKey =
                          columns.map((c) => textValue(row, c)).join('||') || String(idx);
                        const preferDetails = Boolean(selectedType);
                        return (
                          <tr key={rowKey}>
                            {displayColumns.map((c) => {
                              const rowType = typeByName.get(formatAssetTypeName(textValue(row, 'asset_type')));
                              const value =
                                c === 'health' && rowType?.track_lifecycle === false
                                  ? ''
                                  : cellText(row, c, preferDetails);
                              return (
                              <td key={c}>
                                {isStatusColumn(c) && value ? (
                                  <StatusBadge status={value} />
                                ) : isMembersColumn(c) && value ? (
                                  (() => {
                                    const names = value
                                      .split(',')
                                      .map((name) => name.trim())
                                      .filter(Boolean);
                                    const expanded = expandedMembers.has(rowKey);
                                    const shown = expanded ? names : names.slice(0, MEMBERS_PREVIEW_COUNT);
                                    const remaining = names.length - shown.length;
                                    return (
                                      <span className="member-list">
                                        {shown.map((name, i) => (
                                          <span className="member-line" key={i}>
                                            {name}
                                            {i < shown.length - 1 || remaining > 0 ? ',' : ''}
                                          </span>
                                        ))}
                                        {remaining > 0 ? (
                                          <button
                                            type="button"
                                            className="member-more-link"
                                            onClick={() => toggleMembers(rowKey)}
                                          >
                                            +{remaining} more
                                          </button>
                                        ) : names.length > MEMBERS_PREVIEW_COUNT ? (
                                          <button
                                            type="button"
                                            className="member-more-link"
                                            onClick={() => toggleMembers(rowKey)}
                                          >
                                            Show less
                                          </button>
                                        ) : null}
                                      </span>
                                    );
                                  })()
                                ) : (
                                  value || '—'
                                )}
                              </td>
                              );
                            })}
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      </section>

      {downloadOpen ? (
        <div className="modal-backdrop" onClick={() => setDownloadOpen(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <h3>Download report</h3>
            <p className="muted">
              {current?.title}
              {filterNote ? ` — ${filterNote}` : ''}. Choose Excel or PDF.
            </p>
            <div className="form-actions">
              <button type="button" className="btn" onClick={() => setDownloadOpen(false)}>
                Cancel
              </button>
              <button type="button" className="btn primary" onClick={() => void download('xlsx')}>
                Excel
              </button>
              <button type="button" className="btn primary" onClick={() => void download('pdf')}>
                PDF
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
