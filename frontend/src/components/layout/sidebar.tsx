'use client';

import { usePathname } from 'next/navigation';
import Link from 'next/link';
import { cn } from '@/lib/utils';
import {
  LayoutDashboard,
  Bot,
  CheckSquare,
  Database,
  FileCheck,
  Settings,
  Rocket,
  Mail,
} from 'lucide-react';

const navigation = [
  { name: 'Overview', href: '/', icon: LayoutDashboard },
  { name: 'AI Assistant', href: '/chat', icon: Bot },
  { name: 'Gmail Intelligence', href: '/gmail', icon: Mail },
  { name: 'Tasks', href: '/tasks', icon: CheckSquare },
  { name: 'Memory', href: '/memory', icon: Database },
  { name: 'Approvals', href: '/approvals', icon: FileCheck },
  { name: 'Automations', href: '/automations', icon: Rocket },
  { name: 'Settings', href: '/settings', icon: Settings },
];

export function Sidebar() {
  const pathname = usePathname();

  return (
    <aside className="fixed inset-y-0 left-0 z-50 w-64 bg-card border-r border-border hidden lg:flex flex-col">
      <div className="flex h-16 items-center gap-2 border-b border-border px-6">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary">
          <Bot className="h-5 w-5 text-primary-foreground" />
        </div>
        <span className="text-lg font-semibold">AI Chief of Staff</span>
      </div>

      <nav className="flex-1 space-y-1 p-4" aria-label="Main navigation">
        {navigation.map((item) => {
          const isActive = pathname === item.href || pathname.startsWith(item.href + '/');
          return (
            <Link
              key={item.name}
              href={item.href}
              className={cn(
                'flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors',
                isActive
                  ? 'bg-primary text-primary-foreground'
                  : 'text-muted-foreground hover:bg-accent hover:text-accent-foreground'
              )}
              aria-current={isActive ? 'page' : undefined}
            >
              <item.icon className="h-5 w-5 shrink-0" aria-hidden="true" />
              {item.name}
            </Link>
          );
        })}
      </nav>

      <div className="border-t border-border p-4">
        <p className="text-xs text-muted-foreground text-center">
          AI Chief of Staff v0.2.0
        </p>
      </div>
    </aside>
  );
}