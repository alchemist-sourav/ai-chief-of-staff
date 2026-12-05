'use client';

import { useMemo } from 'react';
import { cn } from '@/lib/utils';
import { renderMarkdown } from '@/lib/markdown';

interface ChatMarkdownProps {
  content: string;
  className?: string;
  suppressTaskTables?: boolean;
}

export function ChatMarkdown({ content, className, suppressTaskTables = false }: ChatMarkdownProps) {
  const html = useMemo(
    () => renderMarkdown(content, { suppressTaskTables }),
    [content, suppressTaskTables]
  );

  return (
    <div
      className={cn('chat-markdown text-sm', className)}
      data-testid="chat-markdown"
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}
