'use client';

import { useState } from 'react';
import { Check, NotebookPen, Shirt, X } from 'lucide-react';
import { toast } from 'sonner';
import { useFormatter, useTranslations } from 'next-intl';

import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { ItemPicker } from '@/components/shared/item-picker';
import { useDescribeError } from '@/lib/errors';
import { useUserToday } from '@/lib/hooks/use-user';
import { useOccasionLabel, useTypeLabel } from '@/lib/hooks/use-translated-constants';
import {
  type WearAnswer,
  useAnswerWearCheck,
  useLogWorn,
  useWearChecks,
} from '@/lib/hooks/use-wear-check';
import type { Item, Outfit } from '@/lib/types';
import { cn } from '@/lib/utils';

const LOG_DAYS_BACK = 5;

function shiftDay(iso: string, days: number): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

function useDayLabel() {
  const t = useTranslations('wearCheck');
  const format = useFormatter();
  const today = useUserToday();
  return (iso: string) => {
    const now = today();
    if (iso === now) return t('today');
    if (iso === shiftDay(now, -1)) return t('yesterday');
    return format.dateTime(new Date(`${iso}T00:00:00Z`), {
      weekday: 'long',
      day: 'numeric',
      month: 'short',
      timeZone: 'UTC',
    });
  };
}

/** Pick pieces from the wardrobe, then confirm. Used for "Something else" and Log What I Wore. */
function PiecesDialog({
  open,
  onOpenChange,
  title,
  description,
  confirmLabel,
  busy,
  onConfirm,
  children,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: string;
  confirmLabel: string;
  busy: boolean;
  onConfirm: (itemIds: string[]) => void;
  children?: React.ReactNode;
}) {
  const t = useTranslations('wearCheck');
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const toggle = (item: Item) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(item.id)) next.delete(item.id);
      else next.add(item.id);
      return next;
    });

  return (
    <Dialog open={open} onOpenChange={(o) => !busy && onOpenChange(o)}>
      <DialogContent className="max-h-dialog overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        {children}
        <ItemPicker
          selectedIds={selected}
          onToggle={toggle}
          hideNeedsWash={false}
          heightClass="h-[300px]"
        />
        <DialogFooter className="items-center gap-2 sm:justify-between">
          <span className="text-sm text-muted-foreground">
            {t('selected', { count: selected.size })}
          </span>
          <Button disabled={busy || selected.size === 0} onClick={() => onConfirm(Array.from(selected))}>
            {confirmLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function CheckRow({ outfit, onSomethingElse }: { outfit: Outfit; onSomethingElse: () => void }) {
  const t = useTranslations('wearCheck');
  const occasionLabel = useOccasionLabel();
  const typeLabel = useTypeLabel();
  const dayLabel = useDayLabel();
  const describeError = useDescribeError();
  const answer = useAnswerWearCheck();

  const send = async (value: WearAnswer) => {
    try {
      await answer.mutateAsync({ outfitId: outfit.id, answer: value });
      toast.success(t(value === 'wore' ? 'toast.wore' : 'toast.notThis'));
    } catch (err) {
      toast.error(describeError(err, t('error')));
    }
  };

  return (
    <li className="space-y-3 rounded-lg border p-3" data-testid="wear-check">
      <div className="flex items-center gap-3">
        <div className="flex -space-x-3">
          {outfit.items.slice(0, 4).map((item) => (
            <div
              key={item.id}
              className="h-12 w-12 overflow-hidden rounded-md border-2 border-background bg-muted"
            >
              {item.thumbnail_url || item.image_url ? (
                // eslint-disable-next-line @next/next/no-img-element -- signed private URL
                <img
                  src={item.thumbnail_url || item.image_url || ''}
                  alt={item.name || typeLabel(item.type)}
                  className="h-full w-full object-cover"
                />
              ) : (
                <Shirt className="m-3 h-6 w-6 text-muted-foreground" aria-hidden="true" />
              )}
            </div>
          ))}
        </div>
        <div className="min-w-0">
          <p className="font-medium">{dayLabel(outfit.scheduled_for || '')}</p>
          <p className="truncate text-sm text-muted-foreground">
            {outfit.name || occasionLabel(outfit.occasion)}
            {' · '}
            {t('pieces', { count: outfit.items.length })}
          </p>
        </div>
      </div>
      <p className="text-sm font-medium">{t('question')}</p>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
        <Button size="sm" disabled={answer.isPending} onClick={() => send('wore')}>
          <Check className="mr-1.5 h-4 w-4" aria-hidden="true" />
          {t('wore')}
        </Button>
        <Button
          size="sm"
          variant="outline"
          disabled={answer.isPending}
          onClick={() => send('not_this')}
        >
          <X className="mr-1.5 h-4 w-4" aria-hidden="true" />
          {t('notThis')}
        </Button>
        <Button size="sm" variant="outline" disabled={answer.isPending} onClick={onSomethingElse}>
          {t('somethingElse')}
        </Button>
      </div>
    </li>
  );
}

function LogWornDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const t = useTranslations('wearCheck');
  const dayLabel = useDayLabel();
  const today = useUserToday();
  const describeError = useDescribeError();
  const log = useLogWorn();
  const days = Array.from({ length: LOG_DAYS_BACK + 1 }, (_, i) => shiftDay(today(), -i));
  const [day, setDay] = useState(days[0]);

  return (
    <PiecesDialog
      open={open}
      onOpenChange={onOpenChange}
      title={t('log.title')}
      description={t('log.body')}
      confirmLabel={t('log.save')}
      busy={log.isPending}
      onConfirm={async (items) => {
        try {
          await log.mutateAsync({ worn_on: day, items });
          toast.success(t('log.saved'));
          onOpenChange(false);
        } catch (err) {
          toast.error(describeError(err, t('error')));
        }
      }}
    >
      <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label={t('log.day')}>
        {days.map((d) => (
          <Button
            key={d}
            size="sm"
            role="radio"
            aria-checked={d === day}
            variant={d === day ? 'default' : 'outline'}
            className={cn('h-8')}
            onClick={() => setDay(d)}
          >
            {dayLabel(d)}
          </Button>
        ))}
      </div>
    </PiecesDialog>
  );
}

/** "Did you wear it?" for chosen outfits, plus Log What I Wore. */
export function WearCheckCard() {
  const t = useTranslations('wearCheck');
  const describeError = useDescribeError();
  const { data } = useWearChecks();
  const answer = useAnswerWearCheck();
  const [somethingElseFor, setSomethingElseFor] = useState<Outfit | null>(null);
  const [logOpen, setLogOpen] = useState(false);
  const outfits = data?.outfits ?? [];

  return (
    <Card data-testid="wear-check-card">
      <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3 space-y-0">
        <div className="min-w-0 space-y-1.5">
          <CardTitle>{t('title')}</CardTitle>
          <CardDescription>
            {outfits.length > 0 ? t('description') : t('allAnswered')}
          </CardDescription>
        </div>
        <Button variant="outline" size="sm" className="shrink-0" onClick={() => setLogOpen(true)}>
          <NotebookPen className="mr-1.5 h-4 w-4" aria-hidden="true" />
          {t('log.open')}
        </Button>
      </CardHeader>
      {outfits.length > 0 && (
        <CardContent>
          <ul className="space-y-3">
            {outfits.map((outfit) => (
              <CheckRow
                key={outfit.id}
                outfit={outfit}
                onSomethingElse={() => setSomethingElseFor(outfit)}
              />
            ))}
          </ul>
        </CardContent>
      )}

      {somethingElseFor && (
        <PiecesDialog
          open
          onOpenChange={(o) => !o && setSomethingElseFor(null)}
          title={t('instead.title')}
          description={t('instead.body')}
          confirmLabel={t('instead.save')}
          busy={answer.isPending}
          onConfirm={async (items) => {
            try {
              await answer.mutateAsync({
                outfitId: somethingElseFor.id,
                answer: 'something_else',
                items,
              });
              toast.success(t('toast.instead'));
              setSomethingElseFor(null);
            } catch (err) {
              toast.error(describeError(err, t('error')));
            }
          }}
        />
      )}
      {logOpen && <LogWornDialog open={logOpen} onOpenChange={setLogOpen} />}
    </Card>
  );
}
