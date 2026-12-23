import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Edit3, Plus } from 'lucide-react';
import { listCategories } from '@/api/events';
import { createCategory, renameCategory } from '@/api/admin';
import { Button } from '@/components/ui/Button';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { Input } from '@/components/ui/FormControls';
import { ErrorBanner, PageHeader } from '@/components/ui/Feedback';
import { Modal } from '@/components/ui/Modal';
import { ResponsiveDataView } from '@/components/ui/ResponsiveDataView';
import { getErrorMessage } from '@/lib/errors';
import type { CategoryRead } from '@/types/api';

export function AdminCategoriesPage() {
  const queryClient = useQueryClient();
  const [newName, setNewName] = useState('');
  const [editing, setEditing] = useState<CategoryRead | null>(null);
  const [editName, setEditName] = useState('');

  const query = useQuery({ queryKey: ['categories'], queryFn: listCategories });

  const createMutation = useMutation({
    mutationFn: () => createCategory({ name: newName.trim() }),
    onSuccess: (cat) => {
      setNewName('');
      toast.success(`Created category "${cat.name}".`);
      queryClient.invalidateQueries({ queryKey: ['categories'] });
    },
    onError: (err) => toast.error(getErrorMessage(err)),
  });

  const renameMutation = useMutation({
    mutationFn: () => renameCategory(editing!.id, { name: editName.trim() }),
    onSuccess: (cat) => {
      setEditing(null);
      toast.success(`Renamed to "${cat.name}".`);
      queryClient.invalidateQueries({ queryKey: ['categories'] });
    },
    onError: (err) => toast.error(getErrorMessage(err)),
  });

  return (
    <div className="max-w-3xl">
      <PageHeader
        title="Categories"
        description="Categories power public event filters and organizer event forms."
      />

      <Card className="mb-5">
        <CardHeader title="Create Category" />
        <CardContent>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (newName.trim()) createMutation.mutate();
            }}
            className="flex flex-col gap-3 sm:flex-row sm:items-end"
          >
            <Input
              label="Category name"
              placeholder="e.g. Comedy, Tech Summits, Workshops"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
            />
            <Button type="submit" loading={createMutation.isPending} disabled={!newName.trim()}>
              <Plus className="h-4 w-4" />
              Create
            </Button>
          </form>
        </CardContent>
      </Card>

      {query.isError && (
        <ErrorBanner message={getErrorMessage(query.error)} className="mb-5" />
      )}

      <Card>
        <CardHeader title={`Existing Categories (${query.data?.length ?? 0})`} />
        <CardContent>
          <ResponsiveDataView
            data={query.data ?? []}
            keyExtractor={(cat) => cat.id}
            empty={<p className="py-8 text-center text-sm text-[#847C99]">No categories yet.</p>}
            columns={[
              { key: 'id', header: 'ID', render: (cat) => <span className="font-mono text-xs text-[#847C99]">#{cat.id}</span> },
              { key: 'name', header: 'Name', render: (cat) => <span className="font-semibold text-[#161224]">{cat.name}</span> },
              { key: 'slug', header: 'Slug', render: (cat) => <span className="font-mono text-xs text-[#5B546D]">{cat.slug}</span> },
              {
                key: 'act',
                header: 'Action',
                align: 'right',
                render: (cat) => (
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => {
                      setEditing(cat);
                      setEditName(cat.name);
                    }}
                  >
                    <Edit3 className="h-3.5 w-3.5" />
                    Rename
                  </Button>
                ),
              },
            ]}
            renderMobileCard={(cat) => (
              <div className="flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <p className="font-display text-sm font-bold text-[#161224]">{cat.name}</p>
                  <p className="font-mono text-[11px] text-[#847C99]">
                    #{cat.id} · {cat.slug}
                  </p>
                </div>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setEditing(cat);
                    setEditName(cat.name);
                  }}
                >
                  <Edit3 className="h-3.5 w-3.5" />
                  Rename
                </Button>
              </div>
            )}
          />
        </CardContent>
      </Card>

      <Modal
        open={Boolean(editing)}
        onClose={() => setEditing(null)}
        title={`Rename "${editing?.name ?? ''}"`}
        footer={
          <>
            <Button variant="outline" onClick={() => setEditing(null)}>Cancel</Button>
            <Button loading={renameMutation.isPending} disabled={!editName.trim()} onClick={() => renameMutation.mutate()}>
              Save Name
            </Button>
          </>
        }
      >
        <Input label="New name" value={editName} onChange={(e) => setEditName(e.target.value)} />
      </Modal>
    </div>
  );
}
