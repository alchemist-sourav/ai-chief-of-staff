import { cn } from '@/lib/utils';

export default function AuthLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <div className={cn('min-h-screen flex items-center justify-center bg-muted/30 px-4', 'dark:bg-background')}>
      <div className="w-full max-w-md">{children}</div>
    </div>
  );
}