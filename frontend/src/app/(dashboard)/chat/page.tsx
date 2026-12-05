'use client';

import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Badge } from '@/components/ui/badge';
import {
  AlertCircle,
  Bot,
  CheckCircle,
  CheckSquare,
  Database,
  FileCheck,
  Loader2,
  MessageSquare,
  Plus,
  RefreshCw,
  Send,
  Sparkles,
} from 'lucide-react';
import { useState, useRef, useEffect } from 'react';
import { cn, formatRelativeTime } from '@/lib/utils';
import { api } from '@/lib/api';
import type { AgentChatResponse, ToolCallInfo } from '@/types/api';
import { ChatMarkdown } from '@/components/chat/ChatMarkdown';
import { ToolResults } from '@/components/chat/ToolResults';
import { toast } from 'sonner';

interface Message {
  role: 'user' | 'assistant';
  content: string;
  timestamp: Date;
  toolCalls?: ToolCallInfo[];
  pendingApprovalId?: string;
  memoriesCount?: number;
}

interface ChatError {
  message: string;
  retryText: string;
}

function hasStructuredTaskResults(toolCalls?: ToolCallInfo[]): boolean {
  return (toolCalls ?? []).some((call) => {
    const result = call.result;
    if (result && typeof result === 'object' && !Array.isArray(result)) {
      const data = result as Record<string, unknown>;
      if (Array.isArray(data.tasks)) return true;
      if (typeof data.task_id === 'string' && data.task_id.length > 0) return true;
    }
    return (
      call.tool_name === 'list_tasks' ||
      call.tool_name === 'create_task' ||
      call.tool_name === 'update_task'
    );
  });
}

const SUGGESTIONS = [
  "What's on my plate today?",
  'Create a task to prepare the Q4 report',
  'Save a preference: I like concise updates',
];

export default function ChatPage() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<ChatError | null>(null);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, isLoading, error]);

  const performSend = async (rawText: string) => {
    const text = rawText.trim();
    if (!text || isLoading) return;

    const userMessage: Message = { role: 'user', content: text, timestamp: new Date() };
    setMessages((prev) => [...prev, userMessage]);
    setInput('');
    setError(null);
    setIsLoading(true);

    try {
      const response = (await api.agentChat({
        message: text,
        conversation_id: conversationId || undefined,
        include_memory: true,
      })) as AgentChatResponse;

      setConversationId(response.conversation_id);

      const assistantMessage: Message = {
        role: 'assistant',
        content: response.reply || '',
        timestamp: new Date(),
        toolCalls: Array.isArray(response.tool_calls_executed) ? response.tool_calls_executed : [],
        pendingApprovalId: response.pending_approval_id || undefined,
        memoriesCount: Array.isArray(response.memories_used) ? response.memories_used.length : 0,
      };
      setMessages((prev) => [...prev, assistantMessage]);

      if (response.pending_approval_id) {
        toast.warning('Action requires approval', {
          description: 'An approval request has been created. Check the Approvals page.',
        });
      }
    } catch (caught) {
      let message = 'Failed to send message';
      if (caught && typeof caught === 'object' && 'response' in caught) {
        const axiosError = caught as { response?: { data?: { detail?: string } } };
        message = axiosError.response?.data?.detail || 'Failed to send message';
      } else if (caught instanceof Error) {
        message = caught.message;
      }

      setMessages((prev) => prev.slice(0, -1));
      setError({ message, retryText: text });
      toast.error(message);
    } finally {
      setIsLoading(false);
    }
  };

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    void performSend(input);
  };

  const handleNewChat = () => {
    setMessages([]);
    setConversationId(null);
    setError(null);
    setInput('');
  };

  return (
    <div className="flex h-[calc(100vh-4rem)] flex-col">
      <div className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">AI Assistant</h1>
          <p className="mt-1 text-muted-foreground">
            Chat with your AI Chief of Staff. Powered by the autonomous agent.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Badge variant="secondary" className="w-fit gap-1.5 px-3 py-1">
            <Sparkles className="h-3.5 w-3.5 text-primary" />
            Autonomous agent
          </Badge>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="gap-1.5 lg:hidden"
            onClick={handleNewChat}
            aria-label="Start new chat"
          >
            <Plus className="h-3.5 w-3.5" />
            New
          </Button>
        </div>
      </div>

      <div className="flex min-h-0 flex-1 overflow-hidden rounded-xl border bg-card shadow-sm">
        <section className="flex min-w-0 flex-1 flex-col">
          <div className="min-h-0 flex-1 overflow-hidden">
            <ScrollArea className="h-full">
              <div className="p-4 sm:p-6">
                <div
                  className="mx-auto max-w-3xl space-y-5"
                  role="log"
                  aria-live="polite"
                  aria-relevant="additions"
                  aria-label="Conversation"
                >
                  {messages.length === 0 && !error && !isLoading ? (
                    <div className="flex flex-col items-center justify-center py-16 text-center text-muted-foreground">
                      <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-primary/10">
                        <Sparkles className="h-7 w-7 text-primary" />
                      </div>
                      <h3 className="mb-2 text-lg font-medium text-foreground">
                        Start a conversation
                      </h3>
                      <p className="max-w-sm text-sm">
                        Ask me to create tasks, save preferences, review your priorities, or prepare
                        an approval request.
                      </p>
                      <div className="mt-6 flex w-full max-w-lg flex-wrap justify-center gap-2">
                        {SUGGESTIONS.map((suggestion) => (
                          <button
                            key={suggestion}
                            type="button"
                            onClick={() => void performSend(suggestion)}
                            className="rounded-full border bg-background px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:border-primary/40 hover:bg-accent"
                          >
                            {suggestion}
                          </button>
                        ))}
                      </div>
                    </div>
                  ) : null}

                  {messages.map((message, index) => (
                    <div
                      key={index}
                      className={cn(
                        'flex gap-3',
                        message.role === 'user' && 'flex-row-reverse'
                      )}
                    >
                      <div
                        className={cn(
                          'flex h-8 w-8 shrink-0 items-center justify-center rounded-full',
                          message.role === 'user'
                            ? 'bg-primary text-primary-foreground'
                            : 'bg-muted text-foreground'
                        )}
                        aria-hidden="true"
                      >
                        {message.role === 'user' ? (
                          <MessageSquare className="h-4 w-4" />
                        ) : (
                          <Bot className="h-4 w-4" />
                        )}
                      </div>

                      <div
                        className={cn(
                          'min-w-0 rounded-2xl px-4 py-3',
                          message.role === 'user'
                            ? 'max-w-[85%] rounded-br-sm bg-primary text-primary-foreground shadow-sm sm:max-w-[75%]'
                            : 'max-w-full rounded-bl-sm border bg-muted shadow-sm sm:max-w-[85%]'
                        )}
                      >
                        {message.role === 'user' ? (
                          <p className="whitespace-pre-wrap break-words text-sm leading-relaxed">
                            {message.content}
                          </p>
                        ) : (
                          <>
                            <ChatMarkdown
                              content={message.content || 'I finished processing your request.'}
                              suppressTaskTables={hasStructuredTaskResults(message.toolCalls)}
                            />
                            {message.toolCalls && message.toolCalls.length > 0 && (
                              <ToolResults
                                toolCalls={message.toolCalls}
                                pendingApprovalId={message.pendingApprovalId}
                              />
                            )}
                            {!message.toolCalls?.length && message.pendingApprovalId && (
                              <ToolResults
                                toolCalls={[]}
                                pendingApprovalId={message.pendingApprovalId}
                              />
                            )}
                            {message.memoriesCount && message.memoriesCount > 0 ? (
                              <p className="mt-2 flex items-center gap-1.5 text-[11px] text-muted-foreground">
                                <Sparkles className="h-3 w-3" />
                                Personalized with your saved context
                              </p>
                            ) : null}
                          </>
                        )}

                        <p
                          className={cn(
                            'mt-1.5 text-[11px]',
                            message.role === 'user'
                              ? 'text-right text-primary-foreground/70'
                              : 'text-muted-foreground'
                          )}
                        >
                          {formatRelativeTime(message.timestamp.toISOString())}
                        </p>
                      </div>
                    </div>
                  ))}

                  {isLoading && (
                    <div className="flex gap-3">
                      <div
                        className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-muted text-foreground"
                        aria-hidden="true"
                      >
                        <Bot className="h-4 w-4" />
                      </div>
                      <div
                        className="rounded-2xl rounded-bl-sm border bg-muted px-4 py-3 shadow-sm"
                        role="status"
                        aria-live="polite"
                      >
                        <div className="flex items-center gap-2 text-sm text-muted-foreground">
                          <Loader2 className="h-4 w-4 animate-spin" />
                          <span>Working on your request...</span>
                        </div>
                      </div>
                    </div>
                  )}

                  {error && (
                    <div className="flex gap-3" role="alert">
                      <div
                        className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-destructive/10 text-destructive"
                        aria-hidden="true"
                      >
                        <AlertCircle className="h-4 w-4" />
                      </div>
                      <div
                        className="max-w-full rounded-2xl rounded-bl-sm border border-destructive/30 bg-destructive/5 px-4 py-3 sm:max-w-[85%]"
                        data-testid="chat-error"
                      >
                        <p className="text-sm font-medium text-destructive">
                          I couldn&apos;t complete that request
                        </p>
                        <p className="mt-1 text-sm text-muted-foreground">{error.message}</p>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          className="mt-3 h-8 gap-1.5 text-xs"
                          onClick={() => void performSend(error.retryText)}
                          disabled={isLoading}
                        >
                          <RefreshCw className="h-3.5 w-3.5" />
                          Try again
                        </Button>
                      </div>
                    </div>
                  )}

                  <div ref={messagesEndRef} />
                </div>
              </div>
            </ScrollArea>
          </div>

          <div className="border-t bg-card p-4">
            <form onSubmit={handleSubmit} className="flex items-center gap-2">
              <Input
                value={input}
                onChange={(event) => setInput(event.target.value)}
                placeholder="Message AI Chief of Staff..."
                disabled={isLoading}
                className="flex-1"
                aria-label="Chat input"
                autoComplete="off"
              />
              <Button
                type="submit"
                disabled={isLoading || !input.trim()}
                size="icon"
                aria-label="Send message"
              >
                {isLoading ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Send className="h-4 w-4" />
                )}
              </Button>
            </form>
            <p className="mt-2 text-center text-xs text-muted-foreground">
              Press Enter to send • Shift+Enter for new line
            </p>
          </div>
        </section>

        <aside className="hidden w-72 shrink-0 flex-col overflow-y-auto border-l bg-muted/30 p-4 lg:flex xl:w-80">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Conversation</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              <p className="text-sm text-muted-foreground">
                {conversationId ? `ID: ${conversationId.slice(0, 8)}...` : 'New conversation'}
              </p>
              <Button variant="outline" className="w-full" size="sm" onClick={handleNewChat}>
                <MessageSquare className="mr-2 h-4 w-4" />
                New Chat
              </Button>
            </CardContent>
          </Card>

          <Card className="mt-4">
            <CardHeader>
              <CardTitle className="text-base">Capabilities</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-sm text-muted-foreground">
              <div className="flex items-center gap-2">
                <CheckSquare className="h-4 w-4 text-primary" />
                <span>Create &amp; manage tasks</span>
              </div>
              <div className="flex items-center gap-2">
                <Database className="h-4 w-4 text-primary" />
                <span>Save &amp; retrieve memories</span>
              </div>
              <div className="flex items-center gap-2">
                <FileCheck className="h-4 w-4 text-primary" />
                <span>Request approvals</span>
              </div>
              <div className="flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-primary" />
                <span>Multi-step reasoning</span>
              </div>
              <div className="flex items-center gap-2">
                <CheckCircle className="h-4 w-4 text-primary" />
                <span>Conversation history</span>
              </div>
            </CardContent>
          </Card>
        </aside>
      </div>
    </div>
  );
}
