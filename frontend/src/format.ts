const ACRONYMS = new Set([
  'AC',
  'CPU',
  'DC',
  'DDR',
  'DDR3',
  'DDR4',
  'DDR5',
  'DVD',
  'GPU',
  'HDD',
  'HDMI',
  'IPS',
  'JIO',
  'LAN',
  'LCD',
  'LED',
  'LG',
  'NVME',
  'OLED',
  'OS',
  'PCIE',
  'PP',
  'PSU',
  'R45',
  'RAM',
  'RJ45',
  'RTX',
  'SATA',
  'SSD',
  'TP',
  'TV',
  'USB',
  'VGA',
  'WAN',
  'WIFI',
]);

const DISPLAY_WORDS: Record<string, string> = {
  POE: 'PoE',
};

function formatWord(word: string) {
  const upper = word.toUpperCase();
  if (DISPLAY_WORDS[upper]) return DISPLAY_WORDS[upper];
  if (ACRONYMS.has(upper)) return upper;
  if (/^\d+$/.test(word)) return word;
  if (/^\d+v$/i.test(word)) return `${word.slice(0, -1)}V`;
  return word.charAt(0).toUpperCase() + word.slice(1).toLowerCase();
}

export function formatAssetTypeName(name?: string | null) {
  if (!name) return '';
  return name
    .trim()
    .replace(/[A-Za-z0-9]+|[^A-Za-z0-9]+/g, (token) =>
      /[A-Za-z0-9]/.test(token) ? formatWord(token) : token,
    );
}

export function typeNameFromAssetCode(assetCode?: string | null) {
  const match = assetCode?.match(/^AST-([A-Z0-9]+)-/i);
  return match ? formatAssetTypeName(match[1]) : '';
}

export function assignedAssetTypeName(a: {
  asset_code?: string | null;
  asset_type_name?: string | null;
}) {
  return formatAssetTypeName(a.asset_type_name) || typeNameFromAssetCode(a.asset_code) || '—';
}

function recordedPart(value?: string | null) {
  const text = value?.trim();
  if (!text || /^not recorded$/i.test(text)) return '';
  return text;
}

export function formatBrandModel(brand?: string | null, model?: string | null) {
  const parts = [recordedPart(brand), recordedPart(model)]
    .map((part) => formatAssetTypeName(part))
    .filter(Boolean);
  if (parts.length) {
    return parts.join(' ').replace(/\s+/g, ' ').trim();
  }
  if (brand?.trim() || model?.trim()) return 'Not recorded';
  return '';
}

export const WARRANTY_PERIODS = [
  { months: 3, label: '3 months' },
  { months: 6, label: '6 months' },
  { months: 12, label: '1 year' },
  { months: 24, label: '2 years' },
  { months: 36, label: '3 years' },
  { months: 60, label: '5 years' },
] as const;

export function warrantyPeriodLabel(months?: number | null) {
  if (!months) return 'No warranty';
  return WARRANTY_PERIODS.find((period) => period.months === months)?.label ?? `${months} months`;
}

function calendarParts(year: number, month: number, day: number) {
  if (!Number.isInteger(year) || !Number.isInteger(month) || !Number.isInteger(day)) return null;
  if (month < 1 || month > 12 || day < 1 || day > 31) return null;
  const probe = new Date(Date.UTC(year, month - 1, day));
  if (probe.getUTCFullYear() !== year || probe.getUTCMonth() !== month - 1 || probe.getUTCDate() !== day) {
    return null;
  }
  return { year, month, day };
}

function pad(value: number) {
  return String(value).padStart(2, '0');
}

/** Display a stored yyyy-mm-dd value as dd/mm/yyyy. */
export function formatDisplayDate(value?: string | null, empty = '—') {
  if (!value?.trim()) return empty;
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value.trim());
  if (!match) return empty;
  const parts = calendarParts(Number(match[1]), Number(match[2]), Number(match[3]));
  if (!parts) return empty;
  return `${pad(parts.day)}/${pad(parts.month)}/${parts.year}`;
}

/** Display a timestamp as dd/mm/yyyy HH:mm:ss in the viewer's local time. */
export function formatDisplayDateTime(value?: string | null, empty = '—') {
  if (!value?.trim()) return empty;
  const trimmed = value.trim();
  if (/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) return formatDisplayDate(trimmed, empty);
  const parsed = new Date(trimmed);
  if (Number.isNaN(parsed.getTime())) return formatDisplayDate(trimmed, empty);
  const datePart = formatDisplayDate(
    `${parsed.getFullYear()}-${pad(parsed.getMonth() + 1)}-${pad(parsed.getDate())}`,
    '',
  );
  if (!datePart) return empty;
  return `${datePart} ${pad(parsed.getHours())}:${pad(parsed.getMinutes())}:${pad(parsed.getSeconds())}`;
}

const IST_FORMAT = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Kolkata',
  day: '2-digit',
  month: '2-digit',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hour12: false,
});

/** A stored UTC timestamp shown as dd/mm/yyyy HH:mm:ss IST, whatever the viewer's time zone. */
export function formatIstDateTime(value?: string | null, empty = '—') {
  if (!value?.trim()) return empty;
  const parsed = new Date(value.trim());
  if (Number.isNaN(parsed.getTime())) return empty;
  return `${IST_FORMAT.format(parsed).replace(',', '')} IST`;
}

export function todayIsoDate() {
  const now = new Date();
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

export function maskDateInput(raw: string) {
  const digits = raw.replace(/\D/g, '').slice(0, 8);
  if (digits.length <= 2) return digits;
  if (digits.length <= 4) return `${digits.slice(0, 2)}/${digits.slice(2)}`;
  return `${digits.slice(0, 2)}/${digits.slice(2, 4)}/${digits.slice(4)}`;
}

/** Convert a complete dd/mm/yyyy value to yyyy-mm-dd. Incomplete or invalid input returns ''. */
export function displayDateToIso(value: string) {
  const match = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(value.trim());
  if (!match) return '';
  const parts = calendarParts(Number(match[3]), Number(match[2]), Number(match[1]));
  if (!parts) return '';
  return `${parts.year}-${pad(parts.month)}-${pad(parts.day)}`;
}

export function formatSnapshotDate(value?: string | null) {
  return formatDisplayDate(value, '') || 'Not available';
}

export function formatInr(value?: string | number | null) {
  if (value == null || value === '') return 'Not available';
  const amount = typeof value === 'number' ? value : Number(value);
  if (!Number.isFinite(amount)) return 'Not available';
  const hasPaise = Math.round(Math.abs(amount) * 100) % 100 !== 0;
  const formatted = new Intl.NumberFormat('en-IN', {
    minimumFractionDigits: hasPaise ? 2 : 0,
    maximumFractionDigits: hasPaise ? 2 : 0,
  }).format(amount);
  return `₹${formatted}`;
}

/**
 * Format an amount in its own currency. Software subscriptions carry a currency per row and
 * amounts in different currencies are never mixed. Hardware keeps using formatInr.
 */
export function formatMoney(currency?: string | null, amount?: string | number | null) {
  if (amount == null || amount === '') return 'Not available';
  const value = typeof amount === 'number' ? amount : Number(amount);
  if (!Number.isFinite(value)) return 'Not available';
  const code = (currency || '').trim().toUpperCase();
  const hasMinor = Math.round(Math.abs(value) * 100) % 100 !== 0;
  const options = {
    minimumFractionDigits: hasMinor ? 2 : 0,
    maximumFractionDigits: hasMinor ? 2 : 0,
  };
  if (!/^[A-Z]{3}$/.test(code)) {
    return new Intl.NumberFormat('en-IN', options).format(value);
  }
  try {
    return new Intl.NumberFormat(code === 'INR' ? 'en-IN' : 'en-US', {
      ...options,
      style: 'currency',
      currency: code,
      currencyDisplay: 'symbol',
    }).format(value);
  } catch {
    return `${code} ${new Intl.NumberFormat('en-US', options).format(value)}`;
  }
}

export function friendlyStatus(status?: string | null) {
  const raw = status?.trim();
  if (!raw) return 'Not specified';
  return raw
    .split('_')
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
    .join(' ');
}

export function warrantyRemainingLabel(days?: number | null) {
  if (days == null || days < 0) return null;
  if (days === 0) return 'Expires today';
  return days === 1 ? '1 day remaining' : `${days} days remaining`;
}

export function addMonths(isoDate: string, months: number) {
  const [year, month, day] = isoDate.split('-').map(Number);
  if (!year || !month || !day) return '';
  const cursor = new Date(Date.UTC(year, month - 1 + months, 1));
  const lastDay = new Date(Date.UTC(cursor.getUTCFullYear(), cursor.getUTCMonth() + 1, 0)).getUTCDate();
  cursor.setUTCDate(Math.min(day, lastDay));
  return cursor.toISOString().slice(0, 10);
}

export function formatFileSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function fileFormatLabel(name: string, contentType?: string | null) {
  const ext = name.includes('.') ? name.split('.').pop()?.toUpperCase() : '';
  if (contentType === 'application/pdf' || ext === 'PDF') return 'PDF';
  if (contentType === 'image/jpeg' || ext === 'JPG' || ext === 'JPEG') return 'JPG';
  if (contentType === 'image/png' || ext === 'PNG') return 'PNG';
  if (contentType === 'image/webp' || ext === 'WEBP') return 'WEBP';
  return ext || 'FILE';
}

export function isPdfAttachment(name: string, contentType?: string | null) {
  return fileFormatLabel(name, contentType) === 'PDF';
}

export function isOtherAssetType(type: { code?: string | null; name?: string | null }) {
  return type.code?.toUpperCase() === 'OTHER' || type.name?.trim().toLowerCase() === 'other';
}

export function isLaptopOrDesktopType(code?: string | null) {
  const normalized = code?.trim().toUpperCase();
  return normalized === 'LAPTOP' || normalized === 'DESKTOP';
}

export function assetSelectLabel(a: {
  asset_code: string;
  asset_type_name?: string | null;
  brand: string;
  model: string;
}) {
  const type = formatAssetTypeName(a.asset_type_name);
  const detail = `${a.asset_code} — ${a.brand} ${a.model}`.replace(/\s+/g, ' ').trim();
  return type ? `${type} · ${detail}` : detail;
}

/** Asset conditions, in the order the API accepts them. */
export const ASSET_CONDITIONS = ['New', 'Refurbished', 'Fair', 'Damaged', 'Beyond Repair', 'Obsolete'] as const;

/** Same rules the server applies to every new password. */
export const PASSWORD_RULES = 'At least 8 characters, with at least one letter and one number.';

/** Why a new password would be refused, checked before sending; the server checks again. */
export function passwordProblem(password: string): string | null {
  if (password.length < 8) return 'Password must be at least 8 characters.';
  if (!/[A-Za-z]/.test(password) || !/\d/.test(password)) {
    return 'Password must contain at least one letter and one number.';
  }
  return null;
}

/** Short relative time for “Last seen 2 min ago”. */
export function formatRelativeTime(value?: string | Date | null, now = new Date()): string {
  if (!value) return '—';
  const when = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(when.getTime())) return '—';
  const seconds = Math.round((now.getTime() - when.getTime()) / 1000);
  if (seconds < 45) return 'just now';
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} hr${hours === 1 ? '' : 's'} ago`;
  const days = Math.round(hours / 24);
  if (days < 14) return `${days} day${days === 1 ? '' : 's'} ago`;
  return formatDisplayDateTime(when.toISOString());
}
