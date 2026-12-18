'use client';

import { useAuth } from '@/lib/auth';
import { useState, useEffect, useCallback, useRef } from 'react';
import { useRouter } from 'next/navigation';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter, DialogDescription } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Label } from '@/components/ui/label';
import { Separator } from '@/components/ui/separator';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { cn } from '@/lib/utils';
import { api } from '@/lib/api';
import { Loader2, CheckCircle, AlertTriangle, Mail, RefreshCw, Eye, Edit, Send, X, AlertTriangle as AlertTriangleIcon } from 'lucide-react';
import DOMPurify from 'dompurify';
import { formatDateTime } from '@/lib/utils';
import { toast } from 'sonner';
import type { EmailSummary, EmailClassification, EmailDraft, OlostepEnrichResult } from '@/types/api';
import { EmailRow } from './EmailRow';
import { CategoryBadge } from './CategoryBadge';

/**
 * Sanitizes HTML content before rendering to prevent XSS.
 * Uses DOMPurify (Cure53), a maintained DOM-only HTML sanitizer, instead of an
 * incomplete regular-expression sanitizer. Removes script tags, event handlers,
 * javascript: URLs, and other dangerous constructs while preserving safe markup.
 */
function sanitizeHtml(html: string): string {
  if (!html) return "";

  // DOMPurify requires a DOM; guard for server-side rendering where window is absent.
  if (typeof window === "undefined") return html;

  return DOMPurify.sanitize(html, {
    ALLOW_ARIA_ATTR: true,
    ALLOW_DATA_ATTR: false,
  });
}

type EmailCategory = 'important' | 'normal' | 'spam' | 'suspicious';

function LoadingState() {
  return (
    <div className="flex items-center justify-center py-12">
      <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
    </div>
  );
}

function EmptyState({ message }: { message: string }) {
  return (
    <div className="flex items-center justify-center py-12 text-muted-foreground">
      <p>{message}</p>
    </div>
  );
}

function ImportantTab({ filteredEmails, classifications, isLoading, handleViewEmail, handleGenerateDraft, isDraftLoading }: {
  filteredEmails: any[];
  classifications: Record<string, any>;
  isLoading: boolean;
  handleViewEmail: (email: any) => void;
  handleGenerateDraft: (email: any, classification: any) => void;
  isDraftLoading: boolean;
}) {
  if (isLoading) return <LoadingState />;
  if (filteredEmails.length === 0) return <EmptyState message="No important emails found" />;

  return (
    <Card>
      <CardContent className="p-0">
        <Table>
          <TableHeader>
            <TableRow>
              <th className="w-[40%]">Subject</th>
              <th className="w-[20%]">From</th>
              <th className="w-[15%]">Date</th>
              <th className="w-[10%]">Reply</th>
              <th className="w-[10%]">Actions</th>
            </TableRow>
          </TableHeader>
          <TableBody>
            {filteredEmails.map((email) => {
              const classification = classifications[email.id];
              const hasReplyRequired = classification?.reply_required;
              return (
                <EmailRow
                  key={email.id}
                  email={email}
                  classification={classification}
                  activeTab="important"
                  onView={handleViewEmail}
                  onGenerateDraft={handleGenerateDraft}
                  isDraftLoading={isDraftLoading}
                  hasReplyRequired={hasReplyRequired}
                  showReason={false}
                />
              );
            })}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}

function NormalTab({ filteredEmails, classifications, isLoading, handleViewEmail, handleGenerateDraft, isDraftLoading }: {
  filteredEmails: any[];
  classifications: Record<string, any>;
  isLoading: boolean;
  handleViewEmail: (email: any) => void;
  handleGenerateDraft: (email: any, classification: any) => void;
  isDraftLoading: boolean;
}) {
  if (isLoading) return <LoadingState />;
  if (filteredEmails.length === 0) return <EmptyState message="No normal emails found" />;

  return (
    <Card>
      <CardContent className="p-0">
        <Table>
          <TableHeader>
            <TableRow>
              <th className="w-[40%]">Subject</th>
              <th className="w-[20%]">From</th>
              <th className="w-[15%]">Date</th>
              <th className="w-[10%]">Reply</th>
              <th className="w-[10%]">Actions</th>
            </TableRow>
          </TableHeader>
          <TableBody>
            {filteredEmails.map((email) => {
              const classification = classifications[email.id];
              const hasReplyRequired = classification?.reply_required;
              return (
                <EmailRow
                  key={email.id}
                  email={email}
                  classification={classification}
                  activeTab="normal"
                  onView={handleViewEmail}
                  onGenerateDraft={handleGenerateDraft}
                  isDraftLoading={isDraftLoading}
                  hasReplyRequired={hasReplyRequired}
                  showReason={false}
                />
              );
            })}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}

function SpamTab({ filteredEmails, classifications, isLoading, handleViewEmail }: {
  filteredEmails: any[];
  classifications: Record<string, any>;
  isLoading: boolean;
  handleViewEmail: (email: any) => void;
}) {
  if (isLoading) return <LoadingState />;
  if (filteredEmails.length === 0) return <EmptyState message="No spam emails found" />;

  return (
    <Card>
      <CardContent className="p-0">
        <Table>
          <TableHeader>
            <TableRow>
              <th className="w-[40%]">Subject</th>
              <th className="w-[20%]">From</th>
              <th className="w-[15%]">Date</th>
              <th className="w-[10%]">Reason</th>
              <th className="w-[10%]">Actions</th>
            </TableRow>
          </TableHeader>
          <TableBody>
            {filteredEmails.map((email) => {
              const classification = classifications[email.id];
              const hasReplyRequired = classification?.reply_required;
              return (
                <EmailRow
                  key={email.id}
                  email={email}
                  classification={classification}
                  activeTab="spam"
                  onView={handleViewEmail}
                  onGenerateDraft={() => {}}
                  isDraftLoading={false}
                  hasReplyRequired={hasReplyRequired}
                  showReason={true}
                  reasonColor="text-red-600"
                />
              );
            })}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}

function SuspiciousTab({ filteredEmails, classifications, isLoading, handleViewEmail, hasReplyRequired }: {
  filteredEmails: any[];
  classifications: Record<string, any>;
  isLoading: boolean;
  handleViewEmail: (email: any) => void;
  hasReplyRequired: (classification: any) => boolean;
}) {
  if (isLoading) return <LoadingState />;
  if (filteredEmails.length === 0) return <EmptyState message="No suspicious emails found" />;

  return (
    <Card>
      <CardContent className="p-0">
        <Table>
          <TableHeader>
            <TableRow>
              <th className="w-[40%]">Subject</th>
              <th className="w-[20%]">From</th>
              <th className="w-[15%]">Date</th>
              <th className="w-[10%]">Reason</th>
              <th className="w-[10%]">Actions</th>
            </TableRow>
          </TableHeader>
          <TableBody>
            {filteredEmails.map((email) => {
              const classification = classifications[email.id];
              const hasReplyRequired = classification?.reply_required;
              return (
                <EmailRow
                  key={email.id}
                  email={email}
                  classification={classification}
                  activeTab="suspicious"
                  onView={handleViewEmail}
                  onGenerateDraft={() => {}}
                  isDraftLoading={false}
                  hasReplyRequired={hasReplyRequired}
                  showReason={true}
                  reasonColor="text-red-600"
                />
              );
            })}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}

export function GmailIntelligenceContent() {
  const { user, isLoading: authLoading } = useAuth();
  const router = useRouter();
  const [activeTab, setActiveTab] = useState<string>('important');
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [isSyncing, setIsSyncing] = useState(false);
  const [syncStatus, setSyncStatus] = useState<{ status: string; lastSync: string | null; processed: number; errors: number; skipped: number } | null>(null);
  const [emails, setEmails] = useState<any[]>([]);
  const [classifications, setClassifications] = useState<Record<string, any>>({});
  const [selectedEmail, setSelectedEmail] = useState<{ email: any; classification: any } | null>(null);
  const [fullEmailData, setFullEmailData] = useState<any>(null);
  const [fullEmailLoading, setFullEmailLoading] = useState(false);
  const [fullEmailError, setFullEmailError] = useState<string | null>(null);
  const [isDraftDialogOpen, setIsDraftDialogOpen] = useState(false);
  const [draftData, setDraftData] = useState<any>(null);
  const [draftApproved, setDraftApproved] = useState(false);
  const [isDraftLoading, setIsDraftLoading] = useState(false);
  const [draftError, setDraftError] = useState<string | null>(null);
  const [isDraftSending, setIsDraftSending] = useState(false);

  // In-flight tracking for "View Full Email" requests. Uses a Set of email
  // IDs currently being fetched, plus a request ID marker for stale response
  // handling when switching emails.
  const viewEmailRequestIdRef = useRef<string | null>(null);
  const inFlightEmailsRef = useRef<Set<string>>(new Set());

  // Olostep enrichment state (optional, user-initiated web research)
  const [enrichment, setEnrichment] = useState<OlostepEnrichResult | null>(null);
  const [isEnriching, setIsEnriching] = useState(false);
  const [enrichError, setEnrichError] = useState<string | null>(null);

  const fetchEmails = useCallback(async () => {
    setIsLoading(true);
    setLoadError(null);
    try {
      const syncedEmails = await api.getSyncedEmails({ limit: 50 });
      setEmails(syncedEmails.map(({ classification, ...email }) => email));
      const classificationMap: Record<string, any> = {};
      for (const item of syncedEmails) {
        if (item.classification) {
          classificationMap[item.id] = item.classification;
        }
      }
      setClassifications(classificationMap);
    } catch (error) {
      console.error('Failed to fetch emails:', error);
      setLoadError('Failed to load emails. Please check your connection and try again.');
      toast.error('Failed to load emails');
    } finally {
      setIsLoading(false);
    }
  }, []);

  const fetchSyncStatus = useCallback(async () => {
    try {
      const status = await api.getSyncStatus();
      setSyncStatus({
        status: status.last_sync_status || 'never',
        lastSync: status.last_sync_at,
        processed: status.emails_processed || 0,
        errors: status.last_sync_error ? 1 : 0,
        skipped: 0,
      });
    } catch (error) {
      console.error('Failed to fetch sync status:', error);
    }
  }, []);

  useEffect(() => {
    if (authLoading) return;
    if (!user) {
      router.replace('/login');
      return;
    }
    fetchEmails();
    fetchSyncStatus();
  }, [authLoading, user, router, fetchEmails, fetchSyncStatus]);

  useEffect(() => {
    if (!selectedEmail) {
      inFlightEmailsRef.current.clear();
      setFullEmailData(null);
      setFullEmailError(null);
      setFullEmailLoading(false);
    }
  }, [selectedEmail]);

  const handleSync = async () => {
    setIsSyncing(true);
    try {
      const result = await api.triggerSync();
      await Promise.all([fetchEmails(), fetchSyncStatus()]);
      if (result.status === 'error' || result.status === 'rate_limited') {
        toast.warning(result.message || `Sync finished with ${result.errors} error(s)`);
      } else if (result.status === 'partial') {
        toast.warning(result.message || `Sync finished with ${result.errors} error(s), ${result.skipped} skipped`);
      } else {
        toast.success(result.message || `Sync completed: ${result.new_emails} new email(s), ${result.skipped} skipped`);
      }
    } catch (error: any) {
      console.error('Sync failed:', error);
      toast.error(error?.response?.data?.detail || 'Gmail sync failed. Please check your Gmail connection.');
    } finally {
      setIsSyncing(false);
    }
  };

  const handleViewEmail = async (email: any) => {
    const requestId = email.id;

    // Reuse already-loaded data for this email — no fetch needed.
    if (fullEmailData?.id === requestId) {
      setSelectedEmail((prev) => prev || { email, classification: classifications[email.id] });
      setFullEmailLoading(false);
      setFullEmailError(null);
      return;
    }

    // Deduplicate same-email requests while one is in flight.
    if (inFlightEmailsRef.current.has(requestId)) return;

    inFlightEmailsRef.current.add(requestId);
    viewEmailRequestIdRef.current = requestId;

    const classification = classifications[email.id];
    setSelectedEmail({ email, classification });
    setFullEmailLoading(true);
    setFullEmailError(null);
    setFullEmailData(null);

    try {
      const fullEmail = await api.getEmail(email.id);

      // Discard stale responses: if a newer email was selected while this
      // request was in flight, do not overwrite the newer data.
      if (viewEmailRequestIdRef.current === requestId) {
        setFullEmailData({
          id: fullEmail.id,
          thread_id: fullEmail.thread_id,
          subject: fullEmail.subject,
          sender: fullEmail.sender,
          recipient: fullEmail.recipient,
          date: fullEmail.date,
          date_raw: fullEmail.date_raw,
          body: fullEmail.body,
          body_html: fullEmail.body_html,
          labels: fullEmail.labels,
          snippet: fullEmail.snippet,
        });
      }
    } catch (error: any) {
      // Only surface errors for the current request, not stale ones.
      if (viewEmailRequestIdRef.current === requestId) {
        console.error('Failed to fetch full email:', error);
        setFullEmailError(
          error?.response?.data?.detail || 'Failed to load full email content.'
        );
      }
    } finally {
      inFlightEmailsRef.current.delete(requestId);
      if (viewEmailRequestIdRef.current === requestId) {
        setFullEmailLoading(false);
      }
    }
  };

  const handleOpenEmailDialog = (email: any) => {
    const classification = classifications[email.id];
    setSelectedEmail({ email, classification });
    setFullEmailData(null);
    setFullEmailError(null);
    setFullEmailLoading(false);
  };

  const handleGenerateDraft = async (email: any, classification: any) => {
    setIsDraftLoading(true);
    setDraftError(null);
    setDraftData(null);
    setDraftApproved(false);
    try {
      const draft = await api.generateDraft(email.id);
      setDraftData({
        id: draft.id,
        approval_id: draft.approval_id,
        recipient: draft.recipient,
        subject: draft.subject,
        body: draft.body,
        body_html: draft.body_html,
        thread_id: draft.thread_id,
        email_id: draft.email_id,
        status: draft.status,
      });
      setIsDraftDialogOpen(true);
    } catch (error: any) {
      console.error('Failed to generate draft:', error);
      setDraftError(
        error?.response?.data?.detail || 'Failed to generate draft. Please try again.'
      );
      setIsDraftDialogOpen(true);
      toast.error('Failed to generate draft');
    } finally {
      setIsDraftLoading(false);
    }
  };

  const handleGenerateDraftFromEmail = (email: any, classification: any) => {
    handleGenerateDraft(email, classification);
  };

  const handleApproveDraft = async () => {
    if (!draftData || !draftData.approval_id) return;
    setIsDraftLoading(true);
    setDraftError(null);
    try {
      await api.approveDraft(draftData.approval_id, {
        recipient: draftData.recipient,
        subject: draftData.subject,
        body: draftData.body,
        body_html: draftData.body_html || null,
      });
      setDraftApproved(true);
      toast.success('Draft approved. You can now send it.');
    } catch (error: any) {
      console.error('Failed to approve draft:', error);
      setDraftError(
        error?.response?.data?.detail || 'Failed to approve draft. Please try again.'
      );
      toast.error('Failed to approve draft');
    } finally {
      setIsDraftLoading(false);
    }
  };

  const handleSendDraft = async () => {
    if (!draftData || !draftData.id || !draftApproved) return;
    setIsDraftSending(true);
    setDraftError(null);
    try {
      const result = await api.sendDraft(draftData.id);
      toast.success('Email sent successfully');
      setIsDraftDialogOpen(false);
      setDraftData(null);
      setDraftApproved(false);
    } catch (error: any) {
      console.error('Failed to send draft:', error);
      setDraftError(
        error?.response?.data?.detail || 'Failed to send draft. Please try again.'
      );
      toast.error('Failed to send draft');
      // Reflect the ambiguous backend outcome locally; never auto-resend.
      setDraftData((prev: any) => (prev ? { ...prev, status: 'send_unknown' as const } : null));
    } finally {
      setIsDraftSending(false);
    }
  };

  const handleEnrichEmail = async (email: any, classification: any) => {
    setIsEnriching(true);
    setEnrichError(null);
    setEnrichment(null);
    try {
      const topic = (email.subject || email.sender || '').trim();
      if (!topic) {
        setEnrichError('No email subject available to research.');
        return;
      }
      const result = await api.olostepEnrich(topic);
      setEnrichment(result);
      if (result.retrieval_status === 'failed' || result.retrieval_status === 'unavailable') {
        setEnrichError(result.error || 'Web enrichment is unavailable.');
      }
    } catch (error: any) {
      console.error('Failed to enrich email:', error);
      setEnrichError(
        error?.response?.data?.detail || 'Failed to enrich with web context. Please try again.'
      );
      toast.error('Failed to enrich with web context');
    } finally {
      setIsEnriching(false);
    }
  };

  const handleEditDraft = (field: string, value: string) => {
    if (draftData) {
      setDraftData({ ...draftData, [field]: value });
    }
  };

  const handleViewEmailFromTable = (email: any) => {
    handleViewEmail(email);
  };

  const handleGenerateDraftFromTable = (event: React.MouseEvent, email: any, classification: any) => {
    event.stopPropagation();
    handleGenerateDraft(email, classification);
  };

  const handleViewEmailWrapper = (email: any) => () => handleViewEmail(email);
  const handleGenerateDraftFromTableWrapper = (email: any, classification: any) => () => {
    handleGenerateDraft(email, classification);
  };
  const handleGenerateDraftFromEmailWrapper = (email: any, classification: any) => () => {
    handleGenerateDraft(email, classification);
  };

  const handleApproveDraftWrapper = () => {
    handleApproveDraft();
  };

  const handleEditDraftWrapper = (field: string) => (event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    handleEditDraft(field, event.target.value);
  };

  // Compute derived state before render
  const filteredEmails = emails.filter((email) => {
    const classification = classifications[email.id];
    if (!classification) return activeTab === 'normal';
    return classification.category === activeTab;
  });

  const categoryCounts = {
    important: emails.filter(e => classifications[e.id]?.category === 'important').length,
    normal: emails.filter(e => {
      const category = classifications[e.id]?.category;
      return !category || category === 'normal';
    }).length,
    spam: emails.filter(e => classifications[e.id]?.category === 'spam').length,
    suspicious: emails.filter(e => classifications[e.id]?.category === 'suspicious').length,
  };

  if (authLoading || !user) {
    return (
      <div className="flex flex-col items-center justify-center h-[calc(100vh-4rem)] gap-3">
        <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
        <p className="text-sm text-muted-foreground">
          {authLoading ? 'Checking your session...' : 'Redirecting to sign in...'}
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">Gmail Intelligence</h1>
          <p className="text-muted-foreground mt-1">
            AI-powered email classification, summaries, and suggested actions
          </p>
        </div>
        <div className="flex items-center gap-3">
          <Badge variant="outline" className={cn(
            syncStatus?.status === 'syncing'
              ? 'bg-amber-100 text-amber-800 dark:bg-amber-900/30 dark:text-amber-400'
              : syncStatus?.status === 'rate_limited'
                ? 'bg-orange-100 text-orange-800 dark:bg-orange-900/30 dark:text-orange-400'
                : syncStatus?.status === 'error'
                  ? 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400'
                  : 'bg-emerald-100 text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-400'
          )}>
            {syncStatus?.status === 'syncing' ? (
              <>
                <svg className="mr-1.5 h-3 w-3 animate-spin" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 4v15.5A2.5 2.5 0 006.5 19H15" />
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 2v13.5A2.5 2.5 0 006.5 19H15" />
                </svg>
                Syncing
              </>
            ) : (
              syncStatus?.status === 'rate_limited' ? 'Rate Limited' :
              syncStatus?.status === 'never' ? 'Not synced yet' :
              syncStatus?.status === 'error' ? 'Sync error' : 'Synced'
            )}
          </Badge>
          <Button
            variant="outline"
            size="sm"
            onClick={handleSync}
            disabled={isLoading || isSyncing}
          >
            <svg className="mr-2 h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 4v15.5A2.5 2.5 0 006.5 19H15" />
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 2v13.5A2.5 2.5 0 006.5 19H15" />
            </svg>
            {isSyncing ? "Syncing..." : "Sync now"}
          </Button>
        </div>
      </div>

      {loadError && (
        <Card>
          <CardContent className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-center gap-2">
              <AlertTriangleIcon className="h-4 w-4 text-destructive" />
              <p className="text-sm text-destructive">{loadError}</p>
            </div>
            <Button variant="outline" size="sm" onClick={fetchEmails} disabled={isLoading}>
              <RefreshCw className="mr-2 h-4 w-4" />
              Retry
            </Button>
          </CardContent>
        </Card>
      )}

      {syncStatus && (
        <Card>
          <CardHeader>
            <CardTitle>Last Synchronization</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            <div className="grid gap-4 md:grid-cols-4">
              <div className="p-4 rounded-lg bg-muted">
                <p className="text-sm text-muted-foreground">Last Sync</p>
                <p className="font-medium">{syncStatus.lastSync ? formatDateTime(syncStatus.lastSync) : 'Never'}</p>
              </div>
              <div className="p-4 rounded-lg bg-muted">
                <p className="text-sm text-muted-foreground">Emails Processed</p>
                <p className="font-medium">{syncStatus.processed || 0}</p>
              </div>
              <div className="p-4 rounded-lg bg-muted">
                <p className="text-sm text-muted-foreground">Errors</p>
                <p className="font-medium text-red-600">{syncStatus.errors || 0}</p>
              </div>
              <div className="p-4 rounded-lg bg-muted">
                <p className="text-sm text-muted-foreground">Skipped</p>
                <p className="font-medium text-amber-600">{syncStatus.skipped || 0}</p>
              </div>
              <div className="p-4 rounded-lg bg-muted">
                <p className="text-sm text-muted-foreground">Status</p>
                <Badge variant="outline" className={cn(
                  syncStatus.status === 'completed' && 'bg-emerald-100 text-emerald-800',
                  syncStatus.status === 'partial' && 'bg-amber-100 text-amber-800',
                  syncStatus.status === 'error' && 'bg-red-100 text-red-800',
                  syncStatus.status === 'rate_limited' && 'bg-orange-100 text-orange-800',
                  'bg-slate-100 text-slate-800'
                )}>
                  {syncStatus.status}
                </Badge>
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      <Tabs value={activeTab} onValueChange={setActiveTab} className="w-full">
        <TabsList className="grid w-full grid-cols-2 sm:grid-cols-4 h-auto">
          <TabsTrigger value="important">
            <svg className="mr-2 h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
            </svg>
            Important <Badge variant="secondary" className="ml-2">{categoryCounts.important}</Badge>
          </TabsTrigger>
          <TabsTrigger value="normal">
            <svg className="mr-2 h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M3 8l7.89 5.26a2 2 0 002.22 0L21 8M5 19h14a2 2 0 002-2V7a2 2 0 00-2-2H5a2 2 0 00-2 2v10a2 2 0 002 2z" />
            </svg>
            Normal <Badge variant="secondary" className="ml-2">{categoryCounts.normal}</Badge>
          </TabsTrigger>
          <TabsTrigger value="spam">
            <svg className="mr-2 h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
            </svg>
            Spam <Badge variant="secondary" className="ml-2">{categoryCounts.spam}</Badge>
          </TabsTrigger>
          <TabsTrigger value="suspicious">
            <svg className="mr-2 h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
            </svg>
            Suspicious <Badge variant="secondary" className="ml-2">{categoryCounts.suspicious}</Badge>
          </TabsTrigger>
        </TabsList>

        <TabsContent value="important" className="space-y-4">
          <ImportantTab
            filteredEmails={filteredEmails}
            classifications={classifications}
            isLoading={isLoading}
            handleViewEmail={handleOpenEmailDialog}
            handleGenerateDraft={handleGenerateDraft}
            isDraftLoading={isDraftLoading}
          />
        </TabsContent>

        <TabsContent value="normal" className="space-y-4">
          <NormalTab
            filteredEmails={filteredEmails}
            classifications={classifications}
            isLoading={isLoading}
            handleViewEmail={handleOpenEmailDialog}
            handleGenerateDraft={handleGenerateDraft}
            isDraftLoading={isDraftLoading}
          />
        </TabsContent>

        <TabsContent value="spam" className="space-y-4">
          <SpamTab
            filteredEmails={filteredEmails}
            classifications={classifications}
            isLoading={isLoading}
            handleViewEmail={handleOpenEmailDialog}
          />
        </TabsContent>

        <TabsContent value="suspicious" className="space-y-4">
          <SuspiciousTab
            filteredEmails={filteredEmails}
            classifications={classifications}
            isLoading={isLoading}
            handleViewEmail={handleOpenEmailDialog}
            hasReplyRequired={(c: any) => c?.reply_required}
          />
        </TabsContent>
      </Tabs>

      {/* Email Detail Dialog */}
      {selectedEmail && (
        <Dialog open={!!selectedEmail} onOpenChange={(open) => !open && setSelectedEmail(null)}>
          <DialogContent className="w-[calc(100vw-1.5rem)] max-w-3xl max-h-[85vh] overflow-y-auto">
            <DialogHeader>
              <DialogTitle>{selectedEmail.email.subject}</DialogTitle>
              <DialogDescription>
                From: {selectedEmail.email.sender} • {formatDateTime(selectedEmail.email.date)}
              </DialogDescription>
            </DialogHeader>
            {fullEmailLoading ? (
              <div className="space-y-4 py-4 text-center">
                <Loader2 className="h-6 w-6 animate-spin mx-auto text-muted-foreground" />
                <p className="text-sm text-muted-foreground">Loading full email...</p>
              </div>
            ) : (
              <div className="space-y-4">
                <div className="flex items-center gap-2">
                  <CategoryBadge category={selectedEmail.classification?.category || 'normal'} />
                  {selectedEmail.classification?.reply_required && (
                    <Badge variant="default" className="bg-amber-100 text-amber-800 dark:bg-amber-900/30 dark:text-amber-300">
                      Reply Required
                    </Badge>
                  )}
                </div>
                <div className="space-y-2 text-sm text-muted-foreground">
                  <p><strong>From:</strong> {fullEmailData?.sender ?? selectedEmail.email.sender}</p>
                  <p><strong>To:</strong> {fullEmailData?.recipient ?? selectedEmail.email.recipient}</p>
                  {fullEmailData?.cc && (
                    <p><strong>Cc:</strong> {fullEmailData.cc}</p>
                  )}
                  <p><strong>Date:</strong> {formatDateTime(fullEmailData?.date ?? selectedEmail.email.date)}</p>
                  {fullEmailData?.subject && (
                    <p><strong>Subject:</strong> {fullEmailData.subject}</p>
                  )}
                  {fullEmailError && (
                    <p className="text-sm text-destructive">{fullEmailError}</p>
                  )}
                  {fullEmailData && (fullEmailData.body || fullEmailData.body_html) && (
                    <div className="mt-4">
                      <p className="font-medium text-sm text-muted-foreground">Message Body:</p>
                      <div className="mt-1 p-3 rounded bg-muted text-sm text-foreground prose max-w-none">
                        {fullEmailData.body_html ? (
                          <div dangerouslySetInnerHTML={{ __html: sanitizeHtml(fullEmailData.body_html) }} />
                        ) : (
                          <pre className="whitespace-pre-wrap break-words">{fullEmailData.body}</pre>
                        )}
                      </div>
                    </div>
                  )}
                  {!fullEmailData && !fullEmailError && !fullEmailLoading && (
                    <p className="text-sm text-muted-foreground">No body content available.</p>
                  )}
                  {selectedEmail.classification?.reason && (
                    <p><strong>Classification Reason:</strong> {selectedEmail.classification.reason}</p>
                  )}
                  {selectedEmail.classification?.action_items && selectedEmail.classification.action_items.length > 0 && (
                    <div>
                      <p className="font-medium">Action Items:</p>
                      <ul className="list-disc list-inside text-xs space-y-1">
                        {selectedEmail.classification.action_items.map((item: string, i: number) => (
                          <li key={i}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {selectedEmail.classification?.deadlines && selectedEmail.classification.deadlines.length > 0 && (
                    <div>
                      <p className="font-medium">Deadlines:</p>
                      <ul className="list-disc list-inside text-xs space-y-1">
                        {selectedEmail.classification.deadlines.map((d: any, i: number) => (
                          <li key={i}>{d.description}: {d.date}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {enrichError && (
                    <p className="text-sm text-destructive">{enrichError}</p>
                  )}
                  {enrichment && (
                    <div className="mt-4 rounded-lg border border-muted p-3 bg-muted/50">
                      <p className="font-medium text-sm text-muted-foreground mb-2">Web Context (Enrich with Web)</p>
                      {enrichment.summary && (
                        <p className="text-sm text-foreground">{enrichment.summary}</p>
                      )}
                      {enrichment.facts.length > 0 && (
                        <div>
                          <p className="font-medium text-xs text-muted-foreground mb-1">Key facts:</p>
                          <ul className="list-disc list-inside text-xs space-y-1">
                            {enrichment.facts.map((fact: string, i: number) => (
                              <li key={i}>{fact}</li>
                            ))}
                          </ul>
                        </div>
                      )}
                      {enrichment.sources.length > 0 && (
                        <div>
                          <p className="font-medium text-xs text-muted-foreground mb-1">Sources:</p>
                          <ul className="list-disc list-inside text-xs space-y-1">
                            {enrichment.sources.map((src: { title: string; url: string }, i: number) => (
                              <li key={i}>
                                <a
                                  href={src.url}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="text-sm text-primary hover:underline"
                                >
                                  {src.title || src.url}
                                </a>
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                      <p className="text-xs text-muted-foreground mt-2">
                        Retrieval status: {enrichment.retrieval_status}
                      </p>
                    </div>
                  )}
                </div>
                <hr className="border-border" />
                <div className="flex gap-2 flex-wrap">
                  <Button
                    variant="outline"
                    disabled={isEnriching}
                    onClick={() => handleEnrichEmail(selectedEmail.email, selectedEmail.classification)}
                  >
                    {isEnriching ? (
                      <>
                        <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                        Enriching...
                      </>
                    ) : (
                      <>
                        <svg className="mr-2 h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
                        </svg>
                        Enrich with Web
                      </>
                    )}
                  </Button>
                  <Button variant="outline" onClick={handleGenerateDraftFromEmailWrapper(selectedEmail.email, selectedEmail.classification)}>
                    <svg className="mr-2 h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M11 5H6a2 2 0 00-2 2v11a2 2 0 002 2h11a2 2 0 002-2v-5M11 5a2 2 0 012-2h6a2 2 0 012 2v6" />
                    </svg>
                    Generate Draft Reply
                  </Button>
                  <Button variant="outline" disabled={fullEmailLoading} onClick={() => handleViewEmail(selectedEmail.email)}>
                    <svg className="mr-2 h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.058-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z" />
                    </svg>
                    View Full Email
                  </Button>
                </div>
              </div>
            )}
          </DialogContent>
        </Dialog>
      )}

      {/* Draft Dialog */}
      <Dialog open={isDraftDialogOpen} onOpenChange={setIsDraftDialogOpen}>
        <DialogContent className="max-w-xs sm:max-w-2xl overflow-y-auto max-h-[calc(100vh-4rem)]">
          <DialogHeader>
            <DialogTitle>Review Email Draft</DialogTitle>
            <DialogDescription>
              Review and edit the AI-generated draft before approving for sending.
            </DialogDescription>
          </DialogHeader>
          {draftError ? (
            <div className="space-y-4 py-4 text-center">
              <AlertTriangle className="h-6 w-6 text-destructive mx-auto" />
              <h3 className="text-sm font-semibold text-destructive">Draft Error</h3>
              <p className="text-sm text-muted-foreground">{draftError}</p>
              <div className="flex justify-end">
                <button
                  type="button"
                  className="inline-flex items-center justify-center rounded-md text-sm font-medium ring-offset-background transition-colors hover:bg-muted/80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 h-10 px-4 py-2"
                  onClick={() => {
                    setDraftError(null);
                    setIsDraftDialogOpen(false);
                  }}
                >
                  Close
                </button>
              </div>
            </div>
          ) : isDraftLoading && !draftData ? (
            <div className="space-y-4 py-4 text-center">
              <Loader2 className="h-6 w-6 animate-spin mx-auto text-muted-foreground" />
              <p className="text-sm text-muted-foreground">Generating draft...</p>
            </div>
          ) : draftData ? (
            <form>
              <div className="space-y-4 py-4">
                <div className="space-y-1">
                  <label htmlFor="draft-recipient" className="text-sm font-medium">To</label>
                  <input
                    id="draft-recipient"
                    value={draftData.recipient}
                    onChange={handleEditDraftWrapper('recipient')}
                    disabled
                    className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background file:border-0 file:bg-transparent file:text-sm file:font-medium placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50 bg-muted"
                  />
                </div>
                <div className="space-y-1">
                  <label htmlFor="draft-subject" className="text-sm font-medium">Subject</label>
                  <input
                    id="draft-subject"
                    value={draftData.subject}
                    onChange={handleEditDraftWrapper('subject')}
                    className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background file:border-0 file:bg-transparent file:text-sm file:font-medium placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
                  />
                </div>
                <div className="space-y-1">
                  <label htmlFor="draft-body" className="text-sm font-medium">Body</label>
                  <textarea
                    id="draft-body"
                    value={draftData.body}
                    onChange={handleEditDraftWrapper('body')}
                    rows={10}
                    className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background file:border-0 file:bg-transparent file:text-sm file:font-medium placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
                  />
                </div>
                {draftData.body_html && (
                  <div className="space-y-1">
                    <label htmlFor="draft-body-html" className="text-sm font-medium">HTML Body (optional)</label>
                    <textarea
                      id="draft-body-html"
                      value={draftData.body_html}
                      onChange={handleEditDraftWrapper('body_html')}
                      rows={5}
                      className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background file:border-0 file:bg-transparent file:text-sm file:font-medium placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
                    />
                  </div>
                )}
                {draftData.thread_id && (
                  <p className="text-xs text-muted-foreground">
                    Replying to thread: {draftData.thread_id}
                  </p>
                )}
              </div>
              <div className="flex gap-2 flex-wrap justify-end">
                <button type="button" className="inline-flex items-center justify-center rounded-md text-sm font-medium ring-offset-background transition-colors hover:bg-muted/80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:pointer-events-none disabled:opacity-50 border border-input bg-background hover:bg-accent hover:text-accent-foreground h-10 px-4 py-2" onClick={() => setIsDraftDialogOpen(false)}>
                  Cancel
                </button>
                {!draftApproved ? (
                  <button type="button" className="inline-flex items-center justify-center rounded-md text-sm font-medium ring-offset-background transition-colors hover:bg-primary/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:pointer-events-none disabled:opacity-50 bg-primary text-primary-foreground hover:bg-primary/90 h-10 px-4 py-2" disabled={isDraftLoading} onClick={handleApproveDraft}>
                    {isDraftLoading ? (
                      <>
                        <svg className="mr-2 h-4 w-4 animate-spin" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 4v15.5A2.5 2.5 0 006.5 19H15" />
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 2v13.5A2.5 2.5 0 006.5 19H15" />
                        </svg>
                        Approving...
                      </>
                    ) : (
                      'Approve Draft'
                    )}
                  </button>
                ) : (
                  <button type="button" className="inline-flex items-center justify-center rounded-md text-sm font-medium ring-offset-background transition-colors hover:bg-destructive/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:pointer-events-none disabled:opacity-50 bg-destructive text-destructive-foreground hover:bg-destructive/90 h-10 px-4 py-2" disabled={isDraftSending || draftData?.status === 'send_unknown'} onClick={handleSendDraft}>
                    {isDraftSending ? (
                      <>
                        <svg className="mr-2 h-4 w-4 animate-spin" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 4v15.5A2.5 2.5 0 006.5 19H15" />
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 2v13.5A2.5 2.5 0 006.5 19H15" />
                        </svg>
                        Sending...
                      </>
                    ) : draftData?.status === 'send_unknown' ? (
                      'Send outcome unknown'
                    ) : (
                      'Send Approved Draft'
                    )}
                  </button>
                )}
              </div>
            </form>
          ) : null}
        </DialogContent>
      </Dialog>
    </div>
  );
}