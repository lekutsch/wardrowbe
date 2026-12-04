'use client';

import Link from 'next/link';
import { ArrowLeft, Archive, RotateCcw } from 'lucide-react';
import { toast } from 'sonner';
import { useFormatter, useTranslations } from 'next-intl';

import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { useDescribeError } from '@/lib/errors';
import { useItems } from '@/lib/hooks/use-items';
import { LET_GO_REASONS, type LetGoReason, useRestoreItem } from '@/lib/hooks/use-review';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';

function isKnownReason(reason: string | undefined): reason is LetGoReason {
  return !!reason && (LET_GO_REASONS as readonly string[]).includes(reason);
}

export default function WardrobeArchivePage() {
  const t = useTranslations('review');
  const format = useFormatter();
  const typeLabel = useTypeLabel();
  const describeError = useDescribeError();
  const { data, isLoading } = useItems({ is_archived: true }, 1, 100);
  const restore = useRestoreItem();
  const items = data?.items ?? [];

  const handleRestore = async (id: string, name: string) => {
    try {
      await restore.mutateAsync(id);
      toast.success(t('archive.restored', { name }));
    } catch (err) {
      toast.error(describeError(err, t('error')));
    }
  };

  return (
    <div className="space-y-5">
      <Button variant="ghost" size="sm" asChild className="-ml-2">
        <Link href="/dashboard/wardrobe">
          <ArrowLeft className="mr-1 h-4 w-4" aria-hidden="true" />
          {t('back')}
        </Link>
      </Button>
      <div>
        <h1 className="text-2xl font-bold tracking-tight">{t('archive.title')}</h1>
        <p className="text-sm text-muted-foreground">{t('archive.subtitle')}</p>
      </div>

      {isLoading ? (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="aspect-[3/4] rounded-xl" />
          ))}
        </div>
      ) : items.length === 0 ? (
        <Card>
          <CardContent className="space-y-2 p-6 text-center">
            <Archive className="mx-auto h-8 w-8 text-muted-foreground" aria-hidden="true" />
            <p className="text-sm text-muted-foreground">{t('archive.empty')}</p>
          </CardContent>
        </Card>
      ) : (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          {items.map((item) => {
            const name = item.name || typeLabel(item.type);
            return (
              <Card key={item.id} className="overflow-hidden" data-testid="archived-item">
                <div className="aspect-square bg-muted">
                  {(item.thumbnail_url || item.image_url) && (
                    // eslint-disable-next-line @next/next/no-img-element -- signed private URL
                    <img
                      src={item.thumbnail_url || item.image_url}
                      alt={name}
                      className="h-full w-full object-cover opacity-80"
                    />
                  )}
                </div>
                <CardContent className="space-y-2 p-3">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium capitalize">{name}</p>
                    <p className="truncate text-xs text-muted-foreground">
                      {isKnownReason(item.archive_reason)
                        ? t(`reasons.${item.archive_reason}`)
                        : item.archive_reason || t('archive.noReason')}
                      {item.archived_at &&
                        ` · ${format.dateTime(new Date(item.archived_at), { dateStyle: 'medium' })}`}
                    </p>
                  </div>
                  <Button
                    variant="outline"
                    size="sm"
                    className="w-full"
                    disabled={restore.isPending}
                    onClick={() => handleRestore(item.id, name)}
                  >
                    <RotateCcw className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
                    {t('archive.restore')}
                  </Button>
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
