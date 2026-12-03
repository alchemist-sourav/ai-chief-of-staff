'use client';

import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Badge } from '@/components/ui/badge';
import { Bot, Send, Loader2, Sparkles, MessageSquare, CheckSquare, Database, FileCheck, AlertCircle, CheckCircle, Clock } from 'lucide-react';
import { useState, useRef, useEffect } from 'react';
import { cn, formatRelativeTime } from '@/lib/utils';
import { api } from '@/lib/api';
import type { AgentChatResponse, ToolCallInfo, AgentStepLog } from '@/types/api';
import { toast } from 'sonner';

interface Message {
  role: 'user' | 'assistant';
  content: string;
  timestamp: Date;
  toolCalls?: ToolCallInfo[];
  pendingApprovalId?: string;
  executionSteps?: AgentStepLog[];
  memoriesUsed?: string[];
  workflowProposal?: {
    workflow_name: string;
    workflow_id: string;
    natural_instruction: string;
    structured_payload: Record<string, any>;
    human_readable_summary: string;
  };
}

export default function ChatPage() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!input.trim() || isLoading) return;

    const userMessage: Message = { role: 'user', content: input, timestamp: new Date() };
    setMessages((prev) => [...prev, userMessage]);
    const currentInput = input;
    setInput('');
    setIsLoading(true);

    try {
      const response = await api.agentChat({
        message: currentInput,
        conversation_id: conversationId || undefined,
        include_memory: true,
      });

      setConversationId(response.conversation_id);

      // Determine if this is a workflow proposal (trigger_n8n_workflow tool)
      const hasWorkflowTool = response.tool_calls_executed?.some(
        (tc: { tool_name: string }) => tc.tool_name === 'trigger_n8n_workflow'
      );

      const assistantMessage: Message = {
        role: 'assistant',
        content: response.reply,
        timestamp: new Date(),
        toolCalls: response.tool_calls_executed,
        pendingApprovalId: response.pending_approval_id,
        executionSteps: response.execution_steps,
        memoriesUsed: response.memories_used,
        // Add workflow proposal data if this was an n8n workflow trigger
        workflowProposal: hasWorkflowTool
          ? {
              workflow_name: '',
              workflow_id: '',
              natural_instruction: currentInput,
              structured_payload: {},
              human_readable_summary: '',
            }
          : undefined,
      };
      setMessages((prev) => [...prev, assistantMessage]);

      if (response.pending_approval_id) {
        toast.warning('Action requires approval', {
          description: 'An approval request has been created. Check the Approvals page.',
        });
      }
    } catch (error) {
      console.error('Chat error:', error);
      let message = 'Failed to send message';
      if (error && typeof error === 'object' && 'response' in error) {
        const axiosError = error as { response?: { data?: { detail?: string } } };
        message = axiosError.response?.data?.detail || 'Failed to send message';
      } else if (error instanceof Error) {
        message = error.message;
      }
      toast.error(message);
      setMessages((prev) => prev.slice(0, -1)); // Remove user message on error
    } finally {
      setIsLoading(false);
    }
  };

  const handleNewChat = () => {
    setMessages([]);
    setConversationId(null);
  };

  return (
    <div className="h-[calc(100vh-4rem)] flex flex-col">
      <div className="mb-6">
        <h1 className="text-3xl font-bold tracking-tight">AI Assistant</h1>
        <p className="text-muted-foreground mt-1">
          Chat with your AI Chief of Staff. Powered by the autonomous agent.
        </p>
      </div>

      <div className="flex-1 flex overflow-hidden rounded-lg border bg-card">
        <div className="w-full lg:w-3/4 flex flex-col border-r border-border">
          <div className="flex-1 overflow-hidden">
            <ScrollArea className="h-full p-4">
              <div className="space-y-4 max-w-3xl mx-auto">
                {messages.length === 0 ? (
                  <div className="flex flex-col items-center justify-center h-64 text-center text-muted-foreground">
                    <Sparkles className="h-12 w-12 mb-4 opacity-50" />
                    <h3 className="text-lg font-medium mb-2">Start a conversation</h3>
                    <p className="text-sm max-w-xs">Ask me to create tasks, save preferences, or help with your daily work.</p>
                  </div>
                ) : (
                  messages.map((message, index) => (
                    <div
                      key={index}
                      className={cn(
                        'flex gap-3',
                        message.role === 'user' && 'flex-row-reverse'
                      )}
                    >
                      <div
                        className={cn(
                          'h-8 w-8 rounded-full flex items-center justify-center shrink-0',
                          message.role === 'user'
                            ? 'bg-primary text-primary-foreground'
                            : 'bg-muted'
                        )}
                      >
                        {message.role === 'user' ? (
                          <MessageSquare className="h-4 w-4" />
                        ) : (
                          <Bot className="h-4 w-4" />
                        )}
                      </div>
                      <div
                        className={cn(
                          'max-w-[70%] rounded-2xl px-4 py-2',
                          message.role === 'user'
                            ? 'bg-primary text-primary-foreground rounded-br-none'
                            : 'bg-muted rounded-bl-none'
                        )}
                      >
                        <p className="text-sm whitespace-pre-wrap">{message.content}</p>
                        <p className={cn('text-xs mt-1 opacity-60', message.role === 'user' ? 'text-right' : '')}>
                          {formatRelativeTime(message.timestamp.toISOString())}
                        </p>
                        {message.toolCalls && message.toolCalls.length > 0 && (
                          <div className="mt-2 space-y-1">
                            {message.toolCalls.map((toolCall, i) => (
                              <div key={i} className="text-xs font-mono bg-background/50 p-2 rounded">
                                <span className="font-medium">{toolCall.tool_name}</span>
                                {toolCall.requires_approval && (
                                  <Badge variant="outline" className="ml-2 bg-amber-100 text-amber-800 dark:bg-amber-900/30 dark:text-amber-400">
                                    Requires Approval
                                  </Badge>
                                )}
                                <pre className="mt-1 whitespace-pre-wrap text-[10px] overflow-x-auto">{JSON.stringify(toolCall.arguments, null, 2)}</pre>
                              </div>
                            ))}
                          </div>
                        )}
                        {message.pendingApprovalId && (
                          <div className="mt-2 flex items-center gap-2">
                            <AlertCircle className="h-4 w-4 text-amber-500" />
                            <span className="text-xs text-amber-600 dark:text-amber-400">
                              Approval required: {message.pendingApprovalId.slice(0, 8)}...
                            </span>
                          </div>
                        )}
                        {message.executionSteps && message.executionSteps.length > 0 && (
                          <div className="mt-2 space-y-1">
                            {message.executionSteps.map((step, i) => (
                              <div key={i} className="text-xs text-muted-foreground flex items-center gap-1">
                                <Clock className="h-3 w-3" />
                                <span>Step {step.step}: {step.action_type} - {step.detail}</span>
                              </div>
                            ))}
                          </div>
                        )}
                        {message.memoriesUsed && message.memoriesUsed.length > 0 && (
                          <div className="mt-2 space-y-1">
                            <p className="text-xs font-medium text-muted-foreground">Memories used:</p>
                            <div className="flex flex-wrap gap-1">
                              {message.memoriesUsed.map((mem, i) => (
                                <Badge key={i} variant="outline" className="bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300 text-xs">
                                  {mem}
                                </Badge>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                    </div>
                  ))
                )}
                <div ref={messagesEndRef} />
              </div>
            </ScrollArea>
          </div>
          <div className="border-t border-border p-4">
            <form onSubmit={handleSubmit} className="flex gap-2">
              <Input
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder="Message AI Chief of Staff..."
                disabled={isLoading}
                className="flex-1"
                aria-label="Chat input"
              />
              <Button type="submit" disabled={isLoading || !input.trim()} size="icon">
                {isLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
              </Button>
            </form>
            <p className="text-xs text-muted-foreground text-center mt-2">
              Press Enter to send • Shift+Enter for new line
            </p>
          </div>
        </div>

        <div className="lg:w-1/4 border-l border-border bg-muted/30 p-4 overflow-y-auto">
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
                <span>Create & manage tasks</span>
              </div>
              <div className="flex items-center gap-2">
                <Database className="h-4 w-4 text-primary" />
                <span>Save & retrieve memories</span>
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

          {conversationId && (
            <Card className="mt-4">
              <CardHeader>
                <CardTitle className="text-base">Debug Info</CardTitle>
              </CardHeader>
              <CardContent className="space-y-1 text-xs text-muted-foreground font-mono">
                <p>Conv ID: {conversationId.slice(0, 12)}...</p>
                <p>Messages: {messages.length}</p>
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}