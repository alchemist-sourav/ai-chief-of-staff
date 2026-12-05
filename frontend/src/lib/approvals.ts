// Central definitions for approval action types that were retired from the
// system. Historical approval rows may still reference them; they are shown as
// read-only history and can never be approved, retried, or executed.

export const RETIRED_APPROVAL_ACTION_TYPES = ['TRIGGER_N8N_WORKFLOW'] as const;

export const LEGACY_APPROVAL_LABEL = 'LEGACY — REMOVED';

export function isRetiredApprovalActionType(
  actionType: string | null | undefined
): boolean {
  if (!actionType) return false;
  return (RETIRED_APPROVAL_ACTION_TYPES as readonly string[]).includes(
    actionType.trim().toUpperCase()
  );
}

export function getApprovalActionTypeLabel(actionType: string): string {
  return isRetiredApprovalActionType(actionType)
    ? LEGACY_APPROVAL_LABEL
    : actionType.replace(/_/g, ' ');
}

export function getApprovalActionTypeBadgeClass(actionType: string): string {
  return isRetiredApprovalActionType(actionType)
    ? 'bg-gray-100 text-gray-700 dark:bg-gray-800/60 dark:text-gray-300'
    : 'bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-400';
}

interface DecidableApproval {
  action_type: string;
  status: string;
}

export function canDecideApproval(approval: DecidableApproval): boolean {
  return approval.status === 'PENDING' && !isRetiredApprovalActionType(approval.action_type);
}
