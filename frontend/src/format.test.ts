import { describe, expect, it } from 'vitest';
import {
  addMonths,
  assetSelectLabel,
  assignedAssetTypeName,
  fileFormatLabel,
  formatAssetTypeName,
  formatBrandModel,
  formatFileSize,
  formatMoney,
  isLaptopOrDesktopType,
  isOtherAssetType,
  isPdfAttachment,
  typeNameFromAssetCode,
  displayDateToIso,
  formatDisplayDate,
  formatDisplayDateTime,
  formatInr,
  formatSnapshotDate,
  maskDateInput,
  friendlyStatus,
  warrantyPeriodLabel,
  warrantyRemainingLabel,
} from './format';

describe('formatAssetTypeName', () => {
  it('returns an empty string for missing input', () => {
    expect(formatAssetTypeName(undefined)).toBe('');
    expect(formatAssetTypeName(null)).toBe('');
    expect(formatAssetTypeName('')).toBe('');
  });

  it('title-cases plain words', () => {
    expect(formatAssetTypeName('desktop')).toBe('Desktop');
    expect(formatAssetTypeName('HARD DISK')).toBe('Hard Disk');
  });

  it('keeps known acronyms fully uppercase', () => {
    expect(formatAssetTypeName('cpu')).toBe('CPU');
    expect(formatAssetTypeName('hdmi cable')).toBe('HDMI Cable');
    expect(formatAssetTypeName('ddr4 ram')).toBe('DDR4 RAM');
  });

  it('keeps PoE in mixed case', () => {
    expect(formatAssetTypeName('PoE Switch')).toBe('PoE Switch');
    expect(formatAssetTypeName('POE Switch')).toBe('PoE Switch');
    expect(formatAssetTypeName('poe switch')).toBe('PoE Switch');
  });

  it('leaves plain numbers untouched', () => {
    expect(formatAssetTypeName('cartridges 2 pack')).toBe('Cartridges 2 Pack');
  });

  it('uppercases a trailing v after a number (voltage-style tokens)', () => {
    expect(formatAssetTypeName('12v adapter')).toBe('12V Adapter');
  });

  it('preserves separators like slashes and hyphens, formatting each side', () => {
    expect(formatAssetTypeName('d-link cable')).toBe('D-Link Cable');
    expect(formatAssetTypeName('lg/rtx 4090')).toBe('LG/RTX 4090');
  });
});

describe('typeNameFromAssetCode', () => {
  it('extracts and formats the type segment from a standard asset code', () => {
    expect(typeNameFromAssetCode('AST-CPU-00001')).toBe('CPU');
    expect(typeNameFromAssetCode('AST-DESKTOP-00002')).toBe('Desktop');
  });

  it('returns an empty string when the code does not match the pattern', () => {
    expect(typeNameFromAssetCode('not-a-code')).toBe('');
    expect(typeNameFromAssetCode(undefined)).toBe('');
    expect(typeNameFromAssetCode(null)).toBe('');
  });
});

describe('assignedAssetTypeName', () => {
  it('prefers the explicit asset_type_name when present', () => {
    expect(
      assignedAssetTypeName({ asset_type_name: 'laptop', asset_code: 'AST-DESKTOP-00001' }),
    ).toBe('Laptop');
  });

  it('falls back to deriving the type from the asset code', () => {
    expect(assignedAssetTypeName({ asset_type_name: null, asset_code: 'AST-CPU-00001' })).toBe(
      'CPU',
    );
  });

  it('falls back to an em dash when nothing is available', () => {
    expect(assignedAssetTypeName({ asset_type_name: null, asset_code: null })).toBe('—');
  });
});

describe('formatBrandModel', () => {
  it('joins brand and model with formatting applied to each', () => {
    expect(formatBrandModel('dell', 'latitude 5410')).toBe('Dell Latitude 5410');
  });

  it('omits missing parts instead of leaving stray whitespace', () => {
    expect(formatBrandModel('dell', undefined)).toBe('Dell');
    expect(formatBrandModel(undefined, 'latitude')).toBe('Latitude');
    expect(formatBrandModel(undefined, undefined)).toBe('');
  });

  it('collapses repeated whitespace', () => {
    expect(formatBrandModel('dell  ', '  latitude')).toBe('Dell Latitude');
  });

  it('drops placeholder brand or model text instead of repeating it', () => {
    expect(formatBrandModel('Not recorded', 'AC 5V')).toBe('AC 5V');
    expect(formatBrandModel('Not recorded', 'Not recorded')).toBe('Not recorded');
    expect(formatBrandModel('Camera', 'Not recorded')).toBe('Camera');
  });
});

describe('warrantyPeriodLabel', () => {
  it('returns "No warranty" for falsy input', () => {
    expect(warrantyPeriodLabel(undefined)).toBe('No warranty');
    expect(warrantyPeriodLabel(null)).toBe('No warranty');
    expect(warrantyPeriodLabel(0)).toBe('No warranty');
  });

  it('maps known month counts to their friendly label', () => {
    expect(warrantyPeriodLabel(12)).toBe('1 year');
    expect(warrantyPeriodLabel(24)).toBe('2 years');
  });

  it('falls back to a generic "N months" label for unknown durations', () => {
    expect(warrantyPeriodLabel(18)).toBe('18 months');
  });
});

describe('formatDisplayDate', () => {
  it('uses day/month/year', () => {
    expect(formatDisplayDate('2025-04-10')).toBe('10/04/2025');
    expect(formatDisplayDate('2025-04-10T15:04:05')).toBe('10/04/2025');
    expect(formatDisplayDate(null)).toBe('—');
    expect(formatDisplayDate('2025-02-31')).toBe('—');
  });

  it('formats a timestamp as date plus hours, minutes, and seconds', () => {
    expect(formatDisplayDateTime('2025-04-10T15:04:05')).toBe('10/04/2025 15:04:05');
    expect(formatDisplayDateTime('2025-04-10')).toBe('10/04/2025');
  });

  it('converts typed day-first dates back to the stored form', () => {
    expect(maskDateInput('10042025')).toBe('10/04/2025');
    expect(displayDateToIso('10/04/2025')).toBe('2025-04-10');
    expect(displayDateToIso('31/02/2025')).toBe('');
    expect(displayDateToIso('10/04')).toBe('');
  });
});

describe('formatSnapshotDate', () => {
  it('formats an ISO date as dd/mm/yyyy', () => {
    expect(formatSnapshotDate('2025-04-10')).toBe('10/04/2025');
  });

  it('returns Not available for missing or invalid dates', () => {
    expect(formatSnapshotDate(null)).toBe('Not available');
    expect(formatSnapshotDate('')).toBe('Not available');
    expect(formatSnapshotDate('not-a-date')).toBe('Not available');
    expect(formatSnapshotDate('2025-02-31')).toBe('Not available');
  });
});

describe('formatInr', () => {
  it('formats whole rupee amounts with Indian grouping', () => {
    expect(formatInr(80000)).toBe('₹80,000');
    expect(formatInr('18500.00')).toBe('₹18,500');
    expect(formatInr(0)).toBe('₹0');
  });

  it('keeps paise when the amount is not a whole rupee', () => {
    expect(formatInr('72000.50')).toBe('₹72,000.50');
  });

  it('returns Not available when the amount is unknown', () => {
    expect(formatInr(null)).toBe('Not available');
    expect(formatInr(undefined)).toBe('Not available');
    expect(formatInr('')).toBe('Not available');
    expect(formatInr('abc')).toBe('Not available');
  });
});

describe('friendlyStatus', () => {
  it('turns asset status enums into readable labels', () => {
    expect(friendlyStatus('UNDER_REPAIR')).toBe('Under Repair');
    expect(friendlyStatus('ASSIGNED')).toBe('Assigned');
    expect(friendlyStatus('DUMPED')).toBe('Dumped');
  });

  it('returns Not specified when status is missing', () => {
    expect(friendlyStatus(null)).toBe('Not specified');
    expect(friendlyStatus('  ')).toBe('Not specified');
  });
});

describe('warrantyRemainingLabel', () => {
  it('describes remaining days', () => {
    expect(warrantyRemainingLabel(560)).toBe('560 days remaining');
    expect(warrantyRemainingLabel(1)).toBe('1 day remaining');
    expect(warrantyRemainingLabel(0)).toBe('Expires today');
  });

  it('hides a remaining line when warranty is missing or already expired', () => {
    expect(warrantyRemainingLabel(null)).toBeNull();
    expect(warrantyRemainingLabel(undefined)).toBeNull();
    expect(warrantyRemainingLabel(-3)).toBeNull();
  });
});

describe('addMonths', () => {
  it('adds whole months within the same year', () => {
    expect(addMonths('2026-01-15', 2)).toBe('2026-03-15');
  });

  it('rolls over into the next year', () => {
    expect(addMonths('2026-11-01', 3)).toBe('2027-02-01');
  });

  it('clamps to the last valid day of a shorter target month', () => {
    // Jan 31 + 1 month -> February only has 28 days in 2026 (not a leap year)
    expect(addMonths('2026-01-31', 1)).toBe('2026-02-28');
  });

  it('returns an empty string for an unparsable date', () => {
    expect(addMonths('not-a-date', 3)).toBe('');
  });
});

describe('formatFileSize', () => {
  it('formats bytes under 1KB as bytes', () => {
    expect(formatFileSize(512)).toBe('512 B');
  });

  it('formats kilobytes with one decimal place', () => {
    expect(formatFileSize(1536)).toBe('1.5 KB');
  });

  it('formats megabytes with one decimal place', () => {
    expect(formatFileSize(2 * 1024 * 1024)).toBe('2.0 MB');
  });
});

describe('fileFormatLabel / isPdfAttachment', () => {
  it('identifies PDFs by content type first', () => {
    expect(fileFormatLabel('bill', 'application/pdf')).toBe('PDF');
    expect(isPdfAttachment('bill', 'application/pdf')).toBe(true);
  });

  it('falls back to the file extension when content type is missing', () => {
    expect(fileFormatLabel('bill.pdf')).toBe('PDF');
    expect(fileFormatLabel('photo.PNG')).toBe('PNG');
    expect(fileFormatLabel('scan.jpeg')).toBe('JPG');
  });

  it('falls back to the raw extension for an unrecognized format', () => {
    expect(fileFormatLabel('archive.zip')).toBe('ZIP');
  });

  it('falls back to FILE when there is no extension at all', () => {
    expect(fileFormatLabel('archive')).toBe('FILE');
  });
});

describe('isLaptopOrDesktopType', () => {
  it('matches laptop and desktop codes only', () => {
    expect(isLaptopOrDesktopType('laptop')).toBe(true);
    expect(isLaptopOrDesktopType('DESKTOP')).toBe(true);
    expect(isLaptopOrDesktopType('CPU')).toBe(false);
    expect(isLaptopOrDesktopType(null)).toBe(false);
  });
});

describe('isOtherAssetType', () => {
  it('matches by code regardless of case', () => {
    expect(isOtherAssetType({ code: 'other' })).toBe(true);
    expect(isOtherAssetType({ code: 'OTHER' })).toBe(true);
  });

  it('matches by name when code does not match', () => {
    expect(isOtherAssetType({ code: 'MISC', name: ' Other ' })).toBe(true);
  });

  it('returns false for a regular type', () => {
    expect(isOtherAssetType({ code: 'CPU', name: 'CPU' })).toBe(false);
  });
});

describe('assetSelectLabel', () => {
  it('builds a label with the formatted type prefix', () => {
    expect(
      assetSelectLabel({
        asset_code: 'AST-LAPTOP-00001',
        asset_type_name: 'laptop',
        brand: 'dell',
        model: 'latitude 5410',
      }),
    ).toBe('Laptop · AST-LAPTOP-00001 — dell latitude 5410');
  });

  it('omits the type prefix when there is no type name', () => {
    expect(
      assetSelectLabel({
        asset_code: 'AST-0001',
        asset_type_name: null,
        brand: 'Dell',
        model: 'X1',
      }),
    ).toBe('AST-0001 — Dell X1');
  });
});

describe('passwordProblem', () => {
  it('matches the server rules for new passwords', async () => {
    const { passwordProblem } = await import('./format');
    expect(passwordProblem('short1')).toMatch(/at least 8/);
    expect(passwordProblem('onlyletters')).toMatch(/letter and one number/);
    expect(passwordProblem('12345678901')).toMatch(/letter and one number/);
    expect(passwordProblem('Laptop2026')).toBeNull();
  });

  it('formats money in its own currency and keeps formatInr for rupees', () => {
    expect(formatMoney('USD', '1200.00')).toBe('$1,200');
    expect(formatMoney('INR', 5000)).toBe('₹5,000');
    expect(formatMoney('EUR', '9.5')).toContain('9.50');
    expect(formatMoney('USD', null)).toBe('Not available');
    expect(formatMoney('USD', '')).toBe('Not available');
  });
});
