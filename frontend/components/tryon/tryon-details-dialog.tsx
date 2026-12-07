'use client';

import { useState } from 'react';
import { Clock, Download, Loader2, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { useFormatter, useTranslations } from 'next-intl';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { CompareSlider } from '@/components/tryon/compare-slider';
import { isRunning, useDeleteTryOn, type TryOn } from '@/lib/hooks/use-tryon';
import { useDescribeError } from '@/lib/errors';
import { cn } from '@/lib/utils';

const STATUS_STYLE: Record<TryOn['status'], string> = {
  pending: 'border-amber-200 bg-amber-50 text-amber-700',
  processing: 'border-sky-200 bg-sky-50 text-sky-700',
  completed: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  failed: 'border-red-200 bg-red-50 text-red-700',
};

export function TryOnStatusBadge({ status }: { status: TryOn['status'] }) {
  const t = useTranslations('tryon.status');
  return (
    <Badge variant="outline" className={cn('font-medium', STATUS_STYLE[status])}>
      {t(status)}
    </Badge>
  );
}

interface TryOnDetailsDialogProps {
  tryOn: TryOn | null;
  onOpenChange: (open: boolean) => void;
  onRetry?: (tryOn: TryOn) => void;
}

export function TryOnDetailsDialog({ tryOn, onOpenChange, onRetry }: TryOnDetailsDialogProps) {
  const t = useTranslations('tryon');
  const format = useFormatter();
  const describeError = useDescribeError();
  const deleteTryOn = useDeleteTryOn();
  const [confirmOpen, setConfirmOpen] = useState(false);

  if (!tryOn) return null;

  const handleDelete = async () => {
    try {
      await deleteTryOn.mutateAsync(tryOn.id);
      toast.success(t('details.deleted'));
      setConfirmOpen(false);
      onOpenChange(false);
    } catch (error) {
      toast.error(describeError(error, t('details.deleteError')));
    }
  };

  const downloadUrl = tryOn.result_image_url
    ? `${tryOn.result_image_url}${tryOn.result_image_url.includes('?') ? '&' : '?'}download=true`
    : null;

  return (
    <>
      <Dialog open onOpenChange={onOpenChange}>
        <DialogContent className="max-h-dialog grid-cols-1 overflow-y-auto sm:max-w-lg">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              {t('details.title')}
              <TryOnStatusBadge status={tryOn.status} />
            </DialogTitle>
            <DialogDescription className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span>
                {format.dateTime(new Date(tryOn.created_at), {
                  dateStyle: 'medium',
                  timeStyle: 'short',
                })}
              </span>
              {tryOn.duration_ms != null && (
                <span className="inline-flex items-center gap-1">
                  <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                  {t('details.seconds', { seconds: (tryOn.duration_ms / 1000).toFixed(1) })}
                </span>
              )}
              {tryOn.model && <span className="truncate">{tryOn.model}</span>}
            </DialogDescription>
          </DialogHeader>

          {tryOn.status === 'completed' && tryOn.person_image_url && tryOn.result_image_url ? (
            <CompareSlider
              beforeSrc={tryOn.person_image_url}
              afterSrc={tryOn.result_image_url}
              beforeLabel={t('details.original')}
              afterLabel={t('details.result')}
              sliderLabel={t('details.slider')}
              // Leaves room for the header, the pieces and Download/Delete on any screen.
              maxHeight="max(14rem, min(60dvh, 100dvh - 22rem))"
            />
          ) : (
            <div className="relative overflow-hidden rounded-xl bg-muted">
              {tryOn.person_image_url && (
                // eslint-disable-next-line @next/next/no-img-element -- signed private URL
                <img
                  src={tryOn.person_image_url}
                  alt={t('details.original')}
                  className={cn(
                    'mx-auto max-h-[max(14rem,min(60dvh,100dvh-22rem))] w-auto max-w-full object-contain',
                    isRunning(tryOn) && 'opacity-60'
                  )}
                />
              )}
              <div className="absolute inset-x-0 bottom-0 flex items-center gap-2 bg-black/60 p-3 text-sm text-white">
                {isRunning(tryOn) ? (
                  <>
                    <Loader2 className="h-4 w-4 shrink-0 animate-spin" aria-hidden="true" />
                    {t('details.working')}
                  </>
                ) : (
                  <span>{t('details.failed')}</span>
                )}
              </div>
            </div>
          )}

          {tryOn.status === 'failed' && tryOn.error && (
            <p className="break-words text-xs text-muted-foreground">{tryOn.error}</p>
          )}

          <div className="space-y-2 rounded-lg bg-muted/60 p-3">
            <p className="text-sm font-medium">
              {t('details.garmentUsed', { count: tryOn.garments.length })}
            </p>
            <ul className="space-y-2">
              {tryOn.garments.map((garment, index) => (
                <li key={`${garment.item_id ?? 'upload'}-${index}`} className="flex items-center gap-3">
                  <div className="h-12 w-12 shrink-0 overflow-hidden rounded-md border bg-background">
                    {garment.image_url && (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img src={garment.image_url} alt="" className="h-full w-full object-cover" />
                    )}
                  </div>
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium capitalize">{garment.label}</p>
                    <p className="text-xs text-muted-foreground">
                      {t(`categories.${tryOn.category}`)}
                    </p>
                  </div>
                </li>
              ))}
            </ul>
            {tryOn.skipped.length > 0 && (
              <p className="text-xs text-muted-foreground">
                {t('details.skipped', { items: tryOn.skipped.map((g) => g.label).join(', ') })}
              </p>
            )}
          </div>

          <div className="flex items-center justify-between gap-2 border-t pt-3">
            {downloadUrl ? (
              <Button variant="ghost" asChild>
                <a href={downloadUrl} download>
                  <Download className="mr-2 h-4 w-4" aria-hidden="true" />
                  {t('details.download')}
                </a>
              </Button>
            ) : tryOn.status === 'failed' && onRetry ? (
              <Button variant="ghost" onClick={() => onRetry(tryOn)}>
                {t('details.tryAgain')}
              </Button>
            ) : (
              <span />
            )}
            <Button
              variant="ghost"
              className="text-destructive hover:text-destructive"
              onClick={() => setConfirmOpen(true)}
            >
              <Trash2 className="mr-2 h-4 w-4" aria-hidden="true" />
              {t('details.delete')}
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      <AlertDialog open={confirmOpen} onOpenChange={setConfirmOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t('details.deleteTitle')}</AlertDialogTitle>
            <AlertDialogDescription>{t('details.deleteBody')}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t('details.cancel')}</AlertDialogCancel>
            <AlertDialogAction
              onClick={(e) => {
                e.preventDefault();
                handleDelete();
              }}
              disabled={deleteTryOn.isPending}
            >
              {t('details.delete')}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
