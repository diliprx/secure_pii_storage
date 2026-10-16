// PII Store with API integration
// NOTE: this cache only ever holds masked metadata. Decrypted values are returned
// to the caller of retrieveRecord() and never written into the shared cache.
import { vaultAPI } from '@/lib/api';

export interface PIIRecord {
  id: string | number;
  type: string;
  typeLabel: string;
  value: string; // Always the masked placeholder in the shared cache
  label: string;
  notes?: string;
  lastAccessed: string; // Display string
  lastAccessedAt?: string; // Raw ISO timestamp (for sorting)
  expiryDate?: string; // Local calendar date (YYYY-MM-DD) for display
  expiresAt?: string; // Raw ISO timestamp (for expiry comparisons)
  accessCount?: number;
}

const MASKED_VALUE = '***';

// Cache for records (to avoid constant API calls)
let piiRecordsCache: PIIRecord[] = [];
const listeners: Set<() => void> = new Set();
// Bumped on reset so in-flight requests from a previous session can't repopulate the cache
let cacheGeneration = 0;

interface APIPIIRecord {
  id: string | number;
  pii_type: string;
  type_label: string;
  value?: string;
  label: string;
  notes?: string;
  last_accessed?: string;
  expiry_date?: string;
  access_count?: number;
}

const toLocalDateString = (iso: string): string => {
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
};

// Convert API response to PIIRecord format (value is always masked here)
const convertToPIIRecord = (apiRecord: APIPIIRecord): PIIRecord => {
  return {
    id: apiRecord.id,
    type: apiRecord.pii_type,
    typeLabel: apiRecord.type_label,
    value: MASKED_VALUE,
    label: apiRecord.label,
    notes: apiRecord.notes,
    lastAccessed: apiRecord.last_accessed
      ? new Date(apiRecord.last_accessed).toLocaleString('en-IN', {
        day: '2-digit',
        month: '2-digit',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
        hour12: true
      })
      : '',
    lastAccessedAt: apiRecord.last_accessed || undefined,
    expiryDate: apiRecord.expiry_date ? toLocalDateString(apiRecord.expiry_date) : undefined,
    expiresAt: apiRecord.expiry_date || undefined,
    accessCount: apiRecord.access_count || 0,
  };
};

// A date-only value from <input type="date"> means "through the end of that day"
// in the user's own timezone; send it as an absolute instant so the server can't
// misread it as midnight UTC.
const toExpiryInstant = (expiryDate?: string): string | undefined => {
  if (!expiryDate) return undefined;
  if (/^\d{4}-\d{2}-\d{2}$/.test(expiryDate)) {
    return new Date(`${expiryDate}T23:59:59`).toISOString();
  }
  return expiryDate;
};

export const isRecordExpired = (record: Pick<PIIRecord, 'expiresAt'>): boolean =>
  !!record.expiresAt && new Date(record.expiresAt).getTime() < Date.now();

const notifyListeners = () => {
  listeners.forEach(listener => listener());
};

export const piiStore = {
  // Load records from API
  loadRecords: async (): Promise<PIIRecord[]> => {
    const generation = cacheGeneration;
    try {
      const apiRecords = await vaultAPI.list();
      if (generation !== cacheGeneration) return [];
      piiRecordsCache = apiRecords.map(convertToPIIRecord);
      notifyListeners();
      return piiRecordsCache;
    } catch (error) {
      console.error('Failed to load PII records:', error);
      // Never leave stale (possibly another user's) records on screen
      if (generation === cacheGeneration && piiRecordsCache.length > 0) {
        piiRecordsCache = [];
        notifyListeners();
      }
      throw error;
    }
  },

  // Get records (use cache if loaded, otherwise return empty)
  getRecords: (): PIIRecord[] => {
    return piiRecordsCache;
  },

  // Add record via API
  addRecord: async (record: Omit<PIIRecord, 'id' | 'lastAccessed'>): Promise<PIIRecord> => {
    try {
      // Determine category from type
      const categoryMap: Record<string, string> = {
        'ssn': 'government_identifiers',
        'passport': 'government_identifiers',
        'drivers_license': 'government_identifiers',
        'driving_license': 'government_identifiers',
        'aadhaar': 'government_identifiers',
        'pan': 'government_identifiers',
        'voter_id': 'government_identifiers',
        'credit_card': 'financial_info',
        'bank_account': 'financial_info',
        'gstin': 'financial_info',
        'medical_id': 'health_insurance',
        'medical_data': 'health_insurance',
        'tax_id': 'government_identifiers',
        'mobile': 'basic_identifiers',
        'other': 'basic_identifiers',
      };

      const category = categoryMap[record.type] || 'basic_identifiers';

      const response = await vaultAPI.store({
        category,
        pii_type: record.type,
        type_label: record.typeLabel,
        value: record.value,
        label: record.label,
        notes: record.notes,
        expiry_date: toExpiryInstant(record.expiryDate),
      });

      // Reload records to get the new one from server (the store itself already succeeded)
      await piiStore.loadRecords().catch(() => undefined);

      // Find the newly added record
      const newRecord = piiRecordsCache.find(r => r.id === response.id);
      return newRecord || convertToPIIRecord({
        id: response.id,
        pii_type: record.type,
        type_label: record.typeLabel,
        label: record.label,
        notes: record.notes,
        expiry_date: toExpiryInstant(record.expiryDate)
      });
    } catch (error) {
      console.error('Failed to add PII record:', error);
      throw error;
    }
  },

  // Delete record via API
  deleteRecord: async (id: string | number): Promise<void> => {
    try {
      await vaultAPI.delete(Number(id));
      piiRecordsCache = piiRecordsCache.filter(r => String(r.id) !== String(id));
      notifyListeners();
    } catch (error) {
      console.error('Failed to delete PII record:', error);
      throw error;
    }
  },

  // Get actual records for visualization and graph
  getRealRecords: (): PIIRecord[] => {
    return piiRecordsCache;
  },

  /**
   * Retrieve the decrypted value. The plaintext is returned to the caller only;
   * the shared cache is updated with access metadata but keeps the masked value.
   */
  retrieveRecord: async (id: string | number): Promise<string> => {
    try {
      const apiRecord: APIPIIRecord = await vaultAPI.retrieve(Number(id));

      const index = piiRecordsCache.findIndex(r => String(r.id) === String(id));
      if (index !== -1) {
        const newCache = [...piiRecordsCache];
        newCache[index] = convertToPIIRecord(apiRecord);
        piiRecordsCache = newCache;
        notifyListeners();
      }

      return apiRecord.value ?? '';
    } catch (error) {
      console.error('Failed to retrieve PII record:', error);
      throw error;
    }
  },

  getExpiringSoon: (days: number): PIIRecord[] => {
    const now = Date.now();
    const horizon = now + days * 24 * 60 * 60 * 1000;
    return piiRecordsCache.filter(r => {
      if (!r.expiresAt) return false;
      const t = new Date(r.expiresAt).getTime();
      return t > now && t <= horizon;
    });
  },

  subscribe: (listener: () => void): (() => void) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  },

  // Clear everything - must be called whenever the authenticated user changes
  reset: (): void => {
    cacheGeneration++;
    piiRecordsCache = [];
    notifyListeners();
  },
};
