'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import { Archive, ArrowLeft, Check, HelpCircle, HandHeart, Loader2, PartyPopper } from 'lucide-react';
import { toast } from 'sonner';
import { useFormatter, useTranslations } from 'next-intl';

import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Skeleton } from '@/components/ui/skeleton';
import { useDescribeError } from '@/lib/errors';
import {
  LET_GO_REASONS,
  type LetGoReason,
  type ReviewQueue,
  type ReviewDecision,
  useReviewDecision,
  useReviewQueue,
  useUndoReview,
} from '@/lib/hooks/use-review';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { Item } from '@/lib/types';

type Counts = Record<ReviewDecision, number>;
const NO_COUNTS: Counts = { keep: 0, unsure: 0, let_go: 0 };

export default function WardrobeReviewPage() {
  const t = useTranslations('review');
  const format = useFormatter();
  const typeLabel = useTypeLabel();
  const describeError = useDescribeError();
  const { data, isLoading, isFetching, refetch, error } = useReviewQueue();
  const decide = useReviewDecision();
  const undo = useUndoReview();

  const [answered, setAnswered] = useState<Set<string>>(new Set());
  const [counts, setCounts] = useState<Counts>(NO_COUNTS);
  const [letGoOpen, setLetGoOpen] = useState(false);

  const current: Item | undefined = useMemo(
    () => data?.items.find((item) => !answered.has(item.id)),
    [data, answered]
  );
  // Answered pieces drop out of the server's count once the queue is reloaded.
  const left = data
    ? Math.max(0, data.remaining - data.items.filter((item) => answered.has(item.id)).length)
    : 0;

  // This batch is done but more pieces are waiting: load the next ones (once per batch).
  const reloadedFor = useRef<ReviewQueue | null>(null);
  useEffect(() => {
    if (data && !current && left > 0 && !isFetching && reloadedFor.current !== data) {
      reloadedFor.current = data;
      refetch();
    }
  }, [data, current, left, isFetching, refetch]);
  const loadingMore = !current && left > 0 && reloadedFor.current !== data;

  const answer = async (decision: ReviewDecision, reason?: LetGoReason | null) => {
    if (!current) return;
    const item = current;
    try {
      await decide.mutateAsync({ itemId: item.id, decision, reason });
    } catch (err) {
      toast.error(describeError(err, t('error')));
      return;
    }
    setLetGoOpen(false);
    setAnswered((prev) => new Set(prev).add(item.id));
    setCounts((prev) => ({ ...prev, [decision]: prev[decision] + 1 }));
    const name = item.name || typeLabel(item.type);
    toast.success(t(`toast.${decision}`, { name }), {
      action: {
        label: t('undo'),
        onClick: async () => {
          try {
            await undo.mutateAsync(item.id);
            setAnswered((prev) => {
              const next = new Set(prev);
              next.delete(item.id);
              return next;
            });
            setCounts((prev) => ({ ...prev, [decision]: Math.max(0, prev[decision] - 1) }));
          } catch (err) {
            toast.error(describeError(err, t('error')));
          }
        },
      },
    });
  };

  const busy = decide.isPending;

  return (
    <div className="mx-auto max-w-md space-y-5">
      <div className="flex items-center justify-between gap-2">
        <Button variant="ghost" size="sm" asChild className="-ml-2">
          <Link href="/dashboard/wardrobe">
            <ArrowLeft className="mr-1 h-4 w-4" aria-hidden="true" />
            {t('back')}
          </Link>
        </Button>
        <Button variant="ghost" size="sm" asChild>
          <Link href="/dashboard/wardrobe/archive">
            <Archive className="mr-1 h-4 w-4" aria-hidden="true" />
            {t('archiveLink')}
          </Link>
        </Button>
      </div>

      <div>
        <h1 className="text-2xl font-bold tracking-tight">{t('title')}</h1>
        <p className="text-sm text-muted-foreground">{t('subtitle')}</p>
      </div>

      {isLoading || loadingMore || (isFetching && !current) ? (
        <Skeleton className="h-[50vh] w-full rounded-xl" />
      ) : error ? (
        <Card>
          <CardContent className="space-y-3 p-6 text-center">
            <p className="text-sm text-muted-foreground">{describeError(error, t('loadError'))}</p>
            <Button variant="outline" onClick={() => refetch()}>
              {t('retry')}
            </Button>
          </CardContent>
        </Card>
      ) : current ? (
        <>
          <p className="text-sm text-muted-foreground" aria-live="polite">
            {t('left', { count: left })}
          </p>
          <Card className="overflow-hidden" data-testid="review-card">
            <div className="relative h-[38vh] min-h-48 bg-muted sm:h-auto sm:aspect-[3/4]">
              {(current.medium_url || current.image_url) && (
                // eslint-disable-next-line @next/next/no-img-element -- signed private URL
                <img
                  src={current.medium_url || current.image_url}
                  alt={current.name || typeLabel(current.type)}
                  className="h-full w-full object-contain"
                />
              )}
            </div>
            <CardContent className="space-y-1 p-4">
              <p className="font-semibold capitalize">
                {current.name || typeLabel(current.type)}
              </p>
              <p className="text-sm text-muted-foreground">
                {t('added', {
                  date: format.dateTime(new Date(current.created_at), { dateStyle: 'medium' }),
                })}
                {' · '}
                {current.last_worn_at
                  ? t('lastWorn', {
                      date: format.dateTime(new Date(`${current.last_worn_at}T00:00:00Z`), {
                        dateStyle: 'medium',
                        timeZone: 'UTC',
                      }),
                    })
                  : t('neverWorn')}
              </p>
              {current.wear_count > 0 && (
                <p className="text-sm text-muted-foreground">
                  {t('wears', { count: current.wear_count })}
                </p>
              )}
            </CardContent>
          </Card>

          <div className="grid grid-cols-3 gap-2">
            <Button
              variant="outline"
              className="h-auto flex-col gap-1 py-3"
              disabled={busy}
              onClick={() => answer('keep')}
            >
              <Check className="h-5 w-5 text-emerald-600" aria-hidden="true" />
              {t('keep')}
            </Button>
            <Button
              variant="outline"
              className="h-auto flex-col gap-1 py-3"
              disabled={busy}
              onClick={() => answer('unsure')}
            >
              <HelpCircle className="h-5 w-5 text-amber-600" aria-hidden="true" />
              {t('unsure')}
            </Button>
            <Button
              variant="outline"
              className="h-auto flex-col gap-1 py-3"
              disabled={busy}
              onClick={() => setLetGoOpen(true)}
            >
              <HandHeart className="h-5 w-5 text-rose-600" aria-hidden="true" />
              {t('letGo')}
            </Button>
          </div>
          <p className="text-center text-xs text-muted-foreground">{t('hint')}</p>
        </>
      ) : (
        <Card>
          <CardContent className="space-y-4 p-6 text-center" data-testid="review-done">
            <PartyPopper className="mx-auto h-10 w-10 text-primary" aria-hidden="true" />
            <div>
              <p className="text-lg font-semibold">{t('done.title')}</p>
              <p className="text-sm text-muted-foreground">{t('done.body')}</p>
            </div>
            <div className="grid grid-cols-3 gap-2 text-center">
              {(['keep', 'unsure', 'let_go'] as const).map((key) => (
                <div key={key} className="rounded-lg bg-muted/60 p-2">
                  <p className="text-xl font-bold">{counts[key]}</p>
                  <p className="text-xs text-muted-foreground">{t(`done.${key}`)}</p>
                </div>
              ))}
            </div>
            <Button asChild>
              <Link href="/dashboard/wardrobe">{t('done.backToWardrobe')}</Link>
            </Button>
          </CardContent>
        </Card>
      )}

      <Dialog open={letGoOpen} onOpenChange={(open) => !busy && setLetGoOpen(open)}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>{t('reason.title')}</DialogTitle>
            <DialogDescription>{t('reason.body')}</DialogDescription>
          </DialogHeader>
          <div className="grid grid-cols-1 gap-2">
            {LET_GO_REASONS.map((reason) => (
              <Button
                key={reason}
                variant="outline"
                className="justify-start"
                disabled={busy}
                onClick={() => answer('let_go', reason)}
              >
                {t(`reasons.${reason}`)}
              </Button>
            ))}
            <Button variant="ghost" disabled={busy} onClick={() => answer('let_go', null)}>
              {busy && <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />}
              {t('reason.skip')}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
