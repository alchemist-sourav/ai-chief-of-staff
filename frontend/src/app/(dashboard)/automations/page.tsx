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
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter, DialogDescription } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { Separator } from '@/components/ui/separator';
import { cn } from '@/lib/utils';
import { api } from '@/lib/api';
import { useState, useEffect, useCallback } from 'react';
import { Loader2, Mic, CheckCircle, XCircle, AlertTriangle, RefreshCw, Monitor, Plus, Rocket, Link, ChevronDown, ChevronUp } from 'lucide-react';
import { formatDateTime } from '@/lib/utils';
import { toast } from 'sonner';
import type { N8NStatusResponse, N8NWorkflowInfo, AutomationHistoryItem, TriggerN8NWorkflowRequest } from '@/types/api';

type WorkflowStatus = 'PENDING' | 'APPROVED' | 'EXECUTING' | 'EXECUTED' | 'REJECTED' | 'FAILED' | 'ACCEPTED' | 'COMPLETED' | 'UNKNOWN';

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

interface WorkflowSchemaField {
  name: string;
  type: 'string' | 'number' | 'boolean' | 'date' | 'email' | 'select' | 'multi-select';
  label: string;
  description?: string;
  required?: boolean;
  default?: any;
  options?: string[];
}

interface WorkflowSchema {
  name: string;
  description: string;
  fields: WorkflowSchemaField[];
}

interface TriggerProposal {
  id: string;
  workflow_name: string;
  natural_instruction: string;
  structured_payload: Record<string, any>;
  human_readable_summary: string;
  created_at: string;
}

export default function AutomationsPage() {
  const [status, setStatus] = useState<N8NStatusResponse | null>(null);
  const [workflows, setWorkflows] = useState<N8NWorkflowInfo[]>([]);
  const [history, setHistory] = useState<AutomationHistoryItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isLoadingStatus, setIsLoadingStatus] = useState(false);
  const [selectedWorkflow, setSelectedWorkflow] = useState<N8NWorkflowInfo | null>(null);
  const [isTriggerDialogOpen, setIsTriggerDialogOpen] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [triggerInput, setTriggerInput] = useState('');
  const [workflowInput, setWorkflowInput] = useState<Record<string, string>>({});
  const [triggerReason, setTriggerReason] = useState('');
  const [proposal, setProposal] = useState<TriggerProposal | null>(null);
  const [isGenerating, setIsGenerating] = useState(false);
  const [showJsonView, setShowJsonView] = useState(false);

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

  const handleTriggerWorkflow = async (workflow: N8NWorkflowInfo) => {
    setSelectedWorkflow(workflow);
    setTriggerInput('');
    setWorkflowInput({});
    setTriggerReason('');
    setIsTriggerDialogOpen(true);
    setProposal(null);
    setIsGenerating(false);
  };

  const handleSubmitTrigger = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedWorkflow) return;
    const hasStructuredInput = Object.values(workflowInput).some((value) => value.trim());
    if (!triggerInput.trim() && !hasStructuredInput) {
      toast.error('Enter an instruction or fill in the workflow fields');
      return;
    }

    setIsSubmitting(true);
    let generatedProposal: TriggerProposal | null = null;
    try {
      // Generate the structured proposal from natural language
      const result = await api.generateWorkflowProposal({
        workflow_id: selectedWorkflow.id,
        natural_instruction: triggerInput.trim(),
        input: Object.fromEntries(
          Object.entries(workflowInput).filter(([, value]) => value.trim()).map(([key, value]) => [key, value.trim()])
        ),
        reason: triggerReason.trim() || 'User requested workflow execution',
      });

      generatedProposal = {
        id: selectedWorkflow.id,
        workflow_name: result.workflow_name,
        natural_instruction: result.natural_instruction,
        structured_payload: result.structured_payload,
        human_readable_summary: result.human_readable_summary,
        created_at: new Date().toISOString(),
      };
      setProposal(generatedProposal);
    } catch (error) {
      console.error('Failed to generate proposal:', error);
      let message = 'Failed to generate proposal';
      if (error && typeof error === 'object' && 'response' in error) {
        const axiosError = error as { response?: { data?: { detail?: string } } };
        message = axiosError.response?.data?.detail || message;
      } else if (error instanceof Error) {
        message = error.message;
      }
      toast.error(message);
      setIsSubmitting(false);
      return;
    }

    // Use the newly generated proposal directly (avoid stale React state)
    if (generatedProposal) {
      try {
        const requestData: TriggerN8NWorkflowRequest = {
          input: generatedProposal.structured_payload,
          reason: triggerReason.trim() || `Natural language: ${generatedProposal.natural_instruction}`,
        };

        await api.requestWorkflowTrigger(selectedWorkflow.id, requestData);
        toast.success(`Proposal created for '${selectedWorkflow.name}'. Approval required.`);
        setIsTriggerDialogOpen(false);
        setSelectedWorkflow(null);
        setProposal(null);
        setIsSubmitting(false);
        fetchHistory();
      } catch (error) {
        console.error('Failed to create workflow proposal:', error);
        let message = 'Failed to create workflow proposal';
        if (error && typeof error === 'object' && 'response' in error) {
          const axiosError = error as { response?: { data?: { detail?: string } } };
          message = axiosError.response?.data?.detail || message;
        } else if (error instanceof Error) {
          message = error.message;
        }
        toast.error(message);
        setIsSubmitting(false);
      }
    } else {
      toast.error('No proposal generated from instruction');
      setIsSubmitting(false);
    }
  };

  const handleClear = () => {
    setTriggerInput('');
    setWorkflowInput({});
    setTriggerReason('');
    setProposal(null);
    setIsGenerating(false);
  };

  const statusOptions = [
    { label: 'PENDING', value: 'PENDING' },
    { label: 'APPROVED', value: 'APPROVED' },
    { label: 'EXECUTING', value: 'EXECUTING' },
    { label: 'EXECUTED', value: 'EXECUTED' },
    { label: 'REJECTED', value: 'REJECTED' },
    { label: 'FAILED', value: 'FAILED' },
    { label: 'ACCEPTED', value: 'ACCEPTED' },
    { label: 'COMPLETED', value: 'COMPLETED' },
    { label: 'UNKNOWN', value: 'UNKNOWN' },
  ];

  const renderStatusBadge = (status: string) => (
    <Badge variant="outline" className={cn(
      EXECUTION_STATUS_COLORS[status] || EXECUTION_STATUS_COLORS.UNKNOWN
    )}>
      {EXECUTION_STATUS_LABELS[status] || status}
    </Badge>
  );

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
            Propose, approve, and track n8n workflow executions through human-in-the-loop authorization.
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

      {/* Status Card */}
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
                  {status.enabled ? 'Integration is enabled.' : 'Enable N8N_ENABLED=true to allow workflow triggers.'}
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

      {/* Workflow Catalogue */}
      <Card>
        <CardHeader>
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
            <CardTitle>Available Workflows</CardTitle>
            {isN8nAvailable && workflows.length > 0 && (
              <Button onClick={() => handleTriggerWorkflow(workflows[0])} disabled={isSubmitting}>
                <Plus className="mr-2 h-4 w-4" />
                Trigger Workflow
              </Button>
            )}
          </div>
        </CardHeader>
        <CardContent>
          {!isN8nAvailable ? (
            <div className="flex items-center justify-center py-12 text-muted-foreground">
              <p>Configure n8n to see available workflows.</p>
            </div>
          ) : workflows.length === 0 ? (
            <div className="flex items-center justify-center py-12 text-muted-foreground">
              <p>No enabled workflows found. Add workflows to N8N_WORKFLOWS_JSON in your backend configuration.</p>
            </div>
          ) : (
            <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
              {workflows.map((workflow) => (
                <Card key={workflow.id} className="group hover:border-primary/50 transition-border">
                  <CardHeader>
                    <div className="flex items-center justify-between">
                      <CardTitle className="text-base font-medium">{workflow.name}</CardTitle>
                      <Button
                        variant="ghost"
                        size="icon"
                        onClick={(e) => {
                          e.stopPropagation();
                          handleTriggerWorkflow(workflow);
                        }}
                        disabled={isSubmitting}
                      >
                        <Rocket className="h-4 w-4" />
                      </Button>
                    </div>
                    <p className="text-sm text-muted-foreground line-clamp-2">{workflow.description}</p>
                  </CardHeader>
                  <CardContent className="flex items-center justify-between pt-2">
                    <div className="flex items-center gap-1">
                      <span className="text-xs font-mono text-muted-foreground">{workflow.id}</span>
                    </div>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={(e) => {
                        e.stopPropagation();
                        handleTriggerWorkflow(workflow);
                      }}
                      disabled={isSubmitting}
                    >
                      Trigger
                    </Button>
                  </CardContent>
                </Card>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Execution History */}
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
                <p>No automation executions yet. Trigger a workflow to get started.</p>
              </div>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-[20%]">Workflow</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead className="w-[20%]">Created</TableHead>
                    <TableHead className="w-[20%]">Executed</TableHead>
                    <TableHead className="w-[60px] text-right">Details</TableHead>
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
                        {item.executed_at ? formatDateTime(item.executed_at) : '—'}
                      </TableCell>
                      <TableCell className="text-right">
                        <Button
                          variant="ghost"
                          size="icon"
                          onClick={() => {
                            // Navigate to the approvals page for this request
                          }}
                        >
                          <Link className="h-4 w-4" />
                        </Button>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </div>
        </CardContent>
      </Card>

      {/* Trigger Dialog */}
      <Dialog open={isTriggerDialogOpen} onOpenChange={setIsTriggerDialogOpen}>
        <DialogContent className="w-[calc(100vw-1.5rem)] max-w-xl max-h-[85vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>Trigger Workflow</DialogTitle>
            <DialogDescription>
              Propose triggering <strong>{selectedWorkflow?.name}</strong>. Requires approval before execution.
            </DialogDescription>
          </DialogHeader>
          {selectedWorkflow && (
            <>
              <form onSubmit={handleSubmitTrigger}>
              <div className="space-y-4 py-4">
                <div className="space-y-1">
                  <Label htmlFor="workflow-name">Workflow</Label>
                  <Input
                    id="workflow-name"
                    value={selectedWorkflow.name}
                    readOnly
                    className="bg-muted"
                  />
                  <p className="text-xs text-muted-foreground">{selectedWorkflow.description}</p>
                </div>

                {Object.entries(selectedWorkflow.parameters?.properties ?? {}).map(([fieldName, field]) => {
                  const required = selectedWorkflow.parameters?.required?.includes(fieldName) ?? false;
                  const label = field.title || fieldName.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());
                  return (
                    <div className="space-y-1" key={fieldName}>
                      <Label htmlFor={`workflow-field-${fieldName}`}>
                        {label}{required ? ' *' : ''}
                      </Label>
                      <Input
                        id={`workflow-field-${fieldName}`}
                        type={field.format === 'email' ? 'email' : 'text'}
                        value={workflowInput[fieldName] ?? String(field.default ?? '')}
                        onChange={(event) => setWorkflowInput((current) => ({
                          ...current,
                          [fieldName]: event.target.value,
                        }))}
                        placeholder={field.description || `Enter ${label.toLowerCase()}`}
                        required={required}
                        disabled={isSubmitting || isGenerating}
                      />
                      {field.description && (
                        <p className="text-xs text-muted-foreground">{field.description}</p>
                      )}
                    </div>
                  );
                })}

                {/* Natural Language Input Section */}
                <div className="space-y-1">
                  <Label htmlFor="workflow-input">Natural Language Instruction (optional when fields are filled)</Label>
                  <Textarea
                    id="workflow-input"
                    value={triggerInput}
                    onChange={(e) => setTriggerInput(e.target.value)}
                    placeholder='Describe the workflow you want to trigger in natural language. Example: "Prepare my daily productivity summary with completed tasks, pending tasks, upcoming deadlines, and project updates. Send it to my connected Gmail account."'
                    rows={4}
                    className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background file:border-0 file:bg-transparent file:text-sm file:font-medium placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
                    disabled={isSubmitting || isGenerating}
                  />
                  <p className="text-xs text-muted-foreground">
                    Describe the workflow you want to trigger in natural language. The AI will extract the required parameters and create a structured payload.
                  </p>
                </div>

                {/* Reason Section */}
                <div className="space-y-1">
                  <Label htmlFor="workflow-reason">Reason (optional)</Label>
                  <Textarea
                    id="workflow-reason"
                    value={triggerReason}
                    onChange={(e) => setTriggerReason(e.target.value)}
                    placeholder="Why are you proposing this workflow?"
                    rows={3}
                    disabled={isSubmitting || isGenerating}
                  />
                </div>

                {/* AI Processing Indicator */}
                {isGenerating && (
                  <div className="bg-amber-50 dark:bg-amber-900/20 p-3 rounded-md border border-amber-200 dark:border-amber-800">
                    <p className="text-xs font-medium text-amber-800 dark:text-amber-200">AI is analyzing your instruction...</p>
                  </div>
                )}

                {/* Generated Proposal Preview */}
                {proposal && !showJsonView && (
                  <div className="bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-800 rounded-lg p-3 mt-3">
                    <p className="text-xs font-medium text-blue-800 dark:text-blue-200 mb-2">
                      AI Generated Proposal:
                    </p>
                    <div className="text-xs text-blue-700 dark:text-blue-300 line-clamp-4">
                      {proposal.human_readable_summary}
                    </div>
                    <Button
                      variant="link"
                      size="sm"
                      onClick={() => setShowJsonView(true)}
                      className="text-xs text-blue-600 dark:text-blue-400 underline mt-2">
                        Show structured JSON
                    </Button>
                  </div>
                )}

                {/* Structured JSON View */}
                {proposal && showJsonView && (
                  <div className="mt-3">
                    <p className="text-xs font-medium">Structured Payload:</p>
                    <div className="bg-muted p-3 rounded-md mt-2 overflow-x-auto">
                      <pre className="text-xs text-muted-foreground break-all">{JSON.stringify(proposal.structured_payload, null, 2)}</pre>
                    </div>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setShowJsonView(false)}
                      className="text-xs mt-2">
                        Hide JSON
                      </Button>
                      <Button
                        variant="link"
                        size="sm"
                        onClick={() => {
                          navigator.clipboard.writeText(JSON.stringify(proposal.structured_payload, null, 2));
                          toast.success('Payload copied to clipboard');
                        }}
                        className="text-xs mt-2 ml-2 text-primary">
                          Copy to clipboard
</Button>
                    </div>
                  )}
                {/* Fallback: instruction hint */}
                {!proposal && !showJsonView && triggerInput.trim() && (
                  <p className="text-xs text-muted-foreground mt-2">
                    AI is analyzing your instruction. The structured payload will appear here after generation.
                  </p>
                )}

                {showJsonView && !proposal && triggerInput.trim() && (
                  <p className="text-xs text-muted-foreground mt-2">
                    No proposal generated. The input will be sent as raw JSON if submitted.
                  </p>
                )}

                {showJsonView && !proposal && !triggerInput.trim() && (
                  <p className="text-xs text-muted-foreground mt-2">
                    No input provided.
                  </p>
                )}

                <div className="bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800 rounded-lg p-3 mt-3">
                  <p className="text-xs font-medium text-amber-800 dark:text-amber-200">How it works</p>
                  <p className="text-xs text-amber-700 dark:text-amber-300 mt-1">
                    1. Enter a natural language instruction describing the workflow you want to trigger.{' '}
                    2. The AI extracts the required parameters and generates a structured payload.{' '}
                    3. A pending approval request is created with the structured payload.{' '}
                    4. After approval, visit the Approvals page to authorize execution.{' '}
                    5. The workflow is triggered server-side with the validated parameters.
                  </p>
                </div>
              </div>

              <DialogFooter>
                <Button type="button" variant="outline" onClick={handleClear} disabled={isSubmitting || isGenerating}>
                  Cancel
                </Button>
                <Button
                  type="submit"
                  disabled={isSubmitting || isGenerating || !selectedWorkflow || (!triggerInput.trim() && !Object.values(workflowInput).some((value) => value.trim()))}
                >
                  {isSubmitting ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : ''}
                  {isGenerating ? 'Generating Proposal' : 'Create Proposal'}
                </Button>
              </DialogFooter>
            </form>
          </>
        )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
