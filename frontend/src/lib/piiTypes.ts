/**
 * PII types the user can store. Shared by the Add PII form and the Vault filter
 * so the two can never drift apart.
 */
export const PII_TYPES = [
  { value: 'aadhaar', label: 'Aadhaar Number' },
  { value: 'pan', label: 'PAN Card' },
  { value: 'mobile', label: 'Mobile/Phone Number' },
  { value: 'voter_id', label: 'Voter ID' },
  { value: 'driving_license', label: 'Driving License' },
  { value: 'passport', label: 'Passport Number' },
  { value: 'gstin', label: 'GSTIN' },
  { value: 'medical_data', label: 'Medical Records/ID' },
  { value: 'other', label: 'Other' },
] as const;

/** Types whose identifiers are case-insensitive and stored in upper case */
export const UPPERCASE_PII_TYPES: readonly string[] = ['pan', 'voter_id', 'driving_license', 'passport', 'gstin'];
