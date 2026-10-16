import React, { useState, useSyncExternalStore, useEffect } from 'react';
import { Lock, Plus, Trash2, Search, Filter, Loader2 } from 'lucide-react';
import { PageHeader } from '@/components/common/PageHeader';
import { SecureValueCell } from '@/components/common/SecureValueCell';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@/components/ui/alert-dialog';
import { useNavigate, Navigate } from 'react-router-dom';
import { toast } from 'sonner';
import { piiStore, isRecordExpired } from '@/stores/piiStore';
import { useAuth } from '@/contexts/AuthContext';
import { getApiErrorMessage } from '@/lib/api';
import { PII_TYPES } from '@/lib/piiTypes';

export const Vault: React.FC = () => {
  const navigate = useNavigate();
  const { isAuthenticated, hasRole, isLoading: authLoading } = useAuth();

  const records = useSyncExternalStore(piiStore.subscribe, piiStore.getRecords, piiStore.getRecords);
  const [searchQuery, setSearchQuery] = useState('');
  const [filterType, setFilterType] = useState('all');
  const [isLoading, setIsLoading] = useState(true);

  // Load records only after authentication is ready
  useEffect(() => {
    const loadRecords = async () => {
      // Wait for auth to complete
      if (authLoading) {
        return;
      }

      // If not authenticated, don't try to load
      if (!isAuthenticated) {
        setIsLoading(false);
        return;
      }

      try {
        setIsLoading(true);
        await piiStore.loadRecords();
      } catch (error) {
        toast.error('Failed to load PII records', {
          description: 'Please try refreshing the page.',
        });
      } finally {
        setIsLoading(false);
      }
    };
    loadRecords();
  }, [authLoading, isAuthenticated]);

  // Redirect auditors away from Vault
  if (!authLoading && hasRole(['auditor', 'admin'])) {
    return <Navigate to="/dashboard" replace />;
  }


  // Never render rows while (re)loading, so nothing stale is ever shown
  const visibleRecords = isLoading ? [] : records;

  // Search covers metadata only - decrypted values are never available to filter on
  const filteredRecords = visibleRecords.filter(record => {
    const query = searchQuery.toLowerCase();
    const matchesSearch =
      (record.typeLabel?.toLowerCase() || '').includes(query) ||
      (record.label?.toLowerCase() || '').includes(query);

    const matchesFilter = filterType === 'all' || record.type === filterType;

    return matchesSearch && matchesFilter;
  });

  const handleDelete = async (id: string | number) => {
    try {
      await piiStore.deleteRecord(id);
      toast.success('PII record deleted successfully', {
        description: 'The encryption key was destroyed and the data permanently removed.',
      });
    } catch (error) {
      toast.error('Failed to delete record', {
        description: 'Please try again.',
      });
    }
  };

  const handleReveal = async (recordId: string | number, recordType: string): Promise<string | null> => {
    try {
      const value = await piiStore.retrieveRecord(recordId);
      toast.info('Access logged', {
        description: `Your access to "${recordType}" has been recorded in the audit log.`,
      });
      return value;
    } catch (error) {
      toast.error('Failed to retrieve record', {
        description: getApiErrorMessage(error, 'Please try again.'),
      });
      return null;
    }
  };

  const isExpiringSoon = (expiresAt?: string) => {
    if (!expiresAt) return false;
    const diffMs = new Date(expiresAt).getTime() - Date.now();
    return diffMs > 0 && diffMs <= 30 * 24 * 60 * 60 * 1000;
  };

  const getRiskLevel = (count: number, type: string) => {
    const sensitiveTypes = ['ssn', 'aadhaar', 'passport', 'pan', 'credit_card'];
    const isSensitive = sensitiveTypes.includes(type.toLowerCase());

    if (count > 5 || (isSensitive && count > 2)) return { label: 'High', color: 'bg-destructive/20 text-destructive border-destructive/30' };
    if (count > 2 || (isSensitive && count > 0)) return { label: 'Medium', color: 'bg-amber-500/20 text-yellow-600 border-amber-500/30' };
    return { label: 'Low', color: 'bg-green-500/20 text-green-600 border-green-500/30' };
  };

  return (
    <div className="animate-fade-in">
      <PageHeader
        title="PII Vault"
        description="View and manage your encrypted personal information"
        icon={Lock}
        actions={
          <Button onClick={() => navigate('/add-pii')} className="gap-2">
            <Plus className="w-4 h-4" />
            Add PII Record
          </Button>
        }
      />

      {/* Search & Filter Bar */}
      <div className="flex items-center gap-4 mb-6">
        <div className="relative flex-1 max-w-sm">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
          <Input
            placeholder="Search by type or label..."
            className="pl-10"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
        </div>

        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="outline" className="gap-2">
              <Filter className="w-4 h-4" />
              {filterType === 'all' ? 'Filter' : `Type: ${PII_TYPES.find(t => t.value === filterType)?.label ?? filterType}`}
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent className="w-56">
            <DropdownMenuLabel>Filter by PII Type</DropdownMenuLabel>
            <DropdownMenuSeparator />
            <DropdownMenuRadioGroup value={filterType} onValueChange={setFilterType}>
              <DropdownMenuRadioItem value="all">All Types</DropdownMenuRadioItem>
              {PII_TYPES.map((type) => (
                <DropdownMenuRadioItem key={type.value} value={type.value}>
                  {type.label}
                </DropdownMenuRadioItem>
              ))}
            </DropdownMenuRadioGroup>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      {/* Security Notice */}
      <div className="bg-secure-muted border border-secure/20 rounded-lg p-4 mb-6 flex items-center gap-3">
        <Lock className="w-5 h-5 text-secure flex-shrink-0" />
        <p className="text-sm text-foreground">
          <span className="font-medium">Encryption Active:</span> All values are encrypted at rest on the server.
          Clicking reveal decrypts the value, shows it for 5 seconds, and logs the access.
        </p>
      </div>

      {/* PII Table */}
      <div className="bg-card rounded-xl border border-border overflow-hidden">
        <Table>
          <TableHeader>
            <TableRow className="bg-muted/50">
              <TableHead className="font-semibold">PII Type</TableHead>
              <TableHead className="font-semibold">Value (Encrypted)</TableHead>
              <TableHead className="font-semibold">Reveal Risk</TableHead>
              <TableHead className="font-semibold">Last Accessed</TableHead>
              <TableHead className="font-semibold">Expiry Date</TableHead>
              <TableHead className="font-semibold text-right">Actions</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {filteredRecords.map((record) => (
              <TableRow key={record.id} className="hover:bg-muted/30">
                <TableCell>
                  <div className="flex flex-col gap-1">
                    <Badge variant="secondary" className="font-medium w-fit">
                      {record.typeLabel}
                    </Badge>
                    <span className="text-xs text-muted-foreground">{record.label}</span>
                  </div>
                </TableCell>
                <TableCell>
                  <SecureValueCell
                    revealDuration={5}
                    onReveal={() => handleReveal(record.id, record.typeLabel)}
                  />
                </TableCell>
                <TableCell>
                  {(() => {
                    const risk = getRiskLevel(record.accessCount ?? 0, record.type);
                    return (
                      <Badge variant="outline" className={`font-semibold ${risk.color}`}>
                        {risk.label}
                      </Badge>
                    );
                  })()}
                </TableCell>
                <TableCell className="text-muted-foreground text-sm">
                  {record.lastAccessed}
                </TableCell>
                <TableCell>
                  {record.expiresAt ? (
                    <Badge
                      variant={
                        isRecordExpired(record)
                          ? 'destructive'
                          : isExpiringSoon(record.expiresAt)
                            ? 'outline'
                            : 'secondary'
                      }
                      className={
                        isExpiringSoon(record.expiresAt) && !isRecordExpired(record)
                          ? 'border-warning text-warning'
                          : ''
                      }
                    >
                      {isRecordExpired(record) ? 'Expired' : record.expiryDate}
                    </Badge>
                  ) : (
                    <span className="text-muted-foreground text-sm">No expiry</span>
                  )}
                </TableCell>
                <TableCell className="text-right">
                  <AlertDialog>
                    <AlertDialogTrigger asChild>
                      <Button variant="ghost" size="icon" className="text-muted-foreground hover:text-destructive">
                        <Trash2 className="w-4 h-4" />
                      </Button>
                    </AlertDialogTrigger>
                    <AlertDialogContent>
                      <AlertDialogHeader>
                        <AlertDialogTitle>Delete PII Record</AlertDialogTitle>
                        <AlertDialogDescription>
                          Are you sure you want to permanently delete this encrypted record?
                          Its encryption key will be destroyed, so this cannot be undone.
                          The deletion will be logged in the audit trail.
                        </AlertDialogDescription>
                      </AlertDialogHeader>
                      <AlertDialogFooter>
                        <AlertDialogCancel>Cancel</AlertDialogCancel>
                        <AlertDialogAction
                          onClick={() => handleDelete(record.id)}
                          className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
                        >
                          Delete Permanently
                        </AlertDialogAction>
                      </AlertDialogFooter>
                    </AlertDialogContent>
                  </AlertDialog>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>

        {isLoading ? (
          <div className="text-center py-12">
            <Loader2 className="w-12 h-12 mx-auto text-muted-foreground/50 mb-4 animate-spin" />
            <p className="text-muted-foreground">Loading PII records...</p>
          </div>
        ) : filteredRecords.length === 0 ? (
          <div className="text-center py-12">
            <Lock className="w-12 h-12 mx-auto text-muted-foreground/50 mb-4" />
            <p className="text-muted-foreground">No PII records found</p>
          </div>
        ) : null}
      </div>
    </div>
  );
};

export default Vault;