export type WorkDevice = 'PERSONAL' | 'CLIENT' | 'COMPANY';

export const WORK_DEVICE_OPTIONS: { value: WorkDevice; label: string }[] = [
  { value: 'COMPANY', label: 'Company asset' },
  { value: 'PERSONAL', label: 'Using personal asset' },
  { value: 'CLIENT', label: 'Given by client company' },
];

export function workDeviceLabel(value?: string | null): string {
  if (value === 'PERSONAL') return 'Personal laptop';
  if (value === 'CLIENT') return 'Given by client company';
  if (value === 'COMPANY') return 'Company asset';
  return '—';
}
