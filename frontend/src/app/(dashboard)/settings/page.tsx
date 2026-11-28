'use client';

import { useAuth } from '@/lib/auth';
import { useState, useEffect } from 'react';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Separator } from '@/components/ui/separator';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { User, Shield, Bell, Database, LogOut, Key, Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { cn } from '@/lib/utils';
import { api } from '@/lib/api';
import type { User as UserType, Task, UserMemory, Conversation } from '@/types/api';

export default function SettingsPage() {
  const { user, logout, refreshUser } = useAuth();
  const [activeTab, setActiveTab] = useState('profile');
  const [isLoading, setIsLoading] = useState(false);
  const [storageStats, setStorageStats] = useState({ tasks: 0, memories: 0, conversations: 0, approvals: 0 });

  const profileData = {
    full_name: user?.full_name || '',
    email: user?.email || '',
    timezone: 'America/New_York',
    language: 'en',
  };

  const notificationsData = {
    email_notifications: true,
    task_reminders: true,
    approval_requests: true,
    weekly_summary: false,
  };

  const securityData = {
    current_password: '',
    new_password: '',
    confirm_password: '',
  };

  const fetchStorageStats = async () => {
    try {
      const [tasks, memories, conversations, approvals] = await Promise.all([
        api.getTasks({ limit: 1000 }),
        api.getMemories({ limit: 1000 }),
        api.getConversations({ limit: 1000 }),
        api.getApprovals({ limit: 1000 }),
      ]);
      setStorageStats({
        tasks: tasks.length,
        memories: memories.length,
        conversations: conversations.length,
        approvals: approvals.length,
      });
    } catch (error) {
      console.error('Failed to fetch storage stats:', error);
    }
  };

  useEffect(() => {
    fetchStorageStats();
  }, [user]);

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    // Backend doesn't have profile update endpoint yet
    toast.info('Profile update not yet implemented in backend');
    setIsLoading(false);
  };

  const handleSaveNotifications = async (e: React.FormEvent) => {
    e.preventDefault();
    // Backend doesn't have notifications endpoint yet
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
    // Backend doesn't have password change endpoint yet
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
        <TabsList className="grid w-full grid-cols-4">
          <TabsTrigger value="profile"><User className="mr-2 h-4 w-4" /> Profile</TabsTrigger>
          <TabsTrigger value="notifications"><Bell className="mr-2 h-4 w-4" /> Notifications</TabsTrigger>
          <TabsTrigger value="security"><Shield className="mr-2 h-4 w-4" /> Security</TabsTrigger>
          <TabsTrigger value="data"><Database className="mr-2 h-4 w-4" /> Data</TabsTrigger>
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
                <div className="flex items_center justify-between">
                  <span className="text-sm">Approvals</span>
                  <span className="text-sm font-medium">{storageStats.approvals} requests</span>
                </div>
              </div>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </div>
  );

  // Helper functions for state updates
  function setProfileData(data: typeof profileData) {
    Object.assign(profileData, data);
  }
  function setNotificationsData(data: typeof notificationsData) {
    Object.assign(notificationsData, data);
  }
  function setSecurityData(data: typeof securityData) {
    Object.assign(securityData, data);
  }
}