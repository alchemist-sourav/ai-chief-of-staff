'use client';

import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter, DialogDescription } from '@/components/ui/dialog';
import { Textarea } from '@/components/ui/textarea';
import { Separator } from '@/components/ui/separator';
import { FileCheck, AlertCircle, CheckCircle, XCircle, Clock, Loader2, Eye, MessageSquare } from 'lucide-react';
import { useState, useEffect, useCallback } from 'react';
import { cn, getApprovalStatusColor, formatDateTime } from '@/lib/utils';
import { api } from '@/lib/api';
import type { ApprovalRequest, ApprovalExecutionResult } from '@/types/api';
import { toast } from 'sonner';
import {
  canDecideApproval,
  getApprovalActionTypeBadgeClass,
  getApprovalActionTypeLabel,
  isRetiredApprovalActionType,
} from '@/lib/approvals';

type ApprovalStatus = 'PENDING' | 'APPROVED' | 'EXECUTING' | 'EXECUTED' | 'REJECTED' | 'FAILED';

export default function ApprovalsPage() {
  const [approvals, setApprovals] = useState<ApprovalRequest[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState('');
  const [selectedApproval, setSelectedApproval] = useState<ApprovalRequest | null>(null);
  const [isDialogOpen, setIsDialogOpen] = useState(false);
  const [comment, setComment] = useState('');
  const [action, setAction] = useState<'approve' | 'reject' | 'send' | null>(null);
  const [isActionLoading, setIsActionLoading] = useState(false);
  const [showTechnicalDetails, setShowTechnicalDetails] = useState(false);

  const fetchApprovals = useCallback(async () => {
    try {
      const data = await api.getApprovals({ status: statusFilter || undefined, limit: 50 });
      setApprovals(data);
    } catch (error) {
      console.error('Failed to fetch approvals:', error);
      toast.error('Failed to load approvals');
    } finally {
      setIsLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    fetchApprovals();
  }, [fetchApprovals]);

  const filteredApprovals = approvals.filter((a) => !statusFilter || a.status === statusFilter);

  const openDetailDialog = (approval: ApprovalRequest) => {
    setSelectedApproval(approval);
    setComment('');
    setAction(null);
    setIsDialogOpen(true);
  };

  const handleAction = async (type: 'approve' | 'reject') => {
    if (!selectedApproval) return;
    const approvalId = selectedApproval.id;
    setAction(type);
    setIsActionLoading(true);
    try {
      let result: ApprovalExecutionResult | ApprovalRequest;
      if (type === 'approve') {
        result = await api.approveApproval(approvalId, comment);
      } else {
        result = await api.rejectApproval(approvalId, comment);
      }
      if (type === 'approve' && selectedApproval.action_type === 'SEND_EMAIL') {
        setSelectedApproval(result as ApprovalRequest);
        toast.success('Email approved. It has not been sent.');
        fetchApprovals();
      } else {
        toast.success(type === 'approve' ? 'Action approved and executed' : 'Action rejected');
        setIsDialogOpen(false);
        setSelectedApproval(null);
        fetchApprovals();
      }
    } catch (error) {
      console.error(`Failed to ${type} approval:`, error);
      let message = `Failed to ${type} approval`;
      if (error && typeof error === 'object' && 'response' in error) {
        const axiosError = error as { response?: { data?: { detail?: string } } };
        message = axiosError.response?.data?.detail || message;
      } else if (error instanceof Error) {
        message = error.message;
      }
      // Refresh the latest approval record after a failed decision so the UI
      // never retains a stale PENDING state after the backend transitioned the
      // request (e.g. to FAILED) or rejected the transition.
      try {
        const latestApproval = await api.getApproval(approvalId);
        setSelectedApproval(latestApproval);
        fetchApprovals();
      } catch (refreshError) {
        console.error('Failed to refresh approval after action error:', refreshError);
      }
      toast.error(message);
    } finally {
        setIsActionLoading(false);
        setAction(null);
    }
  }

  const selectedIsRetired = selectedApproval
    ? isRetiredApprovalActionType(selectedApproval.action_type)
    : false;
  const selectedCanDecide = selectedApproval ? canDecideApproval(selectedApproval) : false;
  const selectedCanSend = Boolean(selectedApproval && selectedApproval.action_type === 'SEND_EMAIL' && selectedApproval.status === 'APPROVED');

  const handleSendApprovedEmail = async () => {
    if (!selectedApproval || !selectedCanSend || isActionLoading) return;
    const approvalId = selectedApproval.id;
    setAction('send');
    setIsActionLoading(true);
    try {
      await api.sendApprovedEmail(approvalId);
      toast.success('Email sent successfully');
      setIsDialogOpen(false);
      setSelectedApproval(null);
      await fetchApprovals();
    } catch (error) {
      let message = 'Failed to send email. Check the approval status before retrying.';
      if (error && typeof error === 'object' && 'response' in error) {
        const axiosError = error as { response?: { data?: { detail?: string } } };
        message = axiosError.response?.data?.detail || message;
      } else if (error instanceof Error) {
        message = error.message;
      }
      try {
        const latestApproval = await api.getApproval(approvalId);
        setSelectedApproval(latestApproval);
        await fetchApprovals();
      } catch (refreshError) {
        console.error('Failed to refresh approval after send error:', refreshError);
      }
      toast.error(message);
    } finally {
      setIsActionLoading(false);
      setAction(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">Approvals</h1>
          <p className="text-muted-foreground mt-1">Review and authorize pending actions</p>
        </div>
        <div className="flex items-center gap-2">
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="h-10 px-3 py-2 text-sm border border-input bg-background rounded-md"
            disabled={isLoading}
          >
            <option value="">All Statuses</option>
            <option value="PENDING">Pending</option>
            <option value="APPROVED">Approved</option>
            <option value="EXECUTING">Executing</option>
            <option value="EXECUTED">Executed</option>
            <option value="REJECTED">Rejected</option>
            <option value="FAILED">Failed</option>
          </select>
        </div>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Approval Requests</CardTitle>
        </CardHeader>
        <CardContent>
          <div className="rounded-md border">
            {isLoading ? (
              <div className="flex items-center justify-center py-12">
                <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
              </div>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-[20%]">Action Type</TableHead>
                    <TableHead>Summary</TableHead>
                    <TableHead className="w-[15%]">Status</TableHead>
                    <TableHead className="w-[15%]">Created</TableHead>
                    <TableHead className="w-[60px] text-right">Actions</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {filteredApprovals.length === 0 ? (
                    <TableRow>
                      <TableCell colSpan={5} className="text-center py-8 text-muted-foreground">
                        No approval requests found.
                      </TableCell>
                    </TableRow>
                  ) : (
                    filteredApprovals.map((approval) => (
                      <TableRow key={approval.id}>
                        <TableCell>
                          <Badge variant="outline" className={getApprovalActionTypeBadgeClass(approval.action_type)}>
                            {getApprovalActionTypeLabel(approval.action_type)}
                          </Badge>
                        </TableCell>
                        <TableCell className="max-w-[300px] truncate">{approval.summary}</TableCell>
                        <TableCell>
                          <Badge variant="outline" className={getApprovalStatusColor(approval.status)}>
                            {approval.status}
                          </Badge>
                        </TableCell>
                        <TableCell>{formatDateTime(approval.created_at)}</TableCell>
                        <TableCell className="text-right">
                          <Button variant="ghost" size="icon" onClick={() => openDetailDialog(approval)} disabled={isActionLoading}>
                            <Eye className="h-4 w-4" />
                          </Button>
                        </TableCell>
                      </TableRow>
                    ))
                  )}
                </TableBody>
              </Table>
            )}
          </div>
        </CardContent>
      </Card>

      <Dialog open={isDialogOpen} onOpenChange={setIsDialogOpen}>
        <DialogContent className="max-w-2xl">
          <DialogHeader>
            <DialogTitle>Approval Request</DialogTitle>
            <DialogDescription>Review the details and make a decision</DialogDescription>
          </DialogHeader>
          {selectedApproval && (
            <div className="space-y-4 py-4">
              {selectedIsRetired && (
                <div className="rounded-md border border-gray-300 bg-gray-50 p-3 text-gray-700 dark:border-gray-700 dark:bg-gray-900/40 dark:text-gray-300">
                  <p className="text-sm font-medium">Legacy action — removed from the system</p>
                  <p className="mt-1 text-xs">
                    This historical <span className="font-mono">{selectedApproval.action_type}</span> request
                    is retained for audit purposes only. It cannot be approved, retried, or executed.
                  </p>
                </div>
              )}
              <div className="grid gap-4 grid-cols-2">
                <div className="space-y-1">
                  <p className="text-xs font-medium text-muted-foreground">Action Type</p>
                  <p className={cn('text-sm', !selectedIsRetired && 'font-mono')}>
                    {getApprovalActionTypeLabel(selectedApproval.action_type)}
                  </p>
                </div>
                <div className="space-y-1">
                  <p className="text-xs font-medium text-muted-foreground">Status</p>
                  <Badge variant="outline" className={getApprovalStatusColor(selectedApproval.status)}>
                    {selectedApproval.status}
                  </Badge>
                </div>
                <div className="space-y-1">
                  <p className="text-xs font-medium text-muted-foreground">Created</p>
                  <p>{formatDateTime(selectedApproval.created_at)}</p>
                </div>
                <div className="space-y-1">
                  <p className="text-xs font-medium text-muted-foreground">
                    {selectedApproval.resolved_at ? 'Resolved' : '—'}
                  </p>
                  <p>{selectedApproval.resolved_at ? formatDateTime(selectedApproval.resolved_at) : '—'}</p>
                </div>
              </div>
              <Separator />
              {selectedApproval.action_type === "SEND_EMAIL" && selectedApproval.status === "APPROVED" && (
                <div className="rounded-md border border-amber-300 bg-amber-50 p-3 text-amber-900 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-200">
                  <p className="text-sm font-medium">Approved — not sent</p>
                  <p className="mt-1 text-xs">Review the approved message details, then use Send Email as a separate action to deliver it.</p>
                </div>
              )}
              <div className="space-y-2">
                <p className="text-xs font-medium text-muted-foreground">Summary</p>
                <p className="text-sm line-clamp-4">{selectedApproval.summary}</p>
              </div>
              {/* Technical Details: Original JSON payload */}
              <div className="mt-3">
                <Button
                  variant="link"
                  size="sm"
                  onClick={() => setShowTechnicalDetails(!showTechnicalDetails)}
                  className="text-xs text-muted-foreground underline cursor-pointer">
                  {showTechnicalDetails ? "Hide technical details" : "Show technical details"}
                </Button>
                {showTechnicalDetails && (
                  <div className="mt-2 bg-muted p-3 rounded-md font-mono text-xs overflow-x-auto max-h-80">
                    <pre>{JSON.stringify(selectedApproval.proposed_payload, null, 2)}</pre>
                  </div>
                )}
              </div>
              {selectedApproval.user_comment && (
                <div className="space-y-2 bg-amber-50 dark:bg-amber-900/20 p-3 rounded-md border border-amber-200 dark:border-amber-800">
                  <p className="text-xs font-medium text-amber-800 dark:text-amber-200">User Comment</p>
                  <p className="text-sm">{selectedApproval.user_comment}</p>
                </div>
              )}
              {selectedApproval.execution_result && (
                <div className="space-y-2 bg-emerald-50 dark:bg-emerald-900/20 p-3 rounded-md border border-emerald-200 dark:border-emerald-800">
                  <p className="text-xs font-medium text-emerald-800 dark:text-emerald-200">Execution Result</p>
                  <div className="font-mono text-xs overflow-x-auto max-h-48">
                    <pre>{JSON.stringify(selectedApproval.execution_result, null, 2)}</pre>
                  </div>
                </div>
              )}
              {selectedApproval.error_message && (
                <div className="space-y-2 bg-red-50 dark:bg-red-900/20 p-3 rounded-md border border-red-200 dark:border-red-800">
                  <p className="text-xs font-medium text-red-800 dark:text-red-200">Error</p>
                  <p className="text-sm">{selectedApproval.error_message}</p>
                </div>
              )}

              {selectedCanDecide && (
                <>
                  <Separator />
                  <div className="space-y-2">
                    <p className="text-xs font-medium text-muted-foreground">Decision Comment (optional)</p>
                    <Textarea
                      value={comment}
                      onChange={(e) => setComment(e.target.value)}
                      placeholder="Add a comment for your decision..."
                      rows={3}
                      disabled={isActionLoading}
                    />
                  </div>
                </>
              )}
            </div>
          )}
          <DialogFooter>
            {selectedCanSend ? (
              <>
                <Button variant="outline" onClick={() => setIsDialogOpen(false)} disabled={isActionLoading}>Close</Button>
                <Button onClick={handleSendApprovedEmail} disabled={isActionLoading}>
                  <CheckCircle className="mr-2 h-4 w-4" />
                  {isActionLoading && action === 'send' ? 'Sending...' : 'Send Email'}
                </Button>
              </>
            ) : selectedCanDecide ? (
              <>
                <Button variant="outline" onClick={() => setIsDialogOpen(false)} disabled={isActionLoading}>
                  Close
                </Button>
                <Button variant="destructive" onClick={() => handleAction('reject')} disabled={isActionLoading}>
                  <XCircle className="mr-2 h-4 w-4" />
                  {isActionLoading ? 'Rejecting...' : 'Reject'}
                </Button>
                <Button onClick={() => handleAction('approve')} disabled={isActionLoading}>
                  <CheckCircle className="mr-2 h-4 w-4" />
                  {isActionLoading ? 'Approving...' : selectedApproval?.action_type === 'SEND_EMAIL' ? 'Approve (do not send)' : 'Approve'}
                </Button>
              </>
            ) : (
              <Button onClick={() => setIsDialogOpen(false)}>Close</Button>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}