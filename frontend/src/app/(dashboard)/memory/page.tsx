'use client';

import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Badge } from '@/components/ui/badge';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog';
import { Textarea } from '@/components/ui/textarea';
import { Plus, Search, Filter, Edit, Trash2, Database, Loader2 } from 'lucide-react';
import { useState, useEffect, useCallback } from 'react';
import { cn, getMemoryCategoryColor, formatDate } from '@/lib/utils';
import { api } from '@/lib/api';
import type { UserMemory, UserMemoryCreate } from '@/types/api';
import { toast } from 'sonner';

const categories = ['PREFERENCE', 'FACT', 'WORK_STYLE', 'CONTACT'] as const;

interface MemoryFormData {
  category: 'PREFERENCE' | 'FACT' | 'WORK_STYLE' | 'CONTACT';
  key: string;
  value: string;
  metadata_json: string;
  is_active?: boolean;
}

export default function MemoryPage() {
  const [memories, setMemories] = useState<UserMemory[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('');
  const [isDialogOpen, setIsDialogOpen] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [editingMemory, setEditingMemory] = useState<UserMemory | null>(null);
  const [formData, setFormData] = useState<MemoryFormData>({
    category: 'PREFERENCE',
    key: '',
    value: '',
    metadata_json: '',
    is_active: true,
  });

  const fetchMemories = useCallback(async () => {
    try {
      const data = await api.getMemories({ category: categoryFilter || undefined, limit: 100 });
      setMemories(data);
    } catch (error) {
      console.error('Failed to fetch memories:', error);
      toast.error('Failed to load memories');
    } finally {
      setIsLoading(false);
    }
  }, [categoryFilter]);

  useEffect(() => {
    fetchMemories();
  }, [fetchMemories]);

  const filteredMemories = memories.filter((memory) => {
    const matchesSearch = memory.key.toLowerCase().includes(search.toLowerCase()) ||
      memory.value.toLowerCase().includes(search.toLowerCase());
    return matchesSearch;
  });

  const openCreateDialog = () => {
    setEditingMemory(null);
    setFormData({ category: 'PREFERENCE', key: '', value: '', metadata_json: '' });
    setIsDialogOpen(true);
  };

  const openEditDialog = (memory: UserMemory) => {
    setEditingMemory(memory);
    setFormData({
      category: memory.category,
      key: memory.key,
      value: memory.value,
      metadata_json: JSON.stringify(memory.metadata_json || {}, null, 2),
    });
    setIsDialogOpen(true);
  };

  const handleDelete = async (memoryId: string) => {
    if (!confirm('Are you sure you want to deactivate this memory?')) return;
    try {
      // Backend doesn't have delete endpoint, mark as inactive by re-creating with is_active=false
      const memoryToDeactivate = memories.find(m => m.id === memoryId);
      if (!memoryToDeactivate) {
        toast.error('Memory not found');
        return;
      }
      await api.createMemory({
        category: memoryToDeactivate.category,
        key: memoryToDeactivate.key,
        value: memoryToDeactivate.value,
        metadata_json: memoryToDeactivate.metadata_json || {},
        is_active: false,
      });
      toast.success('Memory deactivated');
      fetchMemories();
    } catch (error) {
      console.error('Failed to deactivate memory:', error);
      toast.error('Failed to deactivate memory');
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSubmitting(true);
    try {
      let metadata = {};
      try {
        metadata = formData.metadata_json ? JSON.parse(formData.metadata_json) : {};
      } catch {
        toast.error('Invalid JSON in metadata');
        setIsSubmitting(false);
        return;
      }

      const submitData: UserMemoryCreate = {
        category: formData.category as UserMemoryCreate['category'],
        key: formData.key,
        value: formData.value,
        metadata_json: metadata,
        is_active: true,
      };

      await api.createMemory(submitData);
      toast.success(editingMemory ? 'Memory updated' : 'Memory added');
      setIsDialogOpen(false);
      fetchMemories();
    } catch (error) {
      console.error('Failed to save memory:', error);
      toast.error('Failed to save memory');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">Memory</h1>
          <p className="text-muted-foreground mt-1">Personal preferences, facts, and contacts</p>
        </div>
        <Button onClick={openCreateDialog} disabled={isLoading}>
          <Plus className="mr-2 h-4 w-4" />
          Add Memory
        </Button>
      </div>

      <Card>
        <CardHeader>
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
            <CardTitle>Memory Vault</CardTitle>
            <div className="flex flex-col sm:flex-row gap-3 w-full sm:w-auto">
              <div className="relative flex-1">
                <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
                <Input
                  placeholder="Search memories..."
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  className="pl-10"
                  disabled={isLoading}
                />
              </div>
              <Select value={categoryFilter} onValueChange={setCategoryFilter} disabled={isLoading}>
                <SelectTrigger className="w-[200px]">
                  <SelectValue placeholder="All Categories" />
                </SelectTrigger>
                <SelectContent>
                  {categories.map((c) => (
                    <SelectItem key={c} value={c}>{c.replace('_', ' ')}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>
        </CardHeader>
        <CardContent>
          <div className="rounded-md border">
            {isLoading ? (
              <div className="flex items-center justify-center py-12">
                <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
              </div>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-[20%]">Category</TableHead>
                    <TableHead className="w-[20%]">Key</TableHead>
                    <TableHead>Value</TableHead>
                    <TableHead className="w-[15%]">Created</TableHead>
                    <TableHead className="w-[60px] text-right">Actions</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {filteredMemories.length === 0 ? (
                    <TableRow>
                      <TableCell colSpan={5} className="text-center py-8 text-muted-foreground">
                        No memories found. Add your first memory to get started.
                      </TableCell>
                    </TableRow>
                  ) : (
                    filteredMemories.map((memory) => (
                      <TableRow key={memory.id}>
                        <TableCell>
                          <Badge variant="outline" className={getMemoryCategoryColor(memory.category)}>
                            {memory.category.replace('_', ' ')}
                          </Badge>
                        </TableCell>
                        <TableCell className="font-mono text-sm">{memory.key}</TableCell>
                        <TableCell className="max-w-[300px] truncate">{memory.value}</TableCell>
                        <TableCell>{formatDate(memory.created_at)}</TableCell>
                        <TableCell className="text-right">
                          <div className="flex items-center justify-end gap-1">
                            <Button variant="ghost" size="icon" onClick={() => openEditDialog(memory)} disabled={isSubmitting}>
                              <Edit className="h-4 w-4" />
                            </Button>
                            <Button variant="ghost" size="icon" className="text-destructive hover:text-destructive" onClick={() => handleDelete(memory.id)} disabled={isSubmitting}>
                              <Trash2 className="h-4 w-4" />
                            </Button>
                          </div>
                        </TableCell>
                      </TableRow>
                    ))
                  )}
                </TableBody>
              </Table>
            )}
          </div>
        </CardContent>
      </Card>

      <Dialog open={isDialogOpen} onOpenChange={setIsDialogOpen}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>{editingMemory ? 'Edit Memory' : 'Add Memory'}</DialogTitle>
          </DialogHeader>
          <form onSubmit={handleSubmit}>
            <div className="grid gap-4 py-4">
              <div className="space-y-2">
                <Label htmlFor="category">Category *</Label>
                <Select value={formData.category} onValueChange={(v) => setFormData({ ...formData, category: v as typeof categories[0] })} disabled={isSubmitting}>
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {categories.map((c) => (
                      <SelectItem key={c} value={c}>{c.replace('_', ' ')}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div className="space-y-2">
                <Label htmlFor="key">Key *</Label>
                <Input
                  id="key"
                  value={formData.key}
                  onChange={(e) => setFormData({ ...formData, key: e.target.value })}
                  placeholder="e.g., beverage_order"
                  required
                  disabled={isSubmitting || !!editingMemory}
                />
                {editingMemory && <p className="text-xs text-muted-foreground">Key cannot be changed after creation</p>}
              </div>
              <div className="space-y-2">
                <Label htmlFor="value">Value *</Label>
                <Textarea
                  id="value"
                  value={formData.value}
                  onChange={(e) => setFormData({ ...formData, value: e.target.value })}
                  placeholder="Enter the memory value"
                  required
                  rows={3}
                  disabled={isSubmitting}
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="metadata_json">Metadata (JSON)</Label>
                <Textarea
                  id="metadata_json"
                  value={formData.metadata_json}
                  onChange={(e) => setFormData({ ...formData, metadata_json: e.target.value })}
                  placeholder='{"key": "value"}'
                  rows={3}
                  className="font-mono text-sm"
                  disabled={isSubmitting}
                />
              </div>
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setIsDialogOpen(false)} disabled={isSubmitting}>
                Cancel
              </Button>
              <Button type="submit" disabled={isSubmitting}>
                {isSubmitting ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : ''}
                {editingMemory ? 'Save Changes' : 'Add Memory'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}