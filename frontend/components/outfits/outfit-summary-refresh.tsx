'use client';

import { useEffect, useRef } from 'react';
import { useTranslations } from 'next-intl';
import { AlertTriangle, Loader2, RefreshCw } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { useDescribeError } from '@/lib/errors';
import { useRefreshOutfitSummary } from '@/lib/hooks/use-outfits';

// After pieces of an AI outfit were changed, its headline, highlights and tip are rewritten by
// the AI. This asks for that once when the page opens, shows that it is running, and on failure
// keeps the old text with a note and a button to try again.
export function useOutfitSummaryRefresh(outfitId: string | undefined, stale: boolean) {
  const mutation = useRefreshOutfitSummary();
  const triedFor = useRef<string | null>(null);
  const { mutate } = mutation;

  useEffect(() => {
    if (!outfitId || !stale || triedFor.current === outfitId) return;
    triedFor.current = outfitId;
    mutate(outfitId);
  }, [outfitId, stale, mutate]);

  return {
    refreshing: mutation.isPending,
    error: mutation.error,
    retry: () => outfitId && mutation.mutate(outfitId),
  };
}

export function OutfitSummaryStatus({
  refreshing,
  error,
  onRetry,
}: {
  refreshing: boolean;
  error: unknown;
  onRetry: () => void;
}) {
  const t = useTranslations('outfits.summary');
  const describeError = useDescribeError();

  if (refreshing) {
    return (
      <p
        className="mt-2 flex items-center gap-1.5 text-xs text-muted-foreground"
        role="status"
        data-testid="summary-refreshing"
      >
        <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
        {t('refreshing')}
      </p>
    );
  }

  return (
    <div
      className="mt-2 flex flex-wrap items-center gap-2 text-xs text-amber-700 dark:text-amber-400"
      data-testid="summary-stale"
    >
      <AlertTriangle className="h-3 w-3 shrink-0" aria-hidden="true" />
      <span className="flex-1 min-w-0">
        {t('stale')}
        {error ? ` ${describeError(error, '')}` : ''}
      </span>
      <Button size="sm" variant="outline" className="h-7 text-xs" onClick={onRetry}>
        <RefreshCw className="h-3 w-3 mr-1" aria-hidden="true" />
        {t('retry')}
      </Button>
    </div>
  );
}
