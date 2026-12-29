import { useEffect, useMemo, useRef, useState, type DragEvent } from 'react';
import { api } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { formatFileSize, formatIstDateTime } from '../format';
import type { Inspection, InspectionCompare, InspectionTemplate } from '../types';
import AuthImage from './AuthImage';
import { IconTrash, IconUpload } from './icons';

export type Shot = { id: number; file: File; url: string; label: string };

/** What the rules ask of the step this form is for, learned from the server. */
export type PhotoRule = { required: boolean; min_photos: number; label: string };

/**
 * Photos and the overall condition entered inside an action's own form, not yet saved.
 * `override` is the reason for going without the photos (Admin / IT Admin): null or missing means
 * the photos are being provided, an empty string means the person ticked the box but gave no reason yet.
 */
export type ConditionDraft = { shots: Shot[]; overall: string; override?: string | null; rule?: PhotoRule | null };

export const OVERRIDE_REASON_MISSING = 'Enter the reason the photos cannot be provided.';

/** The reason typed for going without photos, or null when the photos are being provided. */
export function photoOverrideReason(draft: ConditionDraft | null): string | null {
  return draft && draft.override != null ? draft.override.trim() : null;
}

/** Stops a save before anything is sent: a blank reason, or too few photos where they are required. */
export function checkCondition(draft: ConditionDraft | null) {
  if (draft && draft.override != null) {
    if (!draft.override.trim()) throw new Error(OVERRIDE_REASON_MISSING);
    return;
  }
  const rule = draft?.rule;
  if (!rule?.required) return;
  const have = draft?.shots.length ?? 0;
  if (have < rule.min_photos) {
    throw new Error(
      `${rule.label} needs at least ${rule.min_photos} photo(s); ${have} added. ` +
        'If the photos cannot be provided, tick the override box and give a reason.',
    );
  }
}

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
  checkCondition(draft);
  if (!draft || draft.override != null || draft.shots.length === 0) return null;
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

/**
 * What an action sends for its photo rule: the saved check, or the reason for going without photos.
 * The server decides who may do either; this only prepares the request.
 */
export async function conditionPayload(
  draft: ConditionDraft | null,
  target: { assetId: number; stage: string; employeeId?: number | null },
): Promise<{ inspection_id: number | null; photo_override_reason: string | null }> {
  const inspection = await saveCondition(draft, target);
  return { inspection_id: inspection?.id ?? null, photo_override_reason: photoOverrideReason(draft) };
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
  const { canHandlePhotoEvidence } = useAuth();
  const [template, setTemplate] = useState<InspectionTemplate | null>(null);
  const [error, setError] = useState('');
  const [over, setOver] = useState(false);
  const nextId = useRef(1);
  const pickRef = useRef<HTMLInputElement>(null);
  const urls = useRef<string[]>([]);

  useEffect(() => {
    setTemplate(null);
    if (!assetId || !canHandlePhotoEvidence) return;
    api<InspectionTemplate>(`/api/inspections/template?asset_id=${assetId}&stage=${stage}`)
      .then(setTemplate)
      .catch(() => setTemplate(null));
  }, [assetId, stage, canHandlePhotoEvidence]);

  // Preview addresses made while the form is open are released when it closes.
  useEffect(
    () => () => {
      for (const url of urls.current) URL.revokeObjectURL(url);
    },
    [],
  );

  const draft: ConditionDraft = value ?? { shots: [], overall: DEFAULT_OVERALL };
  const rule = template?.rule ?? null;
  const overriding = draft.override != null;
  const learned = value?.rule;

  // The form needs the rule too, so it can refuse a save with too few photos before anything is sent.
  useEffect(() => {
    if (!rule) return;
    if (learned && learned.required === rule.required && learned.min_photos === rule.min_photos && learned.label === rule.label) return;
    onChange({
      ...(value ?? { shots: [], overall: DEFAULT_OVERALL }),
      rule: { required: rule.required, min_photos: rule.min_photos, label: rule.label },
    });
  }, [rule?.required, rule?.min_photos, rule?.label]);
  const minPhotos = rule?.min_photos ?? 0;
  const suggested = template?.photo_slots ?? [];
  const conditions = template?.overall_conditions ?? ['Good', 'Damaged', 'Beyond repair'];

  const matching = useMemo(() => draft.shots.length, [draft.shots.length]);

  // Photo evidence is for Admin / IT Admin only: nobody else sees it.
  if (!assetId || !canHandlePhotoEvidence) return null;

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
    onChange({ ...draft, shots: draft.shots.filter((x) => x.id !== id) });
  }

  // Photos and an override do not go together: choosing the override clears any photos added.
  function setOverride(on: boolean) {
    onChange(on ? { ...draft, shots: [], override: '' } : { ...draft, override: null });
  }

  function onDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setOver(false);
    addFiles(e.dataTransfer.files);
  }

  const requirement = rule
    ? rule.required
      ? overriding
        ? 'Photos are required for this step.'
        : `Required: upload at least ${minPhotos} photo(s) of the asset.`
      : minPhotos
        ? `Recommended: at least ${minPhotos} photo(s) of the asset.`
        : 'Photos are optional here.'
    : null;

  return (
    <section className="full photo-upload">
      <div className="photo-upload-head">
        <div>
          <h4>{overriding ? 'Photo proof (override)' : 'Photo proof'}</h4>
          {requirement ? (
            <p className="muted photo-hint">
              {requirement} Date, time and your name are added automatically.
            </p>
          ) : null}
        </div>
        {!overriding && minPhotos ? (
          <span className={`photo-count${matching >= minPhotos ? ' is-ready' : ''}`}>
            {matching} of {minPhotos}
          </span>
        ) : !overriding ? (
          <span className="photo-count">{matching} added</span>
        ) : null}
      </div>
      {error ? <div className="alert error">{error}</div> : null}
      {rule?.required ? (
        <label className={`photo-override-toggle${overriding ? ' is-on' : ''}`}>
          <input type="checkbox" checked={overriding} onChange={(e) => setOverride(e.target.checked)} />
          <span>
            <strong>I cannot provide the photos (override)</strong>
            <small>Use this only when the photographs cannot be taken. A reason is required.</small>
          </span>
        </label>
      ) : null}
      {overriding ? (
        <div className="photo-override">
          <label>
            Reason the photos cannot be provided
            <textarea
              rows={3}
              maxLength={500}
              value={draft.override ?? ''}
              aria-invalid={!draft.override?.trim()}
              onChange={(e) => onChange({ ...draft, override: e.target.value })}
            />
          </label>
          {!draft.override?.trim() ? <small className="photo-override-error">{OVERRIDE_REASON_MISSING}</small> : null}
          <p className="muted photo-hint" role="status">
            This step will go ahead without photographs and is recorded as an override, not as photos. Your name, the
            date and time, the asset, this step and your reason are saved in the audit trail.
          </p>
        </div>
      ) : (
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
        <span className="muted">or choose files from this computer</span>
        <button type="button" className="btn primary compact" onClick={() => pickRef.current?.click()}>
          Choose photos
        </button>
        <small className="muted">
          JPG, PNG, WEBP, HEIC and other image formats. Up to {MAX_SHOTS} photos, 10 MB each.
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
      )}
      {!overriding && suggested.length ? (
        <div className="photo-suggested">
          <span>Suggested views</span>
          <ul>
            {suggested.map((label) => (
              <li key={label}>{label}</li>
            ))}
          </ul>
        </div>
      ) : null}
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
    </section>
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
