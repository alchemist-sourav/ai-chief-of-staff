
'use client';

import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { api } from '@/lib/api';
import { useState, useEffect, useCallback } from 'react';
import { Loader2, RefreshCw, Monitor } from 'lucide-react';
import { cn, formatDateTime } from '@/lib/utils';
import { toast } from 'sonner';
import type { N8NStatusResponse, N8NWorkflowInfo, AutomationHistoryItem } from '@/types/api';

const EXECUTION_STATUS_COLORS: Record<string, string> = {
  PENDING: 'bg-amber-100 text-amber-800 dark:bg-amber-900/30 dark:text-amber-400',
  APPROVED: 'bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-400',
  EXECUTING: 'bg-purple-100 text-purple-800 dark:bg-purple-900/30 dark:text-purple-400',
  EXECUTED: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-400',
  ACCEPTED: 'bg-cyan-100 text-cyan-800 dark:bg-cyan-900/30 dark:text-cyan-400',
  COMPLETED: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-400',
  REJECTED: 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400',
  FAILED: 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400',
  UNKNOWN: 'bg-slate-100 text-slate-800 dark:bg-slate-900/30 dark:text-slate-400',
};

const EXECUTION_STATUS_LABELS: Record<string, string> = {
  PENDING: 'Waiting for Approval',
  APPROVED: 'Approved',
  EXECUTING: 'Running',
  EXECUTED: 'Completed',
  ACCEPTED: 'Accepted by n8n',
  COMPLETED: 'Completed',
  REJECTED: 'Rejected',
  FAILED: 'Failed',
  UNKNOWN: 'Outcome Unknown',
};

export default function AutomationsPage() {
  const [status, setStatus] = useState<N8NStatusResponse | null>(null);
  const [workflows, setWorkflows] = useState<N8NWorkflowInfo[]>([]);
  const [history, setHistory] = useState<AutomationHistoryItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isLoadingStatus, setIsLoadingStatus] = useState(false);

  const fetchStatus = useCallback(async () => {
    setIsLoadingStatus(true);
    try {
      const data = await api.getAutomationsStatus();
      setStatus(data);
      setWorkflows(data.workflows);
    } catch (error) {
      console.error('Failed to fetch n8n status:', error);
      toast.error('Failed to load n8n status');
    } finally {
      setIsLoadingStatus(false);
    }
  }, []);

  const fetchHistory = useCallback(async () => {
    try {
      const data = await api.getAutomationHistory({ page: 1, page_size: 50 });
      setHistory(data.items);
    } catch (error) {
      console.error('Failed to fetch automation history:', error);
      toast.error('Failed to load automation history');
    } finally {
      setIsLoading(false);
    }
  }, []);

  const handleRefresh = useCallback(async () => {
    await fetchStatus();
    await fetchHistory();
  }, [fetchStatus, fetchHistory]);

  useEffect(() => {
    fetchStatus();
    fetchHistory();
  }, [fetchStatus, fetchHistory]);

  const isN8nAvailable = status?.enabled && status?.configured;

  if (!status) {
    return (
      <div className="flex items-center justify-center h-[calc(100vh-4rem)]">
        <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">Automations</h1>
          <p className="text-muted-foreground mt-1">
            Monitor n8n workflow orchestration and execution history.
          </p>
        </div>

        <div className="flex items-center gap-3">
          <Badge variant="outline" className={cn(
            isN8nAvailable
              ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-400'
              : 'bg-slate-100 text-slate-800 dark:bg-slate-900/30 dark:text-slate-400'
          )}>
            {isN8nAvailable ? 'n8n Connected' : 'n8n Not Configured'}
          </Badge>
          <Button
            variant="outline"
            size="sm"
            onClick={handleRefresh}
            disabled={isLoadingStatus}
          >
            {isLoadingStatus ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <RefreshCw className="mr-2 h-4 w-4" />}
            Refresh
          </Button>
        </div>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>n8n Integration Status</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid gap-4 md:grid-cols-3">
            <Card className="p-4">
              <CardHeader>
                <CardTitle className="text-sm">Enabled</CardTitle>
              </CardHeader>
              <CardContent>
                <div className="flex items-center gap-2">
                  {status.enabled ? (
                    <span className="text-emerald-600 dark:text-emerald-400 font-medium">Yes</span>
                  ) : (
                    <span className="text-muted-foreground font-medium">No</span>
                  )}
                </div>
                <p className="text-xs text-muted-foreground mt-1">
                  {status.enabled ? 'Integration is enabled.' : 'Enable N8N_ENABLED=true to allow workflow status.'}
                </p>
              </CardContent>
            </Card>
            <Card className="p-4">
              <CardHeader>
                <CardTitle className="text-sm">Configured</CardTitle>
              </CardHeader>
              <CardContent>
                <div className="flex items-center gap-2">
                  {status.configured ? (
                    <span className="text-emerald-600 dark:text-emerald-400 font-medium">Yes</span>
                  ) : (
                    <span className="text-muted-foreground font-medium">No</span>
                  )}
                </div>
                <p className="text-xs text-muted-foreground mt-1">
                  {status.base_url_configured ? 'Base URL configured.' : 'Set N8N_BASE_URL to connect to your n8n instance.'}
                </p>
              </CardContent>
            </Card>
            <Card className="p-4">
              <CardHeader>
                <CardTitle className="text-sm">Workflows</CardTitle>
              </CardHeader>
              <CardContent>
                <div className="flex items-center gap-2">
                  <Monitor className="h-4 w-4" />
                  <span className="font-medium">{status.enabled_workflow_count} enabled</span>
                </div>
                <p className="text-xs text-muted-foreground mt-1">
                  {status.workflow_count} total workflow(s) registered.
                </p>
              </CardContent>
            </Card>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Available Workflows</CardTitle>
        </CardHeader>
        <CardContent>
          {!isN8nAvailable ? (
            <div className="flex items-center justify-center py-12 text-muted-foreground">
              <p>Configure n8n to see available workflows.</p>
            </div>
          ) : workflows.length === 0 ? (
            <div className="flex items-center justify-center py-12 text-muted-foreground">
              <p>No enabled workflows found.</p>
            </div>
          ) : (
            <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
              {workflows.map((workflow) => (
                <Card key={workflow.id}>
                  <CardHeader>
                    <CardTitle className="text-base font-medium">{workflow.name}</CardTitle>
                    <p className="text-sm text-muted-foreground line-clamp-2">{workflow.description}</p>
                  </CardHeader>
                  <CardContent className="pt-2">
                    <span className="text-xs font-mono text-muted-foreground">{workflow.id}</span>
                  </CardContent>
                </Card>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Execution History</CardTitle>
        </CardHeader>
        <CardContent>
          <div className="rounded-md border">
            {isLoading ? (
              <div className="flex items-center justify-center py-12">
                <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
              </div>
            ) : history.length === 0 ? (
              <div className="flex items-center justify-center py-12 text-muted-foreground">
                <p>No automation executions yet.</p>
              </div>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-[20%]">Workflow</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead className="w-[20%]">Created</TableHead>
                    <TableHead className="w-[20%]">Executed</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {history.map((item) => (
                    <TableRow key={item.request_id}>
                      <TableCell>
                        <div>
                          <p className="font-medium">{item.workflow_name}</p>
                          <p className="text-xs text-muted-foreground font-mono">{item.workflow_id}</p>
                        </div>
                      </TableCell>
                      <TableCell>
                        <Badge variant="outline" className={cn(
                          EXECUTION_STATUS_COLORS[item.status] || EXECUTION_STATUS_COLORS.UNKNOWN
                        )}>
                          {EXECUTION_STATUS_LABELS[item.status] || item.status}
                        </Badge>
                        {item.execution_status && item.execution_status !== item.status && (
                          <span className="ml-2 text-xs font-medium">
                            ({EXECUTION_STATUS_LABELS[item.execution_status] || item.execution_status})
                          </span>
                        )}
                      </TableCell>
                      <TableCell>{formatDateTime(item.created_at)}</TableCell>
                      <TableCell>
                        {item.executed_at ? formatDateTime(item.executed_at) : '-'}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
