'use client';

import { CategoryBadge } from '@/app/(dashboard)/gmail/CategoryBadge';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { TableCell, TableRow } from '@/components/ui/table';
import { formatDateTime } from '@/lib/utils';
import type { EmailSummary } from '@/types/api';

interface EmailRowProps {
  email: any;
  classification: any;
  activeTab: 'important' | 'normal' | 'spam' | 'suspicious';
  onView: (email: any) => void;
  onGenerateDraft: (email: any, classification: any) => void;
  isDraftLoading: boolean;
  hasReplyRequired: boolean;
  showReason: boolean;
  reasonColor?: string;
}

export function EmailRow({ 
  email, 
  classification, 
  activeTab, 
  onView, 
  onGenerateDraft, 
  isDraftLoading, 
  hasReplyRequired,
  showReason = false,
  reasonColor = 'text-muted-foreground'
}: EmailRowProps) {
  const category = classification?.category || 'normal';
  const reason = classification?.reason || '';
  
  return (
    <tr key={email.id} className="cursor-pointer hover:bg-muted/50" onClick={() => onView(email)}>
      <td>
        <div>
          <p className="font-medium truncate">{email.subject || '(No subject)'}</p>
          <p className="text-xs text-muted-foreground truncate">{email.snippet}</p>
        </div>
      </td>
      <td>
        <p className="text-sm truncate">{email.sender}</p>
      </td>
      <td className="text-sm text-muted-foreground">
        {email.date ? formatDateTime(email.date) : '—'}
      </td>
      {showReason ? (
        <td>
          <p className={`text-xs ${reasonColor}`}>{reason || 'Marked as suspicious'}</p>
        </td>
      ) : hasReplyRequired ? (
        <td>
          <Badge variant="default" className="bg-amber-100 text-amber-800 dark:bg-amber-900/30 dark:text-amber-400">
            Reply needed
          </Badge>
        </td>
      ) : (
        <td>
          <Badge variant="outline" className="text-muted-foreground">
            No reply
          </Badge>
        </td>
      )}
      <td>
        <div className="flex items-center gap-2">
          <CategoryBadge category={classification?.category || 'normal'} />
          <button
            type="button"
            className="inline-flex items-center justify-center rounded-md text-sm font-medium ring-offset-background transition-colors hover:bg-muted/80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:pointer-events-none disabled:opacity-50 h-8 w-8 p-0"
            onClick={() => onGenerateDraft(email, classification)}
            disabled={false}
          >
            <svg className="h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M11 5H6a2 2 0 00-2 2v11a2 2 0 002 2h11a2 2 0 002-2v-5M11 5a2 2 0 012-2h6a2 2 0 012 2v6" />
            </svg>
          </button>
        </div>
      </td>
    </tr>
  );
}