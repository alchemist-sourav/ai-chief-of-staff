'use client';

import type { ReactNode } from 'react';
import Link from 'next/link';
import {
  ArrowRight,
  CalendarDays,
  CheckCircle2,
  ListChecks,
  Mail,
  ShieldAlert,
  Sparkles,
} from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { buttonVariants } from '@/components/ui/button';
import { cn, formatDate, getPriorityColor, getStatusColor } from '@/lib/utils';
import type { ToolCallInfo } from '@/types/api';

type Dict = Record<string, unknown>;

function isDict(value: unknown): value is Dict {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function asString(value: unknown): string | null {
  return typeof value === 'string' && value.trim().length > 0 ? value : null;
}

function humanizeAction(action: string | null): string {
  if (!action) return 'Approval request';
  const known: Record<string, string> = {
    DRAFT_EMAIL: 'Email draft',
    SEND_EMAIL: 'Email send',
    DELETE_TASK: 'Task deletion',
    SCHEDULE_EVENT: 'Calendar event',
    EXTERNAL_API_CALL: 'External action',
  };
  return (
    known[action] ??
    action
      .toLowerCase()
      .split('_')
      .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
      .join(' ')
  );
}

interface ResultCardProps {
  icon: typeof ListChecks;
  title: string;
  tone?: 'default' | 'warning';
  children: ReactNode;
  footer?: ReactNode;
}

function ResultCard({ icon: Icon, title, tone = 'default', children, footer }: ResultCardProps) {
  return (
    <div
      className={cn(
        'overflow-hidden rounded-xl border bg-background/70',
        tone === 'warning' && 'border-amber-300/60 dark:border-amber-500/30'
      )}
    >
      <div
        className={cn(
          'flex items-center gap-2 border-b px-3 py-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground',
          tone === 'warning'
            ? 'border-amber-300/60 bg-amber-50/70 text-amber-800 dark:border-amber-500/30 dark:bg-amber-900/20 dark:text-amber-300'
            : 'bg-muted/40'
        )}
      >
        <Icon className="h-3.5 w-3.5" />
        <span>{title}</span>
      </div>
      <div className="space-y-2 p-3">{children}</div>
      {footer}
    </div>
  );
}

function TaskCard({ task, title }: { task: Dict; title: string }) {
  const name = asString(task.title) ?? 'Untitled task';
  const priority = asString(task.priority);
  const status = asString(task.status);
  const dueDate = asString(task.due_date);
  const description = asString(task.description);

  return (
    <ResultCard icon={CheckCircle2} title={title}>
      <div className="flex items-start justify-between gap-2">
        <p className="text-sm font-medium leading-snug">{name}</p>
        <div className="flex shrink-0 flex-wrap justify-end gap-1">
          {priority && (
            <Badge variant="outline" className={cn('text-[10px]', getPriorityColor(priority))}>
              {priority}
            </Badge>
          )}
          {status && (
            <Badge variant="outline" className={cn('text-[10px]', getStatusColor(status))}>
              {status.replace(/_/g, ' ')}
            </Badge>
          )}
        </div>
      </div>
      {description && <p className="line-clamp-2 text-xs text-muted-foreground">{description}</p>}
      {dueDate && (
        <p className="flex items-center gap-1 text-xs text-muted-foreground">
          <CalendarDays className="h-3 w-3" />
          Due {formatDate(dueDate)}
        </p>
      )}
    </ResultCard>
  );
}

function TaskListCard({ data }: { data: Dict }) {
  const tasks = Array.isArray(data.tasks) ? data.tasks.filter(isDict) : [];
  const count = typeof data.count === 'number' ? data.count : tasks.length;

  return (
    <ResultCard
      icon={ListChecks}
      title={count === 1 ? '1 task found' : `${count} tasks found`}
    >
      {tasks.length === 0 ? (
        <p className="text-sm text-muted-foreground">No tasks matched your request.</p>
      ) : (
        <div className="space-y-2">
          {tasks.map((task, index) => {
            const name = asString(task.title) ?? 'Untitled task';
            const priority = asString(task.priority);
            const status = asString(task.status);
            const dueDate = asString(task.due_date);
            return (
              <div
                key={`${asString(task.id) ?? name}-${index}`}
                className="rounded-lg border bg-card/60 p-2.5"
              >
                <div className="flex items-start justify-between gap-2">
                  <p className="text-sm font-medium leading-snug">{name}</p>
                  <div className="flex shrink-0 flex-wrap justify-end gap-1">
                    {priority && (
                      <Badge
                        variant="outline"
                        className={cn('text-[10px]', getPriorityColor(priority))}
                      >
                        {priority}
                      </Badge>
                    )}
                    {status && (
                      <Badge
                        variant="outline"
                        className={cn('text-[10px]', getStatusColor(status))}
                      >
                        {status.replace(/_/g, ' ')}
                      </Badge>
                    )}
                  </div>
                </div>
                {dueDate && (
                  <p className="mt-1 flex items-center gap-1 text-xs text-muted-foreground">
                    <CalendarDays className="h-3 w-3" />
                    Due {formatDate(dueDate)}
                  </p>
                )}
              </div>
            );
          })}
        </div>
      )}
    </ResultCard>
  );
}

function ApprovalFooter() {
  return (
    <div className="border-t bg-muted/30 px-3 py-2">
      <Link
        href="/approvals"
        className={cn(buttonVariants({ variant: 'outline', size: 'sm' }), 'h-8 gap-1 text-xs')}
      >
        Review approval
        <ArrowRight className="h-3.5 w-3.5" />
      </Link>
    </div>
  );
}

function ApprovalCard({
  approvalId,
  actionType,
  summary,
}: {
  approvalId: string;
  actionType: string | null;
  summary: string;
}) {
  return (
    <ResultCard icon={ShieldAlert} title="Approval required" tone="warning" footer={<ApprovalFooter />}>
      <p className="text-sm font-medium">{summary}</p>
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <Badge variant="warning">Pending</Badge>
        <span>{humanizeAction(actionType)}</span>
        <span className="font-mono">#{approvalId.slice(0, 8)}</span>
      </div>
    </ResultCard>
  );
}

function EmailDraftCard({
  recipient,
  subject,
  approvalId,
}: {
  recipient: string;
  subject: string;
  approvalId: string;
}) {
  return (
    <ResultCard icon={Mail} title="Email draft" tone="warning" footer={<ApprovalFooter />}>
      <div className="space-y-1 text-sm">
        <p>
          <span className="text-muted-foreground">To: </span>
          {recipient}
        </p>
        <p>
          <span className="text-muted-foreground">Subject: </span>
          {subject}
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <Badge variant="warning">Awaiting approval</Badge>
        <span className="font-mono">#{approvalId.slice(0, 8)}</span>
      </div>
    </ResultCard>
  );
}

function MemoryCard({ data }: { data: Dict }) {
  const items = Array.isArray(data.memories) ? data.memories.filter(isDict) : [];
  const singleKey = asString(data.key);
  const singleValue = asString(data.value);

  if (singleKey && singleValue) {
    return (
      <ResultCard icon={Sparkles} title="Saved to memory">
        <p className="text-sm">
          <span className="font-medium">{singleKey}:</span> {singleValue}
        </p>
      </ResultCard>
    );
  }

  if (items.length === 0) return null;

  return (
    <ResultCard
      icon={Sparkles}
      title={items.length === 1 ? '1 memory found' : `${items.length} memories found`}
    >
      <div className="space-y-1.5">
        {items.map((item, index) => {
          const key = asString(item.key) ?? 'Memory';
          const value = asString(item.value) ?? '';
          return (
            <p key={`${key}-${index}`} className="text-sm">
              <span className="font-medium">{key}:</span> {value}
            </p>
          );
        })}
      </div>
    </ResultCard>
  );
}

function EmailListCard({ data }: { data: Dict }) {
  const emails = Array.isArray(data.emails) ? data.emails.filter(isDict) : [];
  if (emails.length === 0) return null;

  return (
    <ResultCard
      icon={Mail}
      title={emails.length === 1 ? '1 email found' : `${emails.length} emails found`}
    >
      <div className="space-y-2">
        {emails.map((email, index) => {
          const subject = asString(email.subject) ?? 'Untitled email';
          const sender = asString(email.sender) ?? asString(email.from) ?? 'Unknown sender';
          const snippet = asString(email.snippet);
          return (
            <div key={`${subject}-${index}`} className="rounded-lg border bg-card/60 p-2.5">
              <p className="text-sm font-medium leading-snug">{subject}</p>
              <p className="text-xs text-muted-foreground">{sender}</p>
              {snippet && <p className="mt-1 line-clamp-2 text-xs text-muted-foreground">{snippet}</p>}
            </div>
          );
        })}
      </div>
    </ResultCard>
  );
}

interface ToolResultsProps {
  toolCalls: ToolCallInfo[];
  pendingApprovalId?: string;
}

function approvalSummary(data: Dict): string {
  return (
    asString(data.summary) ??
    asString(data.task_title) ??
    asString(data.subject) ??
    'A sensitive action is waiting for your approval.'
  );
}

export function ToolResults({ toolCalls, pendingApprovalId }: ToolResultsProps) {
  const cards: ReactNode[] = [];
  const seenApprovals = new Set<string>();

  toolCalls.forEach((call, index) => {
    const data = isDict(call.result) ? call.result : null;
    if (!data) return;

    const approvalId = asString(data.approval_id);
    const recipient = asString(data.recipient);
    const subject = asString(data.subject);

    if (approvalId && recipient && subject) {
      if (seenApprovals.has(approvalId)) return;
      seenApprovals.add(approvalId);
      cards.push(
        <EmailDraftCard
          key={`email-${approvalId}`}
          recipient={recipient}
          subject={subject}
          approvalId={approvalId}
        />
      );
      return;
    }

    if (approvalId) {
      if (seenApprovals.has(approvalId)) return;
      seenApprovals.add(approvalId);
      cards.push(
        <ApprovalCard
          key={`approval-${approvalId}`}
          approvalId={approvalId}
          actionType={asString(data.action_type)}
          summary={approvalSummary(data)}
        />
      );
      return;
    }

    if (Array.isArray(data.tasks)) {
      cards.push(<TaskListCard key={`tasks-${index}`} data={data} />);
      return;
    }

    if (Array.isArray(data.memories) || (asString(data.key) && asString(data.value))) {
      cards.push(<MemoryCard key={`memory-${index}`} data={data} />);
      return;
    }

    if (Array.isArray(data.emails)) {
      cards.push(<EmailListCard key={`emails-${index}`} data={data} />);
      return;
    }

    if (asString(data.task_id) || (asString(data.title) && (asString(data.status) || asString(data.priority)))) {
      cards.push(
        <TaskCard
          key={`task-${index}`}
          task={data}
          title={call.tool_name === 'update_task' ? 'Task updated' : 'Task created'}
        />
      );
    }
  });

  if (pendingApprovalId && !seenApprovals.has(pendingApprovalId)) {
    cards.push(
      <ApprovalCard
        key={`approval-fallback-${pendingApprovalId}`}
        approvalId={pendingApprovalId}
        actionType={null}
        summary="A sensitive action is waiting for your approval."
      />
    );
  }

  if (cards.length === 0) return null;

  return (
    <div className="mt-3 space-y-2" data-testid="tool-results">
      {cards}
    </div>
  );
}
