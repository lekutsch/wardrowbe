'use client';

import { useState } from 'react';
import { NotebookPen } from 'lucide-react';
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
import { useLogWorn } from '@/lib/hooks/use-wear-check';
import type { Item, Outfit } from '@/lib/types';
import { cn } from '@/lib/utils';
import { OutfitThumbs } from '@/components/outfit-thumbs';
import { DayTakenView, useDayConflict } from '@/components/plans/day-taken';

const LOG_DAYS_BACK = 5;

function shiftDay(iso: string, days: number): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

export function useDayLabel() {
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

/** Pick pieces from the wardrobe, then confirm. Used for Log What I Wore. */
export function PiecesDialog({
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
      <DialogContent className="max-h-dialog grid-cols-1 overflow-y-auto sm:max-w-lg">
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

export { OutfitThumbs };

function LogWornDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const t = useTranslations('wearCheck');
  const dayLabel = useDayLabel();
  const today = useUserToday();
  const describeError = useDescribeError();
  const log = useLogWorn();
  const { conflict, catchTaken, clear } = useDayConflict();
  const days = Array.from({ length: LOG_DAYS_BACK + 1 }, (_, i) => shiftDay(today(), -i));
  const [day, setDay] = useState(days[0]);
  const [pending, setPending] = useState<string[]>([]);

  // A day holds one outfit: if another is planned or worn that day, ask before replacing it.
  const save = async (items: string[], replace: boolean) => {
    try {
      await log.mutateAsync({ worn_on: day, items, replace });
      toast.success(t('log.saved'));
      clear();
      onOpenChange(false);
    } catch (err) {
      if (!replace && (await catchTaken(err, day))) {
        setPending(items);
        return;
      }
      toast.error(describeError(err, t('error')));
    }
  };

  return (
    <>
      <PiecesDialog
        open={open && !conflict}
        onOpenChange={onOpenChange}
        title={t('log.title')}
        description={t('log.body')}
        confirmLabel={t('log.save')}
        busy={log.isPending}
        onConfirm={(items) => save(items, false)}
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
      <Dialog open={open && !!conflict} onOpenChange={(o) => !o && !log.isPending && clear()}>
        <DialogContent className="max-h-dialog grid-cols-1 overflow-y-auto sm:max-w-md">
          {conflict && (
            <DayTakenView
              conflict={conflict}
              busy={log.isPending}
              onCancel={clear}
              onReplace={() => save(pending, true)}
            />
          )}
        </DialogContent>
      </Dialog>
    </>
  );
}

/** Log What I Wore: for a day without a plan, or when something else was worn instead.
 * Planned days count as worn by themselves once they are over (no question asked). */
export function WearCheckCard() {
  const t = useTranslations('wearCheck');
  const [logOpen, setLogOpen] = useState(false);

  return (
    <Card data-testid="wear-check-card">
      <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3 space-y-0">
        <div className="min-w-0 space-y-1.5">
          <CardTitle className="flex items-center gap-2 text-sm font-medium">
            <NotebookPen className="h-4 w-4" aria-hidden="true" />
            {t('title')}
          </CardTitle>
          <CardDescription>{t('description')}</CardDescription>
        </div>
        <Button variant="outline" size="sm" className="shrink-0" onClick={() => setLogOpen(true)}>
          <NotebookPen className="mr-1.5 h-4 w-4" aria-hidden="true" />
          {t('log.open')}
        </Button>
      </CardHeader>
      {logOpen && <LogWornDialog open={logOpen} onOpenChange={setLogOpen} />}
    </Card>
  );
}
