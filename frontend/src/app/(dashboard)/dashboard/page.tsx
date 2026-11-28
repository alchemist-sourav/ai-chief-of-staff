'use client';

import { useAuth } from '@/lib/auth';
import { useState, useEffect } from 'react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Separator } from '@/components/ui/separator';
import Link from 'next/link';
import {
  Bot,
  CheckSquare,
  Database,
  FileCheck,
  Clock,
  Plus,
  ArrowRight,
  Users,
  TrendingUp,
  Loader2,
} from 'lucide-react';
import { cn, formatRelativeTime } from '@/lib/utils';
import { api } from '@/lib/api';
import type { Task, ApprovalRequest, UserMemory, Conversation } from '@/types/api';
import { toast } from 'sonner';

export default function DashboardPage() {
  const { user } = useAuth();
  const [isLoading, setIsLoading] = useState(true);
  const [taskCount, setTaskCount] = useState(0);
  const [pendingApprovalCount, setPendingApprovalCount] = useState(0);
  const [memoryCount, setMemoryCount] = useState(0);
  const [conversationCount, setConversationCount] = useState(0);
  const [recentTasks, setRecentTasks] = useState<Task[]>([]);
  const [recentApprovals, setRecentApprovals] = useState<ApprovalRequest[]>([]);

  useEffect(() => {
    const fetchDashboardData = async () => {
      if (!user) return;
      try {
        const [tasks, approvals, memories, conversations] = await Promise.all([
          api.getTasks({ limit: 100 }),
          api.getApprovals({ status: 'PENDING', limit: 50 }),
          api.getMemories({ limit: 100 }),
          api.getConversations({ limit: 20 }),
        ]);
        setTaskCount(tasks.length);
        setPendingApprovalCount(approvals.length);
        setMemoryCount(memories.length);
        setConversationCount(conversations.length);
        setRecentTasks(tasks.slice(0, 3));
        setRecentApprovals(approvals.slice(0, 3));
      } catch (error) {
        console.error('Failed to fetch dashboard data:', error);
        toast.error('Failed to load dashboard data');
      } finally {
        setIsLoading(false);
      }
    };
    fetchDashboardData();
  }, [user]);

  const stats = [
    { label: 'Total Tasks', value: isLoading ? '—' : taskCount, icon: CheckSquare, color: 'text-blue-500', bg: 'bg-blue-100 dark:bg-blue-900/30' },
    { label: 'Pending Approvals', value: isLoading ? '—' : pendingApprovalCount, icon: FileCheck, color: 'text-amber-500', bg: 'bg-amber-100 dark:bg-amber-900/30' },
    { label: 'Memory Items', value: isLoading ? '—' : memoryCount, icon: Database, color: 'text-violet-500', bg: 'bg-violet-100 dark:bg-violet-900/30' },
    { label: 'Conversations', value: isLoading ? '—' : conversationCount, icon: Bot, color: 'text-emerald-500', bg: 'bg-emerald-100 dark:bg-emerald-900/30' },
  ];

  const quickActions = [
    { name: 'New Task', href: '/tasks', icon: Plus, description: 'Create a new task' },
    { name: 'Chat with AI', href: '/chat', icon: Bot, description: 'Start a conversation' },
    { name: 'Add Memory', href: '/memory', icon: Database, description: 'Save a preference or fact' },
    { name: 'View Approvals', href: '/approvals', icon: FileCheck, description: 'Review pending approvals' },
  ];

  const recentActivity = [
    ...recentTasks.map((task) => ({
      action: `Task: ${task.title}`,
      time: formatRelativeTime(task.updated_at),
      type: 'success' as const,
    })),
    ...recentApprovals.map((approval) => ({
      action: `Approval: ${approval.summary}`,
      time: formatRelativeTime(approval.created_at),
      type: 'info' as const,
    })),
  ].slice(0, 5);

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">Overview</h1>
          <p className="text-muted-foreground mt-1">
            Welcome back, {user?.full_name || user?.email?.split('@')[0] || 'User'}. Here's what's happening.
          </p>
        </div>
        <div className="flex gap-2">
<Button asChild>
              <Link href="/chat">
                <Bot className="mr-2 h-4 w-4" />
                AI Assistant
              </Link>
            </Button>
            <Button variant="outline" asChild>
              <Link href="/tasks">
                <Plus className="mr-2 h-4 w-4" />
                New Task
              </Link>
            </Button>
        </div>
      </div>

      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
        {stats.map((stat) => (
          <Card key={stat.label}>
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
              <CardTitle className="text-sm font-medium">{stat.label}</CardTitle>
              <div className={cn('h-10 w-10 rounded-lg', stat.bg)}>
                <stat.icon className={cn('h-5 w-5', stat.color)} />
              </div>
            </CardHeader>
            <CardContent>
              <div className="text-2xl font-bold">
                {isLoading ? <Loader2 className="h-6 w-6 animate-spin mx-auto" /> : stat.value}
              </div>
              <p className="text-xs text-muted-foreground">{isLoading ? 'Loading...' : 'Loaded from backend'}</p>
            </CardContent>
          </Card>
        ))}
      </div>

      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-7">
        <Card className="lg:col-span-4">
          <CardHeader>
            <CardTitle>Quick Actions</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="grid gap-3 sm:grid-cols-2">
              {quickActions.map((action) => (
                <Link
                  key={action.name}
                  href={action.href}
                  className="flex items-center gap-3 rounded-lg border p-4 transition-colors hover:bg-accent hover:border-primary/50"
                >
                  <div className="h-10 w-10 rounded-lg bg-primary/10 flex items-center justify-center">
                    <action.icon className="h-5 w-5 text-primary" />
                  </div>
                  <div>
                    <p className="font-medium">{action.name}</p>
                    <p className="text-sm text-muted-foreground">{action.description}</p>
                  </div>
                </Link>
              ))}
            </div>
          </CardContent>
        </Card>

        <Card className="lg:col-span-3">
          <CardHeader>
            <CardTitle>Recent Activity</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="space-y-4">
              {recentActivity.length === 0 ? (
                <p className="text-sm text-muted-foreground text-center py-4">
                  {isLoading ? 'Loading activity...' : 'No recent activity. Create a task or start a chat!'}
                </p>
              ) : (
                recentActivity.map((activity, index) => (
                  <div key={index} className="flex items-start gap-3">
                    <div className={cn(
                      'h-2 w-2 rounded-full mt-2 flex-shrink-0',
                      activity.type === 'success' && 'bg-emerald-500',
                      activity.type === 'info' && 'bg-blue-500',
                      (activity.type as string) === 'system' && 'bg-gray-500'
                    )} />
                    <div className="flex-1 min-w-0">
                      <p className="text-sm font-medium">{activity.action}</p>
                      <p className="text-xs text-muted-foreground">{activity.time}</p>
                    </div>
                  </div>
                ))
              )}
              <Button variant="ghost" className="w-full mt-2" asChild>
                <Link href="/tasks">
                  View all activity <ArrowRight className="ml-2 h-4 w-4" />
                </Link>
              </Button>
            </div>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Getting Started</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <p className="text-muted-foreground">
            Connected to the backend API. The backend provides:
          </p>
          <ul className="space-y-2 text-sm">
            <li className="flex items-center gap-2"><Bot className="h-4 w-4 text-primary" /> <strong>AI Assistant</strong> - Autonomous agent with tool calling and memory</li>
            <li className="flex items-center gap-2"><CheckSquare className="h-4 w-4 text-blue-500" /> <strong>Task Management</strong> - Full CRUD with priorities, statuses, due dates</li>
            <li className="flex items-center gap-2"><Database className="h-4 w-4 text-violet-500" /> <strong>Personal Memory</strong> - Structured preferences, facts, contacts</li>
            <li className="flex items-center gap-2"><FileCheck className="h-4 w-4 text-amber-500" /> <strong>Human-in-the-loop Approvals</strong> - Secure approval workflow for sensitive actions</li>
            <li className="flex items-center gap-2"><Users className="h-4 w-4 text-emerald-500" /> <strong>Conversation Persistence</strong> - Multi-turn chat history with context</li>
          </ul>
          <div className="pt-4 border-t">
            <p className="text-sm text-muted-foreground mb-2">Backend Status:</p>
            <div className="flex items-center gap-4 text-sm">
              <span className="flex items-center gap-1 text-emerald-600 dark:text-emerald-400">
                <span className="h-2 w-2 rounded-full bg-emerald-500" />
                API Connected
              </span>
              <span className="flex items-center gap-1 text-emerald-600 dark:text-emerald-400">
                <span className="h-2 w-2 rounded-full bg-emerald-500" />
                Auth Ready
              </span>
              <span className="flex items-center gap-1 text-emerald-600 dark:text-emerald-400">
                <span className="h-2 w-2 rounded-full bg-emerald-500" />
                Database Ready
              </span>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}