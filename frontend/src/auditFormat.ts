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
