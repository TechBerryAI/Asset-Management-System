const SOURCE_LABELS: Record<string, string> = {
  web: 'Web',
  system: 'System',
  tasqberry: 'TasQBerry',
  email: 'Email',
  legacy: 'Earlier history',
};

export function sourceLabel(source: string) {
  return SOURCE_LABELS[source] ?? source;
}

const SECRET_KEY = /pass(?:word|wd)?|secret|token|api[_-]?key|authorization/i;

export function auditValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (typeof value === 'object') {
    if (Array.isArray(value)) return value.map(auditValue).join(', ');
    return Object.entries(value as Record<string, unknown>)
      .map(([k, v]) => `${k.replaceAll('_', ' ')}: ${auditValue(v)}`)
      .join(', ');
  }
  return String(value);
}

export function detailEntries(details: Record<string, unknown> | null | undefined): [string, string][] {
  if (!details) return [];
  return Object.entries(details).map(([key, value]) => [
    key.replaceAll('_', ' '),
    SECRET_KEY.test(key) ? '[hidden]' : auditValue(value),
  ]);
}
