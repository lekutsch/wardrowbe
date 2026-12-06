'use client';

import { useState } from 'react';
import { Loader2 } from 'lucide-react';
import { useLocale, useTranslations } from 'next-intl';
import { addDays } from 'date-fns';

import { Button } from '@/components/ui/button';
import {
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { OutfitThumbs } from '@/components/outfit-thumbs';
import { ApiError } from '@/lib/api';
import { type DayOutfits, fetchDayOutfits } from '@/lib/hooks/use-plans';
import { useOccasionLabel } from '@/lib/hooks/use-translated-constants';
import { useUserToday } from '@/lib/hooks/use-user';
import { formatDate, formatDateKey, parseDateString } from '@/lib/utils';

/** Which day a plan is for: "today", "tomorrow" or a weekday with date. */
export function usePlanDayLabel() {
  const t = useTranslations('plans');
  const locale = useLocale();
  const today = useUserToday();
  return (day: string) => {
    const now = today();
    if (day === now) return t('today');
    if (day === formatDateKey(addDays(parseDateString(now), 1))) return t('tomorrow');
    return formatDate(day, locale, { weekday: 'short', day: 'numeric', month: 'short' });
  };
}

export interface DayConflict {
  day: string;
  outfits: DayOutfits;
}

/**
 * A day holds one outfit. Every action that puts an outfit on a day (plan, move, log what I
 * wore, "worn" feedback) answers PLAN_DAY_TAKEN when another one is there; this turns that
 * answer into the Cancel / Replace question.
 */
export function useDayConflict() {
  const [conflict, setConflict] = useState<DayConflict | null>(null);
  /** True when the error was a taken day and the question is now shown. */
  const catchTaken = async (err: unknown, day: string): Promise<boolean> => {
    if (!(err instanceof ApiError) || err.code !== 'PLAN_DAY_TAKEN') return false;
    try {
      setConflict({ day, outfits: await fetchDayOutfits(day) });
      return true;
    } catch {
      return false;
    }
  };
  return { conflict, catchTaken, clear: () => setConflict(null) };
}

/** What is on the day, and Cancel / Replace. Renders inside a DialogContent. */
export function DayTakenView({
  conflict,
  newName,
  busy,
  onCancel,
  onReplace,
}: {
  conflict: DayConflict;
  /** Name of the outfit that would take the day, when it has one. */
  newName?: string | null;
  busy: boolean;
  onCancel: () => void;
  onReplace: () => void;
}) {
  const t = useTranslations('plans');
  const occasionLabel = useOccasionLabel();
  const dayLabel = usePlanDayLabel();
  const { outfits } = conflict;
  const taken = outfits.plan?.outfit ?? outfits.worn[0] ?? null;
  const isWorn = !outfits.plan && outfits.worn.length > 0;
  const takenName = taken ? taken.name || occasionLabel(taken.occasion) : '';

  return (
    <div className="grid grid-cols-1 gap-4" data-testid="day-taken">
      <DialogHeader>
        <DialogTitle>{t('taken.title', { day: dayLabel(conflict.day) })}</DialogTitle>
        {taken && (
          <DialogDescription>
            {isWorn ? t('taken.worn', { name: takenName }) : t('taken.planned', { name: takenName })}
          </DialogDescription>
        )}
      </DialogHeader>
      {taken && (
        <div className="flex min-w-0 items-center gap-3 rounded-lg border p-3">
          <OutfitThumbs outfit={taken} />
          <span className="min-w-0 truncate text-sm">{takenName}</span>
        </div>
      )}
      <p className="text-sm text-muted-foreground">
        {isWorn
          ? t('taken.replaceWorn')
          : newName
            ? t('taken.replacePlanned', { name: newName })
            : t('taken.replacePlannedAny')}
      </p>
      <DialogFooter className="gap-2">
        <Button variant="outline" disabled={busy} onClick={onCancel}>
          {t('taken.cancel')}
        </Button>
        <Button disabled={busy} onClick={onReplace}>
          {busy && <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />}
          {t('taken.replace')}
        </Button>
      </DialogFooter>
    </div>
  );
}
