'use client';

import { useMemo, useState } from 'react';
import { CalendarCheck, ChevronLeft, ChevronRight, Loader2 } from 'lucide-react';
import { useLocale, useTranslations } from 'next-intl';
import { toast } from 'sonner';
import {
  addDays,
  addMonths,
  eachDayOfInterval,
  endOfMonth,
  endOfWeek,
  isSameMonth,
  startOfMonth,
  startOfWeek,
  subMonths,
} from 'date-fns';

import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { OutfitThumbs } from '@/components/outfit-thumbs';
import { useDescribeError } from '@/lib/errors';
import {
  type Plan,
  PLAN_DAYS_AHEAD,
  useCreatePlan,
  usePlans,
  useUpdatePlan,
} from '@/lib/hooks/use-plans';
import { useOccasionLabel } from '@/lib/hooks/use-translated-constants';
import { useUserToday } from '@/lib/hooks/use-user';
import type { Outfit } from '@/lib/types';
import { cn, formatDate, formatDateKey, parseDateString } from '@/lib/utils';

import { DayTakenView, useDayConflict, usePlanDayLabel } from '@/components/plans/day-taken';

const WEEKDAY_KEYS = ['sun', 'mon', 'tue', 'wed', 'thu', 'fri', 'sat'] as const;

export { usePlanDayLabel };

interface PlanDaySheetProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The look to plan. */
  outfit: Outfit;
  /** Moving an existing plan instead of making one. */
  planId?: string;
  /** The day picked first, e.g. the day a suggestion was made for. */
  initialDay?: string;
  /** The person already chose to swap this day's outfit: planning onto it replaces without
   * asking Cancel / Replace again. Any other day still asks when taken. */
  replaceDay?: string;
  onPlanned?: (plan: Plan) => void;
}

/**
 * "Wear or plan": pick a day from today on, one outfit per day. A taken day shows what is
 * there and offers Cancel or Replace. Every place that chooses an outfit for a day uses this.
 */
export function PlanDaySheet({
  open,
  onOpenChange,
  outfit,
  planId,
  initialDay,
  replaceDay,
  onPlanned,
}: PlanDaySheetProps) {
  const t = useTranslations('plans');
  const tCal = useTranslations('outfits.calendar');
  const locale = useLocale();
  const describeError = useDescribeError();
  const occasionLabel = useOccasionLabel();
  const dayLabel = usePlanDayLabel();
  const todayKey = useUserToday()();
  const lastKey = formatDateKey(addDays(parseDateString(todayKey), PLAN_DAYS_AHEAD));

  const firstDay = initialDay && initialDay >= todayKey ? initialDay : todayKey;
  const [selected, setSelected] = useState<string>(firstDay);
  const [month, setMonth] = useState<Date>(() => startOfMonth(parseDateString(firstDay)));
  const { conflict, catchTaken, clear } = useDayConflict();

  const create = useCreatePlan();
  const update = useUpdatePlan();
  const busy = create.isPending || update.isPending;

  const days = useMemo(
    () =>
      eachDayOfInterval({
        start: startOfWeek(startOfMonth(month), { weekStartsOn: 0 }),
        end: endOfWeek(endOfMonth(month), { weekStartsOn: 0 }),
      }),
    [month]
  );
  const { data: plans } = usePlans(formatDateKey(days[0]), formatDateKey(days[days.length - 1]), open);
  const plannedDays = useMemo(() => new Set((plans ?? []).map((p) => p.day)), [plans]);

  const save = async (replace: boolean) => {
    try {
      const plan = planId
        ? await update.mutateAsync({ planId, day: selected, replace })
        : await create.mutateAsync({ outfit_id: outfit.id, day: selected, replace });
      toast.success(t('planned', { day: dayLabel(selected) }));
      clear();
      onOpenChange(false);
      onPlanned?.(plan);
    } catch (err) {
      if (!replace && (await catchTaken(err, selected))) return;
      toast.error(describeError(err, t('error')));
    }
  };

  const canGoBack = startOfMonth(month) > startOfMonth(parseDateString(todayKey));
  const canGoForward = endOfMonth(month) < parseDateString(lastKey);
  const outfitName = outfit.name || occasionLabel(outfit.occasion);


  return (
    <Dialog open={open} onOpenChange={(o) => !busy && onOpenChange(o)}>
      <DialogContent className="max-h-dialog grid-cols-1 overflow-y-auto sm:max-w-md">
        {conflict ? (
          <DayTakenView
            conflict={conflict}
            newName={outfitName}
            busy={busy}
            onCancel={clear}
            onReplace={() => save(true)}
          />
        ) : (
          <>
            <DialogHeader>
              <DialogTitle>{planId ? t('sheet.moveTitle') : t('sheet.title')}</DialogTitle>
              <DialogDescription>{t('sheet.body')}</DialogDescription>
            </DialogHeader>
            <div className="flex items-center gap-3">
              <OutfitThumbs outfit={outfit} size={10} />
              <span className="min-w-0 truncate text-sm font-medium">{outfitName}</span>
            </div>

            <div data-testid="plan-day-calendar">
              <div className="mb-2 flex items-center justify-between">
                <Button
                  variant="ghost"
                  size="icon"
                  disabled={!canGoBack}
                  onClick={() => setMonth(subMonths(month, 1))}
                  aria-label={tCal('previousMonth')}
                >
                  <ChevronLeft className="h-4 w-4" />
                </Button>
                <span className="font-semibold">
                  {formatDate(month, locale, { month: 'long', year: 'numeric' })}
                </span>
                <Button
                  variant="ghost"
                  size="icon"
                  disabled={!canGoForward}
                  onClick={() => setMonth(addMonths(month, 1))}
                  aria-label={tCal('nextMonth')}
                >
                  <ChevronRight className="h-4 w-4" />
                </Button>
              </div>
              <div className="mb-1 grid grid-cols-7">
                {WEEKDAY_KEYS.map((key) => (
                  <div key={key} className="py-1 text-center text-xs font-medium text-muted-foreground">
                    {tCal(`weekDays.${key}`)}
                  </div>
                ))}
              </div>
              <div className="grid grid-cols-7 gap-1">
                {days.map((day) => {
                  const key = formatDateKey(day);
                  const disabled = key < todayKey || key > lastKey;
                  const isSelected = key === selected;
                  return (
                    <button
                      key={key}
                      type="button"
                      disabled={disabled}
                      onClick={() => setSelected(key)}
                      aria-pressed={isSelected}
                      aria-label={formatDate(day, locale, {
                        weekday: 'long',
                        day: 'numeric',
                        month: 'long',
                      })}
                      className={cn(
                        'relative h-10 w-full rounded-md text-sm transition-colors',
                        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                        !isSameMonth(day, month) && 'text-muted-foreground/50',
                        disabled
                          ? 'cursor-not-allowed text-muted-foreground/30'
                          : 'hover:bg-accent hover:text-accent-foreground',
                        key === todayKey && !isSelected && 'bg-accent font-semibold',
                        isSelected && 'bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground'
                      )}
                    >
                      {day.getDate()}
                      {plannedDays.has(key) && (
                        <span
                          className={cn(
                            'absolute bottom-1 left-1/2 h-1.5 w-1.5 -translate-x-1/2 rounded-full border',
                            isSelected ? 'border-primary-foreground' : 'border-primary'
                          )}
                          aria-hidden="true"
                        />
                      )}
                    </button>
                  );
                })}
              </div>
              <p className="mt-2 flex items-center gap-1.5 text-xs text-muted-foreground">
                <span className="h-2 w-2 rounded-full border border-primary" aria-hidden="true" />
                {t('legendPlanned')}
              </p>
            </div>

            <DialogFooter>
              <Button className="w-full" disabled={busy} onClick={() => save(!!replaceDay && selected === replaceDay)}>
                {busy ? (
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  <CalendarCheck className="mr-2 h-4 w-4" aria-hidden="true" />
                )}
                {t('sheet.confirm', { day: dayLabel(selected) })}
              </Button>
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
