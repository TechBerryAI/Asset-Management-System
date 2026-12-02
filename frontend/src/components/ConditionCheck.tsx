import { useEffect, useMemo, useRef, useState, type DragEvent } from 'react';
import { api } from '../api/client';
import { formatFileSize, formatIstDateTime } from '../format';
import type { Inspection, InspectionCompare, InspectionTemplate } from '../types';
import AuthImage from './AuthImage';
import { IconTrash, IconUpload } from './icons';

export type Shot = { id: number; file: File; url: string; label: string };

/** Photos and the overall condition entered inside an action's own form, not yet saved. */
export type ConditionDraft = { shots: Shot[]; overall: string };

const MAX_SHOTS = 12;
const DEFAULT_OVERALL = 'Good';
// Any image is accepted. The extensions cover files a phone or scanner gives that
// browsers do not always label as an image.
const IMAGE_ACCEPT = 'image/*,.heic,.heif,.avif,.tif,.tiff,.bmp,.gif,.jfif,.webp';
const IMAGE_EXT = /\.(jpe?g|jfif|png|webp|gif|bmp|tiff?|heic|heif|avif|ico)$/i;

function isImageFile(file: File) {
  return file.type.startsWith('image/') || IMAGE_EXT.test(file.name);
}

/**
 * Saves the photos entered in a form as one condition check and returns it, so the
 * action that follows (return, repair, disposal) can reference it. Nothing is uploaded
 * until the person confirms the action, and the whole thing is one window.
 * Returns null when no photos were added; the action then says if photos are required.
 */
export async function saveCondition(
  draft: ConditionDraft | null,
  target: { assetId: number; stage: string; employeeId?: number | null },
): Promise<Inspection | null> {
  if (!draft || draft.shots.length === 0) return null;
  const fd = new FormData();
  fd.set('asset_id', String(target.assetId));
  fd.set('stage', target.stage);
  fd.set('overall_condition', draft.overall || DEFAULT_OVERALL);
  if (target.employeeId) fd.set('employee_id', String(target.employeeId));
  for (const s of draft.shots) {
    fd.append('photos', s.file, s.file.name || `${s.label}.jpg`);
    fd.append('photo_labels', s.label.trim() || 'Photo');
  }
  return api<Inspection>('/api/inspections', { method: 'POST', body: fd });
}

/** Thumbnails and the key facts of one check. */
export function InspectionSummary({ inspection, onOpen }: { inspection: Inspection; onOpen?: (photoId: number) => void }) {
  const issues = Object.entries(inspection.checklist)
    .filter(([, v]) => v === 'ISSUE')
    .map(([k]) => inspection.checklist_labels[k] ?? k);
  return (
    <div className="inspection-summary">
      <div className="inspection-head">
        <strong>{inspection.stage_label}</strong>
        <span className={`badge condition-${inspection.overall_condition.replace(' ', '-').toLowerCase()}`}>
          {inspection.overall_condition}
        </span>
      </div>
      <small className="muted">
        {formatIstDateTime(inspection.inspected_at)} · {inspection.inspected_by || 'Unknown'} · {inspection.photo_count}{' '}
        photo(s)
        {inspection.employee_name ? ` · from ${inspection.employee_name}` : ''}
      </small>
      {issues.length ? <p className="inspection-issues">Issues: {issues.join(', ')}</p> : null}
      {inspection.notes ? <p>{inspection.notes}</p> : null}
      <div className="inspection-thumbs">
        {inspection.photos.map((p) => (
          <figure key={p.id}>
            <AuthImage fileId={p.id} thumb alt={p.label || p.file_name} onClick={onOpen ? () => onOpen(p.id) : undefined} />
            <figcaption>{p.label || 'Photo'}</figcaption>
          </figure>
        ))}
      </div>
    </div>
  );
}

/**
 * The photo proof and overall condition for an action, shown inside that action's own
 * form. Photos are chosen from the device (or dropped in), labelled and checked there;
 * they are saved together with the action by `saveCondition`.
 */
export function ConditionCheckField({
  assetId,
  stage,
  value,
  onChange,
}: {
  assetId: number | null;
  stage: string;
  employeeId?: number | null;
  value: ConditionDraft | null;
  onChange: (draft: ConditionDraft | null) => void;
}) {
  const [template, setTemplate] = useState<InspectionTemplate | null>(null);
  const [error, setError] = useState('');
  const [over, setOver] = useState(false);
  const nextId = useRef(1);
  const pickRef = useRef<HTMLInputElement>(null);
  const urls = useRef<string[]>([]);

  useEffect(() => {
    setTemplate(null);
    if (!assetId) return;
    api<InspectionTemplate>(`/api/inspections/template?asset_id=${assetId}&stage=${stage}`)
      .then(setTemplate)
      .catch(() => setTemplate(null));
  }, [assetId, stage]);

  // Preview addresses made while the form is open are released when it closes.
  useEffect(
    () => () => {
      for (const url of urls.current) URL.revokeObjectURL(url);
    },
    [],
  );

  const draft: ConditionDraft = value ?? { shots: [], overall: DEFAULT_OVERALL };
  const rule = template?.rule ?? null;
  const minPhotos = rule?.min_photos ?? 0;
  const suggested = template?.photo_slots ?? [];
  const conditions = template?.overall_conditions ?? ['Good', 'Damaged', 'Beyond repair'];

  const matching = useMemo(() => draft.shots.length, [draft.shots.length]);

  if (!assetId) return null;

  function addFiles(list: FileList | File[] | null) {
    const files = Array.from(list ?? []);
    if (!files.length) return;
    const images = files.filter(isImageFile);
    const accepted = images.slice(0, Math.max(MAX_SHOTS - draft.shots.length, 0));
    const problems: string[] = [];
    if (images.length < files.length) problems.push(`${files.length - images.length} file(s) skipped: only images can be uploaded.`);
    if (images.length > accepted.length) problems.push(`Only ${MAX_SHOTS} photos can be added; ${images.length - accepted.length} skipped.`);
    setError(problems.join(' '));
    if (!accepted.length) return;
    const added = accepted.map((file, i) => {
      const url = URL.createObjectURL(file);
      urls.current.push(url);
      // Suggested views (front, back, ...) are used in order for the first photos.
      const label = suggested[draft.shots.length + i] ?? `Photo ${draft.shots.length + i + 1}`;
      return { id: nextId.current++, file, url, label };
    });
    onChange({ ...draft, shots: [...draft.shots, ...added] });
  }

  function setLabel(id: number, label: string) {
    onChange({ ...draft, shots: draft.shots.map((x) => (x.id === id ? { ...x, label } : x)) });
  }

  function removeShot(id: number) {
    const next = draft.shots.filter((x) => x.id !== id);
    onChange(next.length ? { ...draft, shots: next } : null);
  }

  function onDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setOver(false);
    addFiles(e.dataTransfer.files);
  }

  return (
    <fieldset className="full photo-upload">
      <legend>
        Photo proof ({matching}
        {minPhotos ? ` of at least ${minPhotos}` : ''})
      </legend>
      {rule ? (
        <p className="muted photo-hint">
          {rule.required
            ? `Required: upload at least ${minPhotos} photo(s) of the asset.`
            : minPhotos
              ? `Recommended: at least ${minPhotos} photo(s) of the asset.`
              : 'Photos are optional here.'}{' '}
          Date, time and your name are added automatically.
        </p>
      ) : null}
      {error ? <div className="alert error">{error}</div> : null}
      <div
        className={`photo-dropzone${over ? ' is-over' : ''}`}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
      >
        <span className="photo-dropzone-icon" aria-hidden="true">
          <IconUpload />
        </span>
        <strong>Drag photos here</strong>
        <span className="muted">or</span>
        <button type="button" className="btn primary compact" onClick={() => pickRef.current?.click()}>
          Choose photos
        </button>
        <small className="muted">
          Any image format (JPG, PNG, WEBP, HEIC, GIF, BMP, TIFF…). Up to {MAX_SHOTS} photos, 10 MB each.
        </small>
        <input
          ref={pickRef}
          type="file"
          hidden
          multiple
          accept={IMAGE_ACCEPT}
          aria-label="Choose photos"
          onChange={(e) => {
            addFiles(e.target.files);
            e.target.value = '';
          }}
        />
      </div>
      {suggested.length ? <p className="muted photo-hint">Suggested views: {suggested.join(', ')}.</p> : null}
      {draft.shots.length ? (
        <ul className="photo-list">
          {draft.shots.map((s) => (
            <li key={s.id} className="photo-card">
              <img src={s.url} alt={s.label} />
              <input
                value={s.label}
                maxLength={60}
                list={`photo-labels-${stage}`}
                aria-label={`Label for ${s.file.name}`}
                onChange={(e) => setLabel(s.id, e.target.value)}
              />
              <small className="muted" title={s.file.name}>
                {s.file.name} · {formatFileSize(s.file.size)}
              </small>
              <button
                type="button"
                className="icon-btn delete"
                aria-label={`Remove ${s.file.name}`}
                title="Remove"
                onClick={() => removeShot(s.id)}
              >
                <IconTrash />
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      <datalist id={`photo-labels-${stage}`}>
        {suggested.map((label) => (
          <option key={label} value={label} />
        ))}
      </datalist>
      {draft.shots.length ? (
        <label className="photo-overall">
          Overall condition
          <select value={draft.overall} onChange={(e) => onChange({ ...draft, overall: e.target.value })}>
            {conditions.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
        </label>
      ) : null}
    </fieldset>
  );
}

/** Previous and current photos side by side. */
export function InspectionCompareView({ inspectionId, onClose }: { inspectionId: number; onClose: () => void }) {
  const [data, setData] = useState<InspectionCompare | null>(null);
  const [error, setError] = useState('');
  const [zoom, setZoom] = useState<number | null>(null);

  useEffect(() => {
    api<InspectionCompare>(`/api/inspections/${inspectionId}`)
      .then(setData)
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not load the comparison'));
  }, [inspectionId]);

  const labels = useMemo(() => {
    if (!data) return [];
    const all = [...data.current.photos, ...(data.previous?.photos ?? [])].map((p) => p.label || 'Photo');
    return Array.from(new Set(all));
  }, [data]);

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal compare-modal" role="dialog" aria-modal="true" aria-label="Compare condition checks" onClick={(e) => e.stopPropagation()}>
        <h3>Compare condition checks</h3>
        {error ? <div className="alert error">{error}</div> : null}
        {!data && !error ? <p className="muted">Loading…</p> : null}
        {data ? (
          <>
            <div className="compare-grid compare-head">
              <div>
                <p className="confirm-kicker">Before</p>
                {data.previous ? <InspectionSummaryFacts inspection={data.previous} /> : <p className="muted">No earlier check.</p>}
              </div>
              <div>
                <p className="confirm-kicker">Now</p>
                <InspectionSummaryFacts inspection={data.current} />
              </div>
            </div>
            {labels.map((label) => {
              const before = data.previous?.photos.find((p) => (p.label || 'Photo') === label);
              const now = data.current.photos.find((p) => (p.label || 'Photo') === label);
              return (
                <div key={label} className="compare-grid">
                  <figure>
                    {before ? <AuthImage fileId={before.id} alt={`${label} before`} onClick={() => setZoom(before.id)} /> : <span className="muted">No photo</span>}
                    <figcaption>{label}</figcaption>
                  </figure>
                  <figure>
                    {now ? <AuthImage fileId={now.id} alt={`${label} now`} onClick={() => setZoom(now.id)} /> : <span className="muted">No photo</span>}
                    <figcaption>{label}</figcaption>
                  </figure>
                </div>
              );
            })}
          </>
        ) : null}
        <div className="form-actions">
          <button type="button" className="btn" onClick={onClose} autoFocus>
            Close
          </button>
        </div>
        {zoom ? (
          <div className="photo-zoom" onClick={() => setZoom(null)} role="presentation">
            <AuthImage fileId={zoom} alt="Full-size photo" />
          </div>
        ) : null}
      </div>
    </div>
  );
}

function InspectionSummaryFacts({ inspection }: { inspection: Inspection }) {
  return (
    <div>
      <strong>{inspection.stage_label}</strong> — {inspection.overall_condition}
      <br />
      <small className="muted">
        {formatIstDateTime(inspection.inspected_at)} · {inspection.inspected_by}
      </small>
    </div>
  );
}
