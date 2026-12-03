'use client';

import { useAuth } from '@/lib/auth';
import { useState, useEffect, useCallback } from 'react';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Badge } from '@/components/ui/badge';
import { Separator } from '@/components/ui/separator';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  User,
  Shield,
  Bell,
  Database,
  Mail,
  LogOut,
  Loader2,
  CheckCircle2,
  AlertCircle,
  Lock,
  RefreshCw,
} from 'lucide-react';
import { toast } from 'sonner';
import { api } from '@/lib/api';

const GMAIL_ERROR_MESSAGES: Record<string, string> = {
  access_denied: 'You cancelled the Google authorization request. No changes were made to your account.',
  state_expired: 'Your Gmail authorization session expired. Please try connecting again.',
  invalid_state: 'The authorization session could not be verified. Please start the connection again.',
  missing_parameters: 'Google did not return the required authorization parameters. Please try again.',
  token_exchange_failed: 'Google rejected the authorization code exchange. Verify OAuth client settings and try again.',
  token_exchange_network_error: 'Could not reach Google authentication servers. Please try again shortly.',
  invalid_grant: 'The authorization code was already used or expired. Please try connecting again.',
  redirect_uri_mismatch: 'The configured redirect URI does not match Google Cloud Console settings.',
  persistence_failed: 'Your Gmail account was authorized, but credentials could not be saved. Please try again.',
};

function mapGmailErrorReason(reason: string | null): string {
  if (!reason) {
    return 'Unable to complete Gmail connection. Please try again.';
  }
  return GMAIL_ERROR_MESSAGES[reason] || 'Unable to complete Gmail connection. Please try again.';
}

export default function SettingsPage() {
  const { user, logout } = useAuth();
  const [activeTab, setActiveTab] = useState('profile');
  const [isLoading, setIsLoading] = useState(false);
  const [storageStats, setStorageStats] = useState({ tasks: 0, memories: 0, conversations: 0, approvals: 0 });
  const [storageStatsLoaded, setStorageStatsLoaded] = useState(false);
  const [gmail, setGmail] = useState<{
    statusLoading: boolean;
    connected: boolean;
    connecting: boolean;
    disconnecting: boolean;
    userEmail: string | null;
    connectedAt: string | null;
    scope: string | null;
    error: string | null;
  }>({
    statusLoading: true,
    connected: false,
    connecting: false,
    disconnecting: false,
    userEmail: null,
    connectedAt: null,
    scope: null,
    error: null,
  });
  const [isDisconnectDialogOpen, setIsDisconnectDialogOpen] = useState(false);

  const [profileData, setProfileData] = useState({
    full_name: user?.full_name || '',
    email: user?.email || '',
    timezone: 'America/New_York',
    language: 'en',
  });

  const [notificationsData, setNotificationsData] = useState({
    email_notifications: true,
    task_reminders: true,
    approval_requests: true,
    weekly_summary: false,
  });

  const [securityData, setSecurityData] = useState({
    current_password: '',
    new_password: '',
    confirm_password: '',
  });

  useEffect(() => {
    if (user) {
      setProfileData((prev) => ({
        ...prev,
        full_name: user.full_name || '',
        email: user.email || '',
      }));
    }
  }, [user]);

  const refreshGmailStatus = useCallback(async () => {
    setGmail((prev) => ({ ...prev, statusLoading: true }));
    try {
      const result = await api.gmailStatus();
      setGmail((prev) => ({
        ...prev,
        statusLoading: false,
        connected: result.connected,
        connecting: false,
        disconnecting: false,
        userEmail: result.connected ? result.user_email || null : null,
        connectedAt: result.connected ? result.connected_at || null : null,
        scope: result.connected ? result.scope || null : null,
      }));
    } catch (error) {
      console.error('Failed to refresh Gmail status:', error);
      setGmail((prev) => ({
        ...prev,
        statusLoading: false,
        connecting: false,
        disconnecting: false,
        error: 'Unable to load Gmail connection status from the server.',
      }));
    }
  }, []);

  // Fetch storage stats only when the Data tab is active
  useEffect(() => {
    if (activeTab !== 'data' || storageStatsLoaded || !user) return;
    const fetchStorageStats = async () => {
      try {
        const [tasks, memories, conversations, approvals] = await Promise.all([
          api.getTasks({ limit: 100 }),
          api.getMemories({ limit: 100 }),
          api.getConversations({ limit: 100 }),
          api.getApprovals({ limit: 100 }),
        ]);
        setStorageStats({
          tasks: tasks.length,
          memories: memories.length,
          conversations: conversations.length,
          approvals: approvals.length,
        });
        setStorageStatsLoaded(true);
      } catch (error) {
        console.error('Failed to fetch storage stats:', error);
      }
    };
    fetchStorageStats();
  }, [activeTab, storageStatsLoaded, user]);

  // Handle backend OAuth callback redirect (?tab=gmail&gmail=connected|error&reason=...) and initial Gmail status
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const tabParam = params.get('tab');
    const gmailParam = params.get('gmail');
    const reasonParam = params.get('reason');

    if (tabParam === 'gmail') {
      setActiveTab('gmail');
    }

    if (gmailParam === 'connected') {
      toast.success('Gmail account connected successfully');
      setGmail((prev) => ({ ...prev, error: null }));
      window.history.replaceState({}, document.title, '/settings?tab=gmail');
    } else if (gmailParam === 'error') {
      const message = mapGmailErrorReason(reasonParam);
      setGmail((prev) => ({ ...prev, error: message, connecting: false }));
      toast.error(message);
      window.history.replaceState({}, document.title, '/settings?tab=gmail');
    }

    if (user) {
      refreshGmailStatus();
    }
  }, [user, refreshGmailStatus]);

  const handleConnectGmail = async () => {
    if (gmail.connecting) return;
    setGmail((prev) => ({ ...prev, connecting: true, error: null }));
    try {
      const result = await api.gmailConnect();
      if (result.authorization_url) {
        window.location.href = result.authorization_url;
      } else {
        setGmail((prev) => ({
          ...prev,
          connecting: false,
          error: 'No authorization URL was returned by the server.',
        }));
      }
    } catch (error: unknown) {
      const detail =
        (error as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        'Failed to initiate Gmail connection.';
      setGmail((prev) => ({ ...prev, connecting: false, error: detail }));
      toast.error(detail);
    }
  };

  const handleConfirmDisconnectGmail = async () => {
    if (gmail.disconnecting) return;
    setGmail((prev) => ({ ...prev, disconnecting: true, error: null }));
    try {
      await api.gmailDisconnect();
      setIsDisconnectDialogOpen(false);
      setGmail({
        statusLoading: false,
        connected: false,
        connecting: false,
        disconnecting: false,
        userEmail: null,
        connectedAt: null,
        scope: null,
        error: null,
      });
      await refreshGmailStatus();
      toast.success('Gmail account disconnected');
    } catch (error: unknown) {
      const detail =
        (error as { response?: { data?: { detail?: string } } })?.response?.data?.detail ||
        'Failed to disconnect Gmail account.';
      setGmail((prev) => ({ ...prev, disconnecting: false, error: detail }));
      toast.error(detail);
    }
  };

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    toast.info('Profile update not yet implemented in backend');
    setIsLoading(false);
  };

  const handleSaveNotifications = async (e: React.FormEvent) => {
    e.preventDefault();
    toast.info('Notification preferences not yet implemented in backend');
    setIsLoading(false);
  };

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    if (securityData.new_password !== securityData.confirm_password) {
      toast.error('Passwords do not match');
      return;
    }
    if (securityData.new_password.length < 8) {
      toast.error('Password must be at least 8 characters');
      return;
    }
    toast.info('Password change not yet implemented in backend');
    setIsLoading(false);
  };

  const handleLogout = async () => {
    await logout();
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold tracking-tight">Settings</h1>
        <p className="text-muted-foreground mt-1">Manage your account and preferences</p>
      </div>

      <Tabs value={activeTab} onValueChange={setActiveTab} className="w-full">
        <TabsList className="grid w-full grid-cols-2 sm:grid-cols-5 h-auto">
          <TabsTrigger value="profile"><User className="mr-2 h-4 w-4" /> Profile</TabsTrigger>
          <TabsTrigger value="notifications"><Bell className="mr-2 h-4 w-4" /> Notifications</TabsTrigger>
          <TabsTrigger value="security"><Shield className="mr-2 h-4 w-4" /> Security</TabsTrigger>
          <TabsTrigger value="data"><Database className="mr-2 h-4 w-4" /> Data</TabsTrigger>
          <TabsTrigger value="gmail"><Mail className="mr-2 h-4 w-4" /> Gmail</TabsTrigger>
        </TabsList>

        <TabsContent value="profile" className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle>Profile Information</CardTitle>
              <CardDescription>Update your personal details</CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={handleSaveProfile} className="space-y-4 max-w-md">
                <div className="space-y-2">
                  <Label htmlFor="full_name">Full Name</Label>
                  <Input
                    id="full_name"
                    value={profileData.full_name}
                    onChange={(e) => setProfileData({ ...profileData, full_name: e.target.value })}
                    placeholder="Your name"
                    disabled={isLoading}
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="email">Email</Label>
                  <Input
                    id="email"
                    value={profileData.email}
                    type="email"
                    disabled
                    className="bg-muted"
                  />
                  <p className="text-xs text-muted-foreground">Email cannot be changed</p>
                </div>
                <div className="space-y-2">
                  <Label htmlFor="timezone">Timezone</Label>
                  <select
                    id="timezone"
                    value={profileData.timezone}
                    onChange={(e) => setProfileData({ ...profileData, timezone: e.target.value })}
                    className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background file:border-0 file:bg-transparent file:text-sm file:font-medium placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
                    disabled={isLoading}
                  >
                    <option value="America/New_York">America/New_York (EST/EDT)</option>
                    <option value="America/Los_Angeles">America/Los_Angeles (PST/PDT)</option>
                    <option value="Europe/London">Europe/London (GMT/BST)</option>
                    <option value="Europe/Paris">Europe/Paris (CET/CEST)</option>
                    <option value="Asia/Tokyo">Asia/Tokyo (JST)</option>
                    <option value="UTC">UTC</option>
                  </select>
                </div>
                <div className="space-y-2">
                  <Label htmlFor="language">Language</Label>
                  <select
                    id="language"
                    value={profileData.language}
                    onChange={(e) => setProfileData({ ...profileData, language: e.target.value })}
                    className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background file:border-0 file:bg-transparent file:text-sm file:font-medium placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
                    disabled={isLoading}
                  >
                    <option value="en">English</option>
                    <option value="es">Spanish</option>
                    <option value="fr">French</option>
                    <option value="de">German</option>
                  </select>
                </div>
                <Button type="submit" disabled={isLoading}>
                  {isLoading ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : ''}Save Changes
                </Button>
              </form>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="notifications" className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle>Notification Preferences</CardTitle>
              <CardDescription>Choose how you want to be notified</CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={handleSaveNotifications} className="space-y-4 max-w-md">
                <div className="space-y-2">
                  <Label className="flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={notificationsData.email_notifications}
                      onChange={(e) => setNotificationsData({ ...notificationsData, email_notifications: e.target.checked })}
                      className="h-4 w-4 rounded border-gray-300 text-primary focus:ring-primary"
                      disabled={isLoading}
                    />
                    <span>Email notifications</span>
                  </Label>
                  <p className="text-xs text-muted-foreground ml-6">Receive email updates</p>
                </div>
                <div className="space-y-2">
                  <Label className="flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={notificationsData.task_reminders}
                      onChange={(e) => setNotificationsData({ ...notificationsData, task_reminders: e.target.checked })}
                      className="h-4 w-4 rounded border-gray-300 text-primary focus:ring-primary"
                      disabled={isLoading}
                    />
                    <span>Task reminders</span>
                  </Label>
                  <p className="text-xs text-muted-foreground ml-6">Get reminded about upcoming tasks</p>
                </div>
                <div className="space-y-2">
                  <Label className="flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={notificationsData.approval_requests}
                      onChange={(e) => setNotificationsData({ ...notificationsData, approval_requests: e.target.checked })}
                      className="h-4 w-4 rounded border-gray-300 text-primary focus:ring-primary"
                      disabled={isLoading}
                    />
                    <span>Approval requests</span>
                  </Label>
                  <p className="text-xs text-muted-foreground ml-6">Be notified when action is needed</p>
                </div>
                <div className="space-y-2">
                  <Label className="flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={notificationsData.weekly_summary}
                      onChange={(e) => setNotificationsData({ ...notificationsData, weekly_summary: e.target.checked })}
                      className="h-4 w-4 rounded border-gray-300 text-primary focus:ring-primary"
                      disabled={isLoading}
                    />
                    <span>Weekly summary</span>
                  </Label>
                  <p className="text-xs text-muted-foreground ml-6">Receive a weekly digest of your activity</p>
                </div>
                <Button type="submit" disabled={isLoading}>
                  {isLoading ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : ''}Save Preferences
                </Button>
              </form>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="security" className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle>Change Password</CardTitle>
              <CardDescription>Update your password</CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={handleChangePassword} className="space-y-4 max-w-md">
                <div className="space-y-2">
                  <Label htmlFor="current_password">Current Password</Label>
                  <Input
                    id="current_password"
                    type="password"
                    value={securityData.current_password}
                    onChange={(e) => setSecurityData({ ...securityData, current_password: e.target.value })}
                    placeholder="Enter current password"
                    required
                    disabled={isLoading}
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="new_password">New Password</Label>
                  <Input
                    id="new_password"
                    type="password"
                    value={securityData.new_password}
                    onChange={(e) => setSecurityData({ ...securityData, new_password: e.target.value })}
                    placeholder="Enter new password (min 8 chars)"
                    required
                    minLength={8}
                    disabled={isLoading}
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="confirm_password">Confirm New Password</Label>
                  <Input
                    id="confirm_password"
                    type="password"
                    value={securityData.confirm_password}
                    onChange={(e) => setSecurityData({ ...securityData, confirm_password: e.target.value })}
                    placeholder="Confirm new password"
                    required
                    disabled={isLoading}
                  />
                </div>
                <Button type="submit" disabled={isLoading}>
                  {isLoading ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : ''}Change Password
                </Button>
              </form>
            </CardContent>
          </Card>

          <Card className="border-destructive">
            <CardHeader>
              <CardTitle className="text-destructive flex items-center gap-2">
                <LogOut className="h-5 w-5" />
                Danger Zone
              </CardTitle>
              <CardDescription>Irreversible actions</CardDescription>
            </CardHeader>
            <CardContent>
              <div className="flex items-center justify-between">
                <div>
                  <p className="font-medium">Sign out everywhere</p>
                  <p className="text-sm text-muted-foreground">Sign out of all devices and sessions</p>
                </div>
                <Button variant="destructive" onClick={handleLogout} disabled={isLoading}>
                  {isLoading ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : ''}Sign Out Everywhere
                </Button>
              </div>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="data" className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle>Data Management</CardTitle>
              <CardDescription>Export or delete your data</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="flex items-center justify-between p-4 border rounded-lg">
                <div>
                  <p className="font-medium">Export all data</p>
                  <p className="text-sm text-muted-foreground">Download a JSON file with all your tasks, memories, and conversations</p>
                </div>
                <Button variant="outline" disabled={isLoading} onClick={() => toast.info('Export not yet implemented')}>
                  Export Data
                </Button>
              </div>
              <div className="flex items-center justify-between p-4 border rounded-lg border-destructive bg-destructive/5">
                <div>
                  <p className="font-medium text-destructive">Delete account</p>
                  <p className="text-sm text-muted-foreground">Permanently delete your account and all data. This cannot be undone.</p>
                </div>
                <Button variant="destructive" disabled={isLoading} onClick={() => toast.info('Account deletion not yet implemented')}>
                  Delete Account
                </Button>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Storage Usage</CardTitle>
              <CardDescription>Your current data usage</CardDescription>
            </CardHeader>
            <CardContent>
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-sm">Tasks</span>
                  <span className="text-sm font-medium">{storageStats.tasks} items</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-sm">Memories</span>
                  <span className="text-sm font-medium">{storageStats.memories} items</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-sm">Conversations</span>
                  <span className="text-sm font-medium">{storageStats.conversations} conversations</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-sm">Approvals</span>
                  <span className="text-sm font-medium">{storageStats.approvals} requests</span>
                </div>
              </div>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="gmail" className="space-y-6">
          <Card className="max-w-2xl">
            <CardHeader className="pb-4">
              <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-4">
                <div className="flex items-start gap-3.5">
                  <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border bg-muted/50">
                    <Mail className="h-5 w-5 text-red-600 dark:text-red-400" aria-hidden="true" />
                  </div>
                  <div className="space-y-1">
                    <CardTitle className="text-lg">Gmail Integration</CardTitle>
                    <CardDescription>
                      Connect your personal Google account so AI Chief of Staff can read inbox context and draft or send emails with your approval.
                    </CardDescription>
                  </div>
                </div>
                {gmail.statusLoading ? (
                  <Badge variant="outline" className="shrink-0">
                    <Loader2 className="mr-1.5 h-3 w-3 animate-spin" />
                    Checking
                  </Badge>
                ) : gmail.connecting ? (
                  <Badge variant="outline" className="shrink-0 border-blue-200 bg-blue-50 text-blue-700 dark:border-blue-800 dark:bg-blue-950/40 dark:text-blue-300">
                    <Loader2 className="mr-1.5 h-3 w-3 animate-spin" />
                    Connecting
                  </Badge>
                ) : gmail.connected ? (
                  <Badge variant="outline" className="shrink-0 border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300">
                    <CheckCircle2 className="mr-1.5 h-3 w-3" />
                    Connected
                  </Badge>
                ) : (
                  <Badge variant="outline" className="shrink-0 text-muted-foreground">
                    Disconnected
                  </Badge>
                )}
              </div>
            </CardHeader>

            <CardContent className="space-y-5">
              {gmail.statusLoading ? (
                <div className="space-y-3 rounded-lg border p-4 animate-pulse">
                  <div className="h-4 w-48 rounded bg-muted" />
                  <div className="h-3 w-64 rounded bg-muted" />
                  <div className="h-9 w-36 rounded bg-muted pt-2" />
                </div>
              ) : gmail.error ? (
                <div className="rounded-lg border border-destructive/40 bg-destructive/5 p-4 space-y-3" role="alert">
                  <div className="flex items-start gap-3">
                    <AlertCircle className="h-5 w-5 text-destructive shrink-0 mt-0.5" aria-hidden="true" />
                    <div className="space-y-1">
                      <p className="text-sm font-semibold text-destructive">Gmail Connection Error</p>
                      <p className="text-sm text-muted-foreground">{gmail.error}</p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <Button
                      type="button"
                      size="sm"
                      onClick={handleConnectGmail}
                      disabled={gmail.connecting}
                    >
                      {gmail.connecting ? (
                        <>
                          <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                          Connecting to Google...
                        </>
                      ) : (
                        <>
                          <RefreshCw className="mr-2 h-4 w-4" />
                          Retry Connection
                        </>
                      )}
                    </Button>
                  </div>
                </div>
              ) : gmail.connected ? (
                <div className="space-y-4">
                  <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 rounded-lg border bg-muted/30 p-4">
                    <div className="flex items-center gap-3">
                      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300">
                        <CheckCircle2 className="h-5 w-5" aria-hidden="true" />
                      </div>
                      <div className="min-w-0">
                        <p className="text-sm font-semibold truncate">
                          {gmail.userEmail || 'Connected Gmail Account'}
                        </p>
                        <p className="text-xs text-muted-foreground">Personal Google account</p>
                      </div>
                    </div>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => setIsDisconnectDialogOpen(true)}
                      disabled={gmail.disconnecting}
                    >
                      Disconnect
                    </Button>
                  </div>

                  <div className="space-y-2 text-sm">
                    <p className="font-medium">Enabled capabilities</p>
                    <ul className="space-y-1.5 text-xs text-muted-foreground list-disc list-inside">
                      <li>Read recent inbox messages and search emails for executive context</li>
                      <li>Create email send proposals that require your explicit approval before delivery</li>
                    </ul>
                  </div>
                </div>
              ) : (
                <div className="space-y-4">
                  <div className="rounded-lg border bg-muted/30 p-4 space-y-2">
                    <p className="text-sm font-medium">What Gmail integration enables</p>
                    <ul className="space-y-1 text-xs text-muted-foreground list-disc list-inside">
                      <li>Summarize and search recent emails from your inbox</li>
                      <li>Draft and send emails only after you review and approve them</li>
                    </ul>
                  </div>

                  <Button
                    type="button"
                    size="sm"
                    onClick={handleConnectGmail}
                    disabled={gmail.connecting}
                  >
                    {gmail.connecting ? (
                      <>
                        <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                        Connecting to Google...
                      </>
                    ) : (
                      <>
                        <Mail className="mr-2 h-4 w-4" />
                        Connect Gmail
                      </>
                    )}
                  </Button>
                </div>
              )}

              <Separator />

              <div className="flex items-start gap-2.5 text-xs text-muted-foreground">
                <Lock className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
                <p>
                  Permissions requested: <span className="font-medium text-foreground">gmail.readonly</span> and{' '}
                  <span className="font-medium text-foreground">gmail.send</span>. OAuth tokens are encrypted at rest,
                  never exposed to the browser, and can be revoked at any time.
                </p>
              </div>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>

      <Dialog open={isDisconnectDialogOpen} onOpenChange={setIsDisconnectDialogOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Disconnect Gmail account?</DialogTitle>
            <DialogDescription>
              This will revoke your Gmail OAuth access and remove stored credentials
              {gmail.userEmail ? ` for ${gmail.userEmail}` : ''}. You can reconnect at any time.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => setIsDisconnectDialogOpen(false)}
              disabled={gmail.disconnecting}
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant="destructive"
              onClick={handleConfirmDisconnectGmail}
              disabled={gmail.disconnecting}
            >
              {gmail.disconnecting ? (
                <>
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                  Disconnecting...
                </>
              ) : (
                'Disconnect Gmail'
              )}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
