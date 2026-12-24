import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import { api, downloadFile, fetchAuthorizedBlob, triggerBlobDownload } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import {
  addMonths,
  formatAssetTypeName,
  formatDisplayDate,
  isLaptopOrDesktopType,
  WARRANTY_PERIODS,
} from '../format';
import DateField from '../components/DateField';
import AttachmentDropzone, {
  AttachmentPreview,
  type AttachmentCardItem,
  type PreviewState,
} from '../components/AttachmentDropzone';
import PageHeader from '../components/PageHeader';
import SearchableSelect from '../components/SearchableSelect';
import type { AssetAttachment, AssetDetail, AssetSpec, AssetType, AttachmentKind, Vendor } from '../types';
import { sensitiveEdits } from '../assetEdits';
import ConfirmDialog from '../components/ConfirmDialog';
import BillAutofill, { type BillField, type BillResult } from '../components/BillAutofill';
import { useNotice } from '../notice/NoticeContext';

const MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024;
const ALLOWED_ATTACHMENT_TYPES = new Set(['application/pdf', 'image/jpeg', 'image/png', 'image/webp']);
const ALLOWED_ATTACHMENT_EXT = new Set(['.pdf', '.jpg', '.jpeg', '.png', '.webp']);

type SpecField = {
  key: string;
  label: string;
  placeholder?: string;
  options?: string[];
};

type SpecSection = {
  heading: string;
  fields: SpecField[];
};

type TypeProfile = {
  heading: string;
  brandLabel: string;
  modelLabel: string;
  serialLabel: string;
  help?: string;
  specs: SpecField[];
  sections?: SpecSection[];
};

const SPEC_COLUMNS = new Set([
  'processor',
  'generation',
  'ram',
  'ram_type',
  'storage',
  'storage_type',
  'gpu',
  'gpu_memory',
  'operating_system',
  'screen_size',
  'resolution',
  'panel_type',
  'ports',
  'connection_type',
  'storage_capacity',
  'interface',
  'cable_type',
  'length',
  'connector',
]);

const NOT_APPLICABLE = 'Not Applicable';

const ENTER_MANUALLY = '__enter_manually__';

const PROCESSOR_OPTIONS = [
  'Intel Core i3',
  'Intel Core i5',
  'Intel Core i7',
  'Intel Core i9',
  'AMD Ryzen 3',
  'AMD Ryzen 5',
  'AMD Ryzen 7',
  'AMD Ryzen 9',
  'Apple M1',
  'Apple M2',
  'Apple M3',
];

const GENERATION_OPTIONS = [
  '8th Gen',
  '9th Gen',
  '10th Gen',
  '11th Gen',
  '12th Gen',
  '13th Gen',
  '14th Gen',
  'Ryzen 5000',
  'Ryzen 7000',
  'Ryzen 8000',
];

const RAM_SIZE_OPTIONS = ['4 GB', '8 GB', '16 GB', '32 GB', '64 GB'];
const RAM_TYPE_OPTIONS = ['DDR3', 'DDR4', 'DDR5'];
const STORAGE_SIZE_OPTIONS = ['128 GB', '256 GB', '512 GB', '1 TB', '2 TB'];
const STORAGE_TYPE_OPTIONS = ['SSD', 'HDD', 'NVMe'];
const GPU_OPTIONS = ['Integrated', 'Intel Iris Xe', 'NVIDIA GeForce GTX', 'NVIDIA GeForce RTX', 'AMD Radeon'];
const GPU_MEMORY_OPTIONS = ['Shared', '2 GB', '4 GB', '6 GB', '8 GB', '12 GB', '16 GB'];
const OS_OPTIONS = ['Windows 10', 'Windows 10 Pro', 'Windows 11', 'Windows 11 Pro', 'Ubuntu', 'macOS'];
const LAPTOP_SCREEN_OPTIONS = ['13 inch', '14 inch', '15.6 inch', '16 inch', '17 inch'];
const PHONE_SCREEN_OPTIONS = ['5.5 inch', '6.1 inch', '6.5 inch', '6.7 inch', '6.8 inch'];
const PHONE_RAM_OPTIONS = ['4 GB', '6 GB', '8 GB', '12 GB'];
const PHONE_OS_OPTIONS = ['Android', 'iOS'];
const PHONE_NETWORK_OPTIONS = ['4G', '5G', '4G + Wi-Fi', '5G + Wi-Fi'];
const DESKTOP_SCREEN_OPTIONS = ['19 inch', '21.5 inch', '22 inch', '24 inch', '27 inch', '32 inch'];
const TV_SCREEN_OPTIONS = ['32 inch', '43 inch', '50 inch', '55 inch', '65 inch', '75 inch'];
const SERVER_RAM_OPTIONS = ['16 GB', '32 GB', '64 GB', '128 GB', '256 GB'];
const SERVER_OS_OPTIONS = ['Windows Server 2019', 'Windows Server 2022', 'Ubuntu Server', 'VMware ESXi'];
const RESOLUTION_OPTIONS = ['1366x768', '1920x1080', '2560x1440', '3840x2160'];
const PANEL_OPTIONS = ['IPS', 'VA', 'TN', 'OLED'];
const CONNECTION_OPTIONS = ['Wired', 'Wireless', 'Bluetooth'];
const ADAPTER_WATTAGE_OPTIONS = ['45W', '65W', '90W', '100W', '120W', '135W', '180W'];
const ADAPTER_CONNECTOR_OPTIONS = ['USB-C', 'Barrel 4.5 mm', 'Barrel 7.4 mm', 'MagSafe'];
const SCREEN_BRAND_OPTIONS = ['Dell', 'HP', 'Lenovo', 'Samsung', 'LG', 'Acer', 'ASUS'];
const PERIPHERAL_BRAND_OPTIONS = ['Dell', 'HP', 'Lenovo', 'Logitech', 'Microsoft'];

const computerSpecs: SpecField[] = [
  { key: 'processor', label: 'Processor', options: PROCESSOR_OPTIONS },
  { key: 'generation', label: 'Generation', options: GENERATION_OPTIONS },
  { key: 'ram', label: 'RAM', options: RAM_SIZE_OPTIONS },
  { key: 'ram_type', label: 'RAM type', options: RAM_TYPE_OPTIONS },
  { key: 'storage', label: 'Storage', options: STORAGE_SIZE_OPTIONS },
  { key: 'storage_type', label: 'Storage type', options: STORAGE_TYPE_OPTIONS },
  { key: 'gpu', label: 'GPU', options: GPU_OPTIONS },
  { key: 'gpu_memory', label: 'GPU memory', options: GPU_MEMORY_OPTIONS },
  { key: 'operating_system', label: 'Operating system', options: OS_OPTIONS },
];

export function profileFor(code: string | undefined): TypeProfile {
  const computer: TypeProfile = {
    heading: 'Computer specifications',
    brandLabel: 'Brand',
    modelLabel: 'Model',
    serialLabel: 'Serial number',
    specs: computerSpecs,
  };

  switch (code) {
    case 'CPU':
      return computer;
    case 'LAPTOP':
      return {
        heading: 'Laptop specifications',
        brandLabel: 'Brand',
        modelLabel: 'Model',
        serialLabel: 'Serial number',
        help: 'Register the laptop and its adapter together.',
        specs: [
          ...computerSpecs,
          { key: 'screen_size', label: 'Screen size', options: LAPTOP_SCREEN_OPTIONS },
          { key: 'resolution', label: 'Resolution', options: RESOLUTION_OPTIONS },
        ],
        sections: [
          {
            heading: 'Adapter',
            fields: [
              { key: 'adapter_brand', label: 'Adapter brand', options: SCREEN_BRAND_OPTIONS },
              { key: 'adapter_model', label: 'Adapter model' },
              { key: 'adapter_wattage', label: 'Wattage', options: ADAPTER_WATTAGE_OPTIONS },
              { key: 'adapter_connector', label: 'Connector', options: ADAPTER_CONNECTOR_OPTIONS },
            ],
          },
        ],
      };
    case 'DESKTOP':
      return {
        heading: 'Desktop kit',
        brandLabel: 'Brand',
        modelLabel: 'Model',
        serialLabel: 'Serial number',
        help: 'A desktop kit includes screen, CPU, keyboard, and mouse.',
        specs: [],
        sections: [
          {
            heading: 'CPU',
            fields: computerSpecs,
          },
          {
            heading: 'Screen',
            fields: [
              { key: 'screen_brand', label: 'Screen brand', options: SCREEN_BRAND_OPTIONS },
              { key: 'screen_model', label: 'Screen model' },
              { key: 'screen_size', label: 'Screen size', options: DESKTOP_SCREEN_OPTIONS },
              { key: 'resolution', label: 'Resolution', options: RESOLUTION_OPTIONS },
              { key: 'panel_type', label: 'Panel type', options: PANEL_OPTIONS },
            ],
          },
          {
            heading: 'Keyboard',
            fields: [
              { key: 'keyboard_brand', label: 'Keyboard brand', options: PERIPHERAL_BRAND_OPTIONS },
              { key: 'keyboard_model', label: 'Keyboard model' },
              {
                key: 'keyboard_connection',
                label: 'Connection',
                options: CONNECTION_OPTIONS,
              },
            ],
          },
          {
            heading: 'Mouse',
            fields: [
              { key: 'mouse_brand', label: 'Mouse brand', options: PERIPHERAL_BRAND_OPTIONS },
              { key: 'mouse_model', label: 'Mouse model' },
              {
                key: 'mouse_connection',
                label: 'Connection',
                options: CONNECTION_OPTIONS,
              },
            ],
          },
        ],
      };
    case 'MONITOR':
      return {
        heading: 'Monitor specifications',
        brandLabel: 'Brand',
        modelLabel: 'Model',
        serialLabel: 'Serial number',
        specs: [
          { key: 'screen_size', label: 'Screen size', options: DESKTOP_SCREEN_OPTIONS },
          { key: 'resolution', label: 'Resolution', options: RESOLUTION_OPTIONS },
          { key: 'panel_type', label: 'Panel type', options: PANEL_OPTIONS },
          { key: 'ports', label: 'Ports', options: ['HDMI', 'DisplayPort', 'HDMI + DP', 'HDMI + VGA', 'Multiple'] },
        ],
      };
    case 'KEYBD':
    case 'MOUSE':
      return {
        heading: 'Peripheral specifications',
        brandLabel: 'Brand',
        modelLabel: 'Model',
        serialLabel: 'Serial number',
        specs: [
          {
            key: 'connection_type',
            label: 'Connection type',
            options: ['Wired', 'Wireless', 'Bluetooth'],
          },
        ],
      };
    case 'SSD':
    case 'HDD':
      return {
        heading: 'Storage specifications',
        brandLabel: 'Brand',
        modelLabel: 'Model',
        serialLabel: 'Serial number',
        specs: [
          { key: 'storage_capacity', label: 'Capacity', options: STORAGE_SIZE_OPTIONS },
          { key: 'storage_type', label: 'Type', options: STORAGE_TYPE_OPTIONS },
          { key: 'interface', label: 'Interface', options: ['SATA', 'NVMe', 'USB', 'PCIe'] },
        ],
      };
    case 'RAM':
      return {
        heading: 'RAM specifications',
        brandLabel: 'Brand',
        modelLabel: 'Model',
        serialLabel: 'Serial number',
        specs: [
          { key: 'storage_capacity', label: 'Capacity', options: RAM_SIZE_OPTIONS },
          { key: 'ram_type', label: 'RAM type', options: RAM_TYPE_OPTIONS },
          { key: 'interface', label: 'Interface', options: ['DIMM', 'SODIMM'] },
        ],
      };
    case 'PWRCABLE':
    case 'HDMITV':
    case 'R45':
    case 'DLINKCAT':
    case 'NETCABLE':
    case 'VGA':
      return {
        heading: 'Cable specifications',
        brandLabel: 'Brand',
        modelLabel: 'Model / variant',
        serialLabel: 'Serial / batch number',
        specs: [
          { key: 'cable_type', label: 'Cable type' },
          { key: 'length', label: 'Length', placeholder: 'e.g. 1.5 m' },
          { key: 'connector', label: 'Connector' },
        ],
      };
    case 'ROUTER':
    case 'WIFIUSB':
    case 'TPLINKADP':
    case 'DLINKPP':
      return {
        heading: 'Network specifications',
        brandLabel: 'Brand',
        modelLabel: 'Model',
        serialLabel: 'Serial number',
        specs: [
          { key: 'ports', label: 'Ports' },
          { key: 'interface', label: 'Interface' },
          {
            key: 'connection_type',
            label: 'Connection type',
            options: ['Wired', 'Wireless', 'Both'],
          },
        ],
      };
    case 'CHARGE':
    case 'ADAPTER':
    case 'PSU':
    case 'PSUGEN':
    case 'PS2PIN':
    case 'PS3PIN':
      return {
        heading: 'Power specifications',
        brandLabel: 'Brand',
        modelLabel: 'Model',
        serialLabel: 'Serial number',
        specs: [
          { key: 'connector', label: 'Connector / pin type' },
          { key: 'length', label: 'Cable length' },
        ],
      };
    case 'MOBILE':
      return {
        heading: 'Mobile phone specifications',
        brandLabel: 'Brand',
        modelLabel: 'Model',
        serialLabel: 'IMEI / serial number',
        help: 'Use the IMEI as the serial number when the phone has one.',
        specs: [
          { key: 'operating_system', label: 'Operating system', options: PHONE_OS_OPTIONS },
          { key: 'storage', label: 'Storage', options: STORAGE_SIZE_OPTIONS },
          { key: 'ram', label: 'RAM', options: PHONE_RAM_OPTIONS },
          { key: 'screen_size', label: 'Screen size', options: PHONE_SCREEN_OPTIONS },
          { key: 'connection_type', label: 'Network', options: PHONE_NETWORK_OPTIONS },
        ],
      };
    case 'TEL':
      return {
        heading: 'Telephone specifications',
        brandLabel: 'Brand',
        modelLabel: 'Model',
        serialLabel: 'Serial number',
        specs: [
          {
            key: 'connection_type',
            label: 'Phone type',
            options: ['Landline', 'Cordless', 'VoIP', 'IP phone'],
          },
          { key: 'interface', label: 'Line type', options: ['Analog', 'Digital', 'SIP', 'DECT'] },
          { key: 'ports', label: 'Lines', options: ['1 line', '2 lines', '4 lines'] },
        ],
      };
    case 'CAMERA':
      return {
        heading: 'Camera specifications',
        brandLabel: 'Brand',
        modelLabel: 'Model',
        serialLabel: 'Serial number',
        specs: [
          {
            key: 'camera_type',
            label: 'Camera type',
            options: ['DSLR', 'Mirrorless', 'Webcam', 'CCTV', 'IP camera', 'Action'],
          },
          { key: 'resolution', label: 'Resolution', options: ['720p', '1080p', '2K', '4K', '8MP', '12MP'] },
          {
            key: 'connection_type',
            label: 'Connection',
            options: ['USB', 'Wi-Fi', 'PoE', 'Wired', 'Wireless'],
          },
          { key: 'storage_type', label: 'Storage', options: ['SD card', 'Internal', 'NVR', 'None'] },
        ],
      };
    case 'TV':
      return {
        heading: 'TV specifications',
        brandLabel: 'Brand',
        modelLabel: 'Model',
        serialLabel: 'Serial number',
        specs: [
          { key: 'screen_size', label: 'Screen size', options: TV_SCREEN_OPTIONS },
          { key: 'resolution', label: 'Resolution', options: ['1366x768', '1920x1080', '3840x2160', '4K'] },
          { key: 'panel_type', label: 'Panel type', options: ['LED', 'QLED', 'OLED', 'LCD'] },
          {
            key: 'smart_platform',
            label: 'Smart platform',
            options: ['Android TV', 'Google TV', 'webOS', 'Tizen', 'Non-smart'],
          },
        ],
      };
    case 'SERVER':
      return {
        heading: 'Server specifications',
        brandLabel: 'Brand',
        modelLabel: 'Model',
        serialLabel: 'Service tag / serial number',
        specs: [
          { key: 'processor', label: 'Processor', options: PROCESSOR_OPTIONS },
          { key: 'generation', label: 'Generation', options: GENERATION_OPTIONS },
          { key: 'ram', label: 'RAM', options: SERVER_RAM_OPTIONS },
          { key: 'ram_type', label: 'RAM type', options: RAM_TYPE_OPTIONS },
          { key: 'storage', label: 'Storage', options: ['512 GB', '1 TB', '2 TB', '4 TB', '8 TB'] },
          { key: 'storage_type', label: 'Storage type', options: ['SSD', 'HDD', 'NVMe', 'RAID'] },
          { key: 'operating_system', label: 'Operating system', options: SERVER_OS_OPTIONS },
          {
            key: 'form_factor',
            label: 'Form factor',
            options: ['Rack 1U', 'Rack 2U', 'Rack 4U', 'Tower'],
          },
        ],
      };
    case 'PRINTER':
      return {
        heading: 'Printer specifications',
        brandLabel: 'Brand',
        modelLabel: 'Model',
        serialLabel: 'Serial number',
        specs: [
          {
            key: 'print_type',
            label: 'Printer type',
            options: ['Laser', 'Inkjet', 'Thermal', 'Multifunction'],
          },
          { key: 'color_mode', label: 'Color', options: ['Color', 'Monochrome'] },
          { key: 'paper_size', label: 'Paper size', options: ['A4', 'A3', 'A4 / A3', 'Legal'] },
          {
            key: 'connection_type',
            label: 'Connection',
            options: ['USB', 'Ethernet', 'Wi-Fi', 'USB + Wi-Fi', 'USB + Ethernet'],
          },
        ],
      };
    case 'JIOBOX':
    case 'TVFITBOX':
    case 'SPKTV':
    case 'BLUESPK':
      return {
        heading: 'Device specifications',
        brandLabel: 'Brand',
        modelLabel: 'Model',
        serialLabel: 'Serial number',
        specs: [
          { key: 'ports', label: 'Ports' },
          {
            key: 'connection_type',
            label: 'Connection type',
            options: ['Wired', 'Wireless', 'Bluetooth'],
          },
        ],
      };
    case 'WIN10PRO':
    case 'MSOFFPP':
      return {
        heading: 'License details',
        brandLabel: 'Publisher',
        modelLabel: 'Edition',
        serialLabel: 'License key',
        specs: [],
      };
    case 'OTHER':
      return {
        heading: 'Other details',
        brandLabel: 'Brand',
        modelLabel: 'Model',
        serialLabel: 'Serial number',
        specs: [],
      };
    default:
      return {
        heading: 'Specifications',
        brandLabel: 'Brand',
        modelLabel: 'Model',
        serialLabel: 'Serial number',
        specs: [],
      };
  }
}

function specsFromAsset(asset: AssetDetail): Record<string, string> {
  const next: Record<string, string> = {};
  const spec = asset.specifications;
  if (!spec) return next;
  for (const key of SPEC_COLUMNS) {
    const value = spec[key as keyof AssetSpec];
    if (typeof value === 'string' && value.trim()) next[key] = value;
  }
  for (const [key, value] of Object.entries(spec.other_details || {})) {
    if (value != null && String(value).trim()) next[key] = String(value);
  }
  return next;
}

function isListedSpec(value: string, options: string[]) {
  return !value || value === NOT_APPLICABLE || options.includes(value);
}

function SpecInput({
  field,
  specs,
  setSpecs,
  filled = false,
}: {
  filled?: boolean;
  field: SpecField;
  specs: Record<string, string>;
  setSpecs: (next: Record<string, string>) => void;
}) {
  const value = specs[field.key] || '';
  const [forcedManual, setForcedManual] = useState(false);
  const setValue = (next: string) => setSpecs({ ...specs, [field.key]: next });

  if (!field.options) {
    return (
      <label className={filled ? 'autofilled' : undefined}>
        {field.label}
        <input value={value} onChange={(e) => setValue(e.target.value)} placeholder={field.placeholder} />
      </label>
    );
  }

  const listed = isListedSpec(value, field.options);
  const manual = forcedManual || Boolean(value && !listed);

  return (
    <label className={filled ? 'autofilled' : undefined}>
      <span className="spec-choice-head">
        {field.label}
        {manual ? (
          <button
            type="button"
            className="spec-choice-back"
            onClick={() => {
              setForcedManual(false);
              setValue('');
            }}
          >
            Choose from list
          </button>
        ) : null}
      </span>
      {manual ? (
        <input
          value={value}
          onChange={(e) => setValue(e.target.value)}
          placeholder="Type the specification"
          autoFocus={forcedManual}
        />
      ) : (
        <SearchableSelect
          value={listed ? value : ''}
          placeholder="Select"
          options={[
            { value: ENTER_MANUALLY, label: 'Enter manually' },
            ...field.options.map((option) => ({ value: option, label: option })),
            { value: NOT_APPLICABLE, label: NOT_APPLICABLE },
          ]}
          onChange={(next) => {
            if (next === ENTER_MANUALLY) {
              setForcedManual(true);
              setValue('');
              return;
            }
            setForcedManual(false);
            setValue(next);
          }}
        />
      )}
    </label>
  );
}

function isAllowedAttachment(file: File) {
  const ext = file.name.includes('.') ? `.${file.name.split('.').pop()?.toLowerCase()}` : '';
  if (file.type && ALLOWED_ATTACHMENT_TYPES.has(file.type)) return true;
  return ALLOWED_ATTACHMENT_EXT.has(ext);
}

export default function AssetForm() {
  const navigate = useNavigate();
  const location = useLocation();
  const { id } = useParams();
  const editingId = id ? Number(id) : null;
  const { canRead } = useAuth();
  const { notify } = useNotice();
  // Fields filled in from an uploaded bill are marked so they get checked.
  const [filled, setFilled] = useState<Set<string>>(new Set());
  const [types, setTypes] = useState<AssetType[]>([]);
  const [vendors, setVendors] = useState<Vendor[]>([]);
  const [existing, setExisting] = useState<AssetDetail | null>(null);
  const [loading, setLoading] = useState(Boolean(editingId));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [customTypeName, setCustomTypeName] = useState('');
  const [notes, setNotes] = useState('');
  const [warrantyMonths, setWarrantyMonths] = useState('');
  const [pendingBills, setPendingBills] = useState<File[]>([]);
  const [pendingCards, setPendingCards] = useState<File[]>([]);
  const [removingId, setRemovingId] = useState<number | null>(null);
  const [pendingRemoval, setPendingRemoval] = useState<AssetAttachment | null>(null);
  const [preview, setPreview] = useState<PreviewState | null>(null);
  const [form, setForm] = useState({
    asset_type_id: '',
    vendor_id: '',
    brand: '',
    model: '',
    serial_number: '',
    purchase_date: '',
    purchase_cost: '',
    received_date: '',
    first_active_date: '',
    in_service_date: '',
    manufacturing_date: '',
    location: '',
    // New assets start as New; an edit loads the asset's own condition.
    condition: 'New',
  });
  const [specs, setSpecs] = useState<Record<string, string>>({});
  // Sensitive edits (cost, purchase date, warranty, worse condition) need a reason first.
  const [reasonPrompt, setReasonPrompt] = useState<string[] | null>(null);
  const [changeReason, setChangeReason] = useState('');

  useEffect(() => {
    const requests: Promise<unknown>[] = [
      api<AssetType[]>('/api/assets/types').then((t) => {
        const normal = t.filter(
          (x) => x.code?.toUpperCase() !== 'OTHER' && x.name?.trim().toLowerCase() !== 'other',
        );
        const other = t.filter(
          (x) => x.code?.toUpperCase() === 'OTHER' || x.name?.trim().toLowerCase() === 'other',
        );
        setTypes([...normal, ...other]);
      }),
    ];
    if (canRead('vendors')) {
      requests.push(api<Vendor[]>('/api/vendors').then(setVendors));
    }
    if (editingId) {
      requests.push(
        api<AssetDetail>(`/api/assets/${editingId}`).then((asset) => {
          if (asset.status === 'DUMPED') {
            throw new Error('Dumped assets cannot be edited');
          }
          setExisting(asset);
          setForm({
            asset_type_id: String(asset.asset_type.id),
            vendor_id: asset.vendor_id ? String(asset.vendor_id) : '',
            brand: asset.brand,
            model: asset.model,
            serial_number: asset.serial_number ?? '',
            purchase_date: asset.purchase_date ? asset.purchase_date.slice(0, 10) : '',
            purchase_cost: asset.purchase_cost != null ? String(asset.purchase_cost) : '',
            received_date: asset.received_date ? asset.received_date.slice(0, 10) : '',
            first_active_date: asset.first_active_date ? asset.first_active_date.slice(0, 10) : '',
            in_service_date: asset.in_service_date ? asset.in_service_date.slice(0, 10) : '',
            manufacturing_date: asset.manufacturing_date ? asset.manufacturing_date.slice(0, 10) : '',
            location: asset.location || '',
            condition: asset.condition || '',
          });
          setNotes(asset.notes || '');
          setWarrantyMonths(asset.warranty_months != null ? String(asset.warranty_months) : '');
          setSpecs(specsFromAsset(asset));
        }),
      );
    }
    Promise.all(requests)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [canRead, editingId]);

  useEffect(() => {
    const uploadError = (location.state as { uploadError?: string } | null)?.uploadError;
    if (!uploadError) return;
    setError(uploadError);
    navigate(location.pathname, { replace: true, state: {} });
  }, [location, navigate]);

  const selectedType = useMemo(
    () => types.find((t) => String(t.id) === form.asset_type_id),
    [types, form.asset_type_id],
  );

  const isOtherType =
    selectedType?.code?.toUpperCase() === 'OTHER' ||
    selectedType?.name?.trim().toLowerCase() === 'other';
  const profile = useMemo(() => profileFor(selectedType?.code), [selectedType]);
  const typeCode = selectedType?.code || existing?.asset_type.code;
  const computerType = isLaptopOrDesktopType(typeCode);
  const serialPending = Boolean(existing) && !existing?.serial_number;

  function onTypeChange(value: string) {
    setForm((current) => ({ ...current, asset_type_id: value }));
    setCustomTypeName('');
    setSpecs({});
  }

  // The form for this type as a bill can carry it: the same labels, in the form's order.
  const billFields = useMemo<BillField[]>(() => {
    const base: BillField[] = [
      { key: 'brand', label: profile.brandLabel, group: 'Basic details', required: true },
      { key: 'model', label: profile.modelLabel, group: 'Basic details', required: true },
      { key: 'serial_number', label: profile.serialLabel, group: 'Basic details', required: true },
      { key: 'purchase_cost', label: 'Purchase cost', group: 'Basic details', hint: 'rate before GST, per unit' },
      { key: 'warranty_months', label: 'Warranty period', group: 'Basic details', hint: 'e.g. 3 Years' },
    ];
    const asFields = (group: string, list: SpecField[]): BillField[] =>
      list.map((f) => ({ key: f.key, label: f.label, group }));
    return [
      ...base,
      ...asFields(profile.heading, profile.specs),
      ...(profile.sections ?? []).flatMap((section) => asFields(section.heading, section.fields)),
    ];
  }, [profile]);

  // A bill was read: fill what it gave, keep everything else, and attach the bill to the asset.
  function applyBill(file: File, result: BillResult) {
    const { fields, specs: billSpecs } = result;
    const next = new Set<string>();
    setForm((current) => {
      const merged = { ...current };
      for (const key of ['vendor_id', 'brand', 'model', 'serial_number', 'purchase_date', 'purchase_cost'] as const) {
        const value = fields[key];
        if (value !== undefined && value !== null && value !== '') {
          merged[key] = String(value);
          next.add(key);
        }
      }
      return merged;
    });
    const months = Number(fields.warranty_months);
    if (months && WARRANTY_PERIODS.some((p) => p.months === months)) {
      setWarrantyMonths(String(months));
      next.add('warranty');
    }
    if (Object.keys(billSpecs).length) {
      setSpecs((current) => ({ ...current, ...billSpecs }));
      for (const key of Object.keys(billSpecs)) next.add(`spec:${key}`);
    }
    setFilled(next);
    setPendingBills((current) =>
      current.some((f) => f.name === file.name && f.size === file.size) ? current : [...current, file],
    );
  }

  function specPayload(clearMissing: boolean) {
    const columns: Record<string, string | null> = {};
    const extra: Record<string, string> = {
      ...((existing?.specifications?.other_details as Record<string, string> | undefined) || {}),
    };
    for (const [key, value] of Object.entries(specs)) {
      const trimmed = value.trim();
      if (SPEC_COLUMNS.has(key)) {
        if (trimmed) columns[key] = trimmed;
        else if (clearMissing) columns[key] = null;
      } else if (trimmed) {
        extra[key] = trimmed;
      } else {
        delete extra[key];
      }
    }
    if (clearMissing) {
      for (const key of SPEC_COLUMNS) {
        if (!(key in columns)) columns[key] = null;
      }
    }
    const hasColumns = Object.values(columns).some((value) => value);
    const hasExtra = Object.keys(extra).length > 0;
    if (!hasColumns && !hasExtra && !clearMissing) return null;
    return {
      ...columns,
      other_details: hasExtra ? extra : null,
    };
  }

  function collectFiles(
    incoming: FileList | null,
    setter: (update: (current: File[]) => File[]) => void,
  ) {
    if (!incoming?.length) return;
    const accepted: File[] = [];
    for (const file of Array.from(incoming)) {
      if (file.size > MAX_ATTACHMENT_BYTES) {
        setError(`${file.name} is larger than 10 MB`);
        continue;
      }
      if (!isAllowedAttachment(file)) {
        setError(`${file.name} must be a PDF, JPG, PNG, or WEBP file`);
        continue;
      }
      accepted.push(file);
    }
    if (accepted.length) setter((current) => [...current, ...accepted]);
  }

  async function uploadPending(assetId: number, files: File[], kind: AttachmentKind) {
    for (const file of files) {
      const body = new FormData();
      body.append('kind', kind);
      body.append('file', file);
      await api(`/api/assets/${assetId}/attachments`, { method: 'POST', body });
    }
  }

  function closePreview() {
    setPreview((current) => {
      if (current) URL.revokeObjectURL(current.url);
      return null;
    });
  }

  function previewLocal(file: File) {
    setPreview((current) => {
      if (current) URL.revokeObjectURL(current.url);
      return {
        name: file.name,
        url: URL.createObjectURL(file),
        contentType: file.type || 'application/octet-stream',
      };
    });
  }

  async function previewSaved(row: AssetAttachment) {
    if (!editingId) return;
    const blob = await fetchAuthorizedBlob(`/api/assets/${editingId}/attachments/${row.id}`);
    setPreview((current) => {
      if (current) URL.revokeObjectURL(current.url);
      return {
        name: row.original_filename,
        url: URL.createObjectURL(blob),
        contentType: blob.type || row.content_type,
      };
    });
  }

  function savedItems(kind: AttachmentKind): AttachmentCardItem[] {
    return (existing?.attachments || [])
      .filter((row) => row.kind === kind)
      .map((row) => ({
        key: `saved-${row.id}`,
        name: row.original_filename,
        size: row.size_bytes,
        contentType: row.content_type,
        removing: removingId === row.id,
        onView: () => previewSaved(row).catch((err) => setError(err instanceof Error ? err.message : 'View failed')),
        onDownload: () =>
          downloadFile(`/api/assets/${editingId}/attachments/${row.id}`, row.original_filename).catch((err) =>
            setError(err instanceof Error ? err.message : 'Download failed'),
          ),
        onRemove: () => setPendingRemoval(row),
      }));
  }

  function pendingItems(files: File[], kind: AttachmentKind): AttachmentCardItem[] {
    return files.map((file, index) => ({
      key: `pending-${kind}-${file.name}-${file.size}-${index}`,
      name: file.name,
      size: file.size,
      contentType: file.type,
      pending: true,
      onView: () => previewLocal(file),
      onDownload: () => triggerBlobDownload(file, file.name),
      onRemove: () => {
        if (kind === 'BILL') setPendingBills((current) => current.filter((_, i) => i !== index));
        else setPendingCards((current) => current.filter((_, i) => i !== index));
      },
    }));
  }

  async function removeExisting(attachment: AssetAttachment) {
    if (!editingId) return;
    setRemovingId(attachment.id);
    setError('');
    try {
      await api(`/api/assets/${editingId}/attachments/${attachment.id}`, { method: 'DELETE' });
      setExisting((current) =>
        current
          ? { ...current, attachments: current.attachments.filter((row) => row.id !== attachment.id) }
          : current,
      );
      notify(`${attachment.original_filename} removed.`, 'File removed');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to remove file');
    } finally {
      setRemovingId(null);
      setPendingRemoval(null);
    }
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError('');
    if (!form.asset_type_id) {
      setError('Please select an asset type');
      return;
    }
    if (!editingId && isOtherType && !customTypeName.trim()) {
      setError('Please enter the asset type name');
      return;
    }
    if (!form.condition) {
      setError('Please select a condition');
      return;
    }
    const payload = buildPayload();
    if (editingId && existing) {
      const sensitive = sensitiveEdits(existing, payload);
      if (sensitive.length) {
        setChangeReason('');
        setReasonPrompt(sensitive);
        return;
      }
    }
    await persist(payload, null);
  }

  function buildPayload() {
    return {
      vendor_id: form.vendor_id ? Number(form.vendor_id) : null,
      brand: form.brand.trim(),
      model: form.model.trim(),
      serial_number: form.serial_number.trim(),
      purchase_date: form.purchase_date || null,
      purchase_cost: form.purchase_cost.trim() || null,
      received_date: form.received_date || null,
      first_active_date: form.first_active_date || null,
      in_service_date: form.in_service_date || null,
      manufacturing_date: form.manufacturing_date || null,
      location: form.location.trim() || null,
      condition: form.condition,
      notes: notes.trim() || null,
      warranty_months: warrantyMonths ? Number(warrantyMonths) : null,
      specifications: specPayload(Boolean(editingId)),
    };
  }

  async function persist(payload: ReturnType<typeof buildPayload>, reason: string | null) {
    setSaving(true);
    try {
      const saved = editingId
        ? await api<AssetDetail>(`/api/assets/${editingId}`, {
            method: 'PUT',
            body: JSON.stringify(reason ? { ...payload, change_reason: reason } : payload),
          })
        : await api<AssetDetail>('/api/assets', {
            method: 'POST',
            body: JSON.stringify({
              ...payload,
              asset_type_id: Number(form.asset_type_id),
              custom_asset_type_name: isOtherType ? customTypeName.trim() : null,
            }),
          });
      setReasonPrompt(null);
      try {
        await uploadPending(saved.id, pendingBills, 'BILL');
        await uploadPending(saved.id, pendingCards, 'WARRANTY_CARD');
        notify(
          editingId ? `Changes to ${saved.asset_code} saved.` : `${saved.asset_code} is now in inventory.`,
          editingId ? 'Asset updated' : 'Asset added',
        );
        navigate(`/assets/${saved.id}`);
      } catch (uploadErr) {
        const message =
          uploadErr instanceof Error ? uploadErr.message : 'Failed to upload attachments';
        const detail = `${message} The asset was saved. You can add files below.`;
        if (!editingId) {
          navigate(`/assets/${saved.id}/edit`, { replace: true, state: { uploadError: detail } });
          return;
        }
        const refreshed = await api<AssetDetail>(`/api/assets/${saved.id}`);
        setExisting(refreshed);
        setPendingBills([]);
        setPendingCards([]);
        setError(detail);
      }
    } catch (err) {
      setReasonPrompt(null);
      setError(err instanceof Error ? err.message : 'Failed');
    } finally {
      setSaving(false);
    }
  }

  if (loading) return <p className="muted">Loading asset…</p>;
  if (editingId && !existing) {
    return (
      <div>
        <PageHeader
          title="Edit asset"
          actions={
            <Link className="btn" to={editingId ? `/assets/${editingId}` : '/assets'}>
              Back
            </Link>
          }
        />
        <div className="alert error">{error || 'Asset not found.'}</div>
      </div>
    );
  }

  const cancelTo = editingId ? `/assets/${editingId}` : '/assets';

  return (
    <div>
      <PageHeader
        title={editingId ? `Edit ${existing?.asset_code || 'asset'}` : 'Add asset'}
        subtitle={
          editingId
            ? 'Update the details for this asset. Changes show on assignments, reports, and employee records.'
            : 'Choose the asset type first, then upload the bill to fill the form, or enter the details yourself.'
        }
        actions={
          <Link className="btn" to={cancelTo}>
            Cancel
          </Link>
        }
      />
      {error ? <div className="alert error">{error}</div> : null}
      <form className="panel form-grid" onSubmit={onSubmit}>
        <label className="field-short">
          Asset type
          {editingId ? (
            <input disabled value={formatAssetTypeName(selectedType?.name || existing?.asset_type.name || '')} />
          ) : (
            <SearchableSelect
              required
              value={form.asset_type_id}
              placeholder="Select asset type"
              options={types.map((t) => ({
                value: String(t.id),
                label: formatAssetTypeName(t.name),
              }))}
              onChange={onTypeChange}
            />
          )}
        </label>
        {!editingId && isOtherType ? (
          <label className="field-short">
            Enter asset type
            <input
              required
              value={customTypeName}
              onChange={(e) => setCustomTypeName(e.target.value)}
              placeholder="Type the asset type name"
            />
          </label>
        ) : null}

        {selectedType ? (
          <>
            {!editingId ? <BillAutofill assetTypeId={selectedType.id} fields={billFields} onResult={applyBill} /> : null}
            <label className={filled.has('vendor_id') ? 'autofilled' : undefined}>
              Vendor
              <SearchableSelect
                value={form.vendor_id}
                placeholder="Select vendor"
                options={vendors
                  .filter((v) => v.status === 'Active' || String(v.id) === form.vendor_id)
                  .map((v) => ({ value: String(v.id), label: v.name }))}
                onChange={(vendor_id) => setForm({ ...form, vendor_id })}
              />
            </label>
            <label className={filled.has('brand') ? 'autofilled' : undefined}>
              {profile.brandLabel}
              <input
                required
                value={form.brand}
                onChange={(e) => setForm({ ...form, brand: e.target.value })}
              />
            </label>
            <label className={filled.has('model') ? 'autofilled' : undefined}>
              {profile.modelLabel}
              <input
                required
                value={form.model}
                onChange={(e) => setForm({ ...form, model: e.target.value })}
              />
            </label>
            <label className={filled.has('serial_number') ? 'autofilled' : undefined}>
              {profile.serialLabel}
              <input
                // Only a stock-count asset may be saved without a serial, until it is recorded.
                required={!serialPending}
                placeholder={serialPending ? 'Not recorded yet' : undefined}
                value={form.serial_number}
                onChange={(e) => setForm({ ...form, serial_number: e.target.value })}
              />
            </label>
            <label className={filled.has('purchase_date') ? 'autofilled' : undefined}>
              Purchase date
              <DateField
                value={form.purchase_date}
                onChange={(purchase_date) => setForm({ ...form, purchase_date })}
              />
            </label>
            {computerType ? (
              <label>
                First active date
                <DateField
                  value={form.first_active_date}
                  onChange={(first_active_date) => setForm({ ...form, first_active_date })}
                />
              </label>
            ) : (
              <label>
                In-service date
                <DateField
                  value={form.in_service_date}
                  onChange={(in_service_date) => setForm({ ...form, in_service_date })}
                />
              </label>
            )}
            <label>
              Manufacturing date
              <DateField
                value={form.manufacturing_date}
                onChange={(manufacturing_date) => setForm({ ...form, manufacturing_date })}
              />
            </label>
            <label className={filled.has('purchase_cost') ? 'autofilled' : undefined}>
              Purchase cost
              <input
                type="number"
                step="0.01"
                value={form.purchase_cost}
                onChange={(e) => setForm({ ...form, purchase_cost: e.target.value })}
              />
            </label>
            <label>
              Received date
              <DateField
                value={form.received_date}
                onChange={(received_date) => setForm({ ...form, received_date })}
              />
            </label>
            <label className={filled.has('warranty') ? 'autofilled' : undefined}>
              Warranty period
              <select value={warrantyMonths} onChange={(e) => setWarrantyMonths(e.target.value)}>
                <option value="">No warranty</option>
                {WARRANTY_PERIODS.map((period) => (
                  <option key={period.months} value={period.months}>
                    {period.label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Warranty expiry
              <input
                disabled
                value={
                  warrantyMonths && form.purchase_date
                    ? formatDisplayDate(addMonths(form.purchase_date, Number(warrantyMonths)), '')
                    : ''
                }
                placeholder={
                  warrantyMonths ? 'Set a purchase date to calculate expiry' : 'No warranty'
                }
              />
            </label>
            <label>
              Location
              <input
                value={form.location}
                onChange={(e) => setForm({ ...form, location: e.target.value })}
                disabled={Boolean(existing?.current_assignment)}
                title={
                  existing?.current_assignment
                    ? "This is the assigned employee's location"
                    : undefined
                }
              />
              {existing?.current_assignment ? (
                <span className="muted">Same as the assigned employee's location.</span>
              ) : null}
            </label>
            <label>
              Condition
              <select
                required
                value={form.condition}
                onChange={(e) => setForm({ ...form, condition: e.target.value })}
              >
                <option value="">Select condition</option>
                <option>New</option>
                <option>Refurbished</option>
                <option>Fair</option>
                <option>Damaged</option>
              </select>
            </label>

            {profile.help ? <p className="muted full">{profile.help}</p> : null}

            {profile.specs.length > 0 ? (
              <>
                <h3 className="full">{profile.heading}</h3>
                {profile.specs.map((field) => (
                  <SpecInput key={field.key} field={field} specs={specs} setSpecs={setSpecs} filled={filled.has(`spec:${field.key}`)} />
                ))}
              </>
            ) : null}

            {profile.sections?.map((section) => (
              <div key={section.heading} className="full form-grid">
                <h3 className="full">{section.heading}</h3>
                {section.fields.map((field) => (
                  <SpecInput key={field.key} field={field} specs={specs} setSpecs={setSpecs} filled={filled.has(`spec:${field.key}`)} />
                ))}
              </div>
            ))}

            <div className="full attachment-section">
              <h3>Attachments</h3>
              <p className="muted warranty-hint">
                Keep purchase bills and warranty cards with this asset. View or download any file at any time.
              </p>
              <div className="attachment-grid">
                <AttachmentDropzone
                  title="Purchase bills"
                  description="Invoices and receipts"
                  items={[...savedItems('BILL'), ...pendingItems(pendingBills, 'BILL')]}
                  onAdd={(files) => collectFiles(files, setPendingBills)}
                  emptyText="No bills uploaded yet."
                />
                <AttachmentDropzone
                  title="Warranty card"
                  description="Warranty card or extra pages"
                  items={[...savedItems('WARRANTY_CARD'), ...pendingItems(pendingCards, 'WARRANTY_CARD')]}
                  onAdd={(files) => collectFiles(files, setPendingCards)}
                  emptyText="No warranty card uploaded yet."
                />
              </div>
            </div>

            <label className="full">
              Notes
              <textarea
                rows={4}
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="Write any extra details, remarks, or description for this asset"
              />
            </label>

            <div className="form-actions full">
              <button className="btn primary" type="submit" disabled={saving}>
                {saving ? 'Saving…' : editingId ? 'Save changes' : 'Create asset'}
              </button>
              <Link className="btn" to={cancelTo}>
                Cancel
              </Link>
            </div>
          </>
        ) : (
          <p className="muted full">Select an asset type to see the matching fields.</p>
        )}
      </form>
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
      {reasonPrompt ? (
        <ConfirmDialog
          title="Reason for this change"
          tone="primary"
          confirmLabel="Save with reason"
          busyLabel="Saving…"
          busy={saving}
          confirmDisabled={!changeReason.trim()}
          onConfirm={() => void persist(buildPayload(), changeReason.trim())}
          onCancel={() => setReasonPrompt(null)}
        >
          <p>
            This edit changes the <strong>{reasonPrompt.join(', ')}</strong>. The reason is kept in the
            asset's audit trail with the old and new values.
          </p>
          <label>
            Reason
            <textarea
              rows={3}
              value={changeReason}
              onChange={(e) => setChangeReason(e.target.value)}
              placeholder="For example: corrected from the vendor invoice"
              autoFocus
            />
          </label>
        </ConfirmDialog>
      ) : null}
      {pendingRemoval ? (
        <ConfirmDialog
          title="Remove file"
          confirmLabel="Remove file"
          busyLabel="Removing…"
          busy={removingId === pendingRemoval.id}
          onConfirm={() => void removeExisting(pendingRemoval)}
          onCancel={() => setPendingRemoval(null)}
        >
          <p>
            Remove <strong>{pendingRemoval.original_filename}</strong> from this asset? The file is deleted
            straight away, even if you leave this form without saving. This cannot be undone.
          </p>
        </ConfirmDialog>
      ) : null}
    </div>
  );
}
