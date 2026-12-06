'use client';

import { useState } from 'react';
import Link from 'next/link';
import { addDays } from 'date-fns';
import {
  CalendarClock,
  CalendarDays,
  CheckCircle2,
  Droplets,
  History,
  Repeat,
  Shirt,
  Sparkles,
  Trash2,
  Umbrella,
} from 'lucide-react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { LookPickerDialog } from '@/components/plans/look-picker-dialog';
import { PlanDaySheet } from '@/components/plans/plan-day-sheet';
import { OutfitThumbs } from '@/components/wear-check-card';
import { useDescribeError } from '@/lib/errors';
import { useAiUiEnabled } from '@/lib/hooks/use-features';
import {
  type Plan,
  SUGGEST_DAYS_AHEAD,
  useCreatePlan,
  useDayOutfits,
  useDeletePlan,
  useUpdatePlan,
} from '@/lib/hooks/use-plans';
import { usePreferences } from '@/lib/hooks/use-preferences';
import { useOccasionLabel, useWeatherConditionLabel } from '@/lib/hooks/use-translated-constants';
import { useUserToday } from '@/lib/hooks/use-user';
import type { DayWeather } from '@/lib/hooks/use-weather';
import { displayValue, tempSymbol, type TempUnit } from '@/lib/temperature';
import type { Outfit } from '@/lib/types';
import { formatDateKey, parseDateString } from '@/lib/utils';

/** Link to a suggestion for a day that can still be planned. */
export function useSuggestHref() {
  const aiUiEnabled = useAiUiEnabled();
  const today = useUserToday()();
  const last = formatDateKey(addDays(parseDateString(today), SUGGEST_DAYS_AHEAD));
  return (day: string) =>
    aiUiEnabled && day >= today && day <= last ? `/dashboard/suggest?day=${day}` : null;
}

/** A day's weather: temperatures, sky and rain chance, marked when it is the usual weather of
 * that date (more than 7 days ahead), plus "take an umbrella" when rain is likely. */
export function ForecastLine({ forecast }: { forecast: DayWeather | null | undefined }) {
  const t = useTranslations('plans');
  const { data: prefs } = usePreferences();
  const conditionLabel = useWeatherConditionLabel();
  const unit: TempUnit = prefs?.temperature_unit === 'fahrenheit' ? 'fahrenheit' : 'celsius';
  if (!forecast) return null;
  return (
    <div className="space-y-1">
      <p className="flex flex-wrap items-center gap-x-2 text-sm text-muted-foreground">
        <span>
          {displayValue(forecast.temp_min, unit)}
          {' – '}
          {displayValue(forecast.temp_max, unit)}
          {tempSymbol(unit)}
        </span>
        <span>{conditionLabel(forecast.condition)}</span>
        {forecast.precipitation_chance > 0 && (
          <span className="flex items-center gap-0.5">
            <Droplets className="h-3 w-3" aria-hidden="true" />
            {forecast.precipitation_chance}%
          </span>
        )}
        {forecast.source === 'history' && (
          <span className="flex items-center gap-0.5" title={t('weather.usualHint')}>
            <History className="h-3 w-3" aria-hidden="true" />
            {t('weather.usual')}
          </span>
        )}
      </p>
      {forecast.umbrella && (
        <p
          className="flex items-center gap-1.5 text-sm font-medium text-blue-700 dark:text-blue-300"
          data-testid="umbrella-hint"
        >
          <Umbrella className="h-4 w-4 shrink-0" aria-hidden="true" />
          {t(forecast.source === 'history' ? 'weather.umbrellaUsual' : 'weather.umbrella')}
        </p>
      )}
    </div>
  );
}

function OutfitLine({ outfit, href }: { outfit: Outfit; href: string }) {
  const occasionLabel = useOccasionLabel();
  return (
    <Link href={href} className="flex min-w-0 items-center gap-3 rounded-md hover:opacity-80">
      <OutfitThumbs outfit={outfit} />
      <span className="min-w-0 line-clamp-2 break-words font-medium">
        {outfit.name || occasionLabel(outfit.occasion)}
      </span>
    </Link>
  );
}

function PlanActions({ plan, isPast }: { plan: Plan; isPast: boolean }) {
  const t = useTranslations('plans');
  const describeError = useDescribeError();
  const suggestHref = useSuggestHref();
  const update = useUpdatePlan();
  const remove = useDeletePlan();
  const [moveOpen, setMoveOpen] = useState(false);
  const [swapOpen, setSwapOpen] = useState(false);

  const swap = async (outfit: Outfit) => {
    try {
      await update.mutateAsync({ planId: plan.id, outfit_id: outfit.id });
      toast.success(t('swapped'));
      setSwapOpen(false);
    } catch (err) {
      toast.error(describeError(err, t('error')));
    }
  };

  const unplan = async () => {
    try {
      await remove.mutateAsync(plan.id);
      toast.success(t('removed'));
    } catch (err) {
      toast.error(describeError(err, t('error')));
    }
  };

  return (
    <div className="flex flex-wrap gap-2">
      {!isPast && (
        <>
          <Button size="sm" variant="outline" onClick={() => setMoveOpen(true)}>
            <CalendarDays className="mr-1.5 h-4 w-4" aria-hidden="true" />
            {t('actions.move')}
          </Button>
          <Button size="sm" variant="outline" onClick={() => setSwapOpen(true)}>
            <Repeat className="mr-1.5 h-4 w-4" aria-hidden="true" />
            {t('actions.swap')}
          </Button>
        </>
      )}
      <Button
        size="sm"
        variant="ghost"
        className="text-muted-foreground"
        disabled={remove.isPending}
        onClick={unplan}
      >
        <Trash2 className="mr-1.5 h-4 w-4" aria-hidden="true" />
        {t('actions.remove')}
      </Button>
      {moveOpen && (
        <PlanDaySheet
          open
          onOpenChange={setMoveOpen}
          outfit={plan.outfit}
          planId={plan.id}
          initialDay={plan.day}
        />
      )}
      {swapOpen && (
        <LookPickerDialog
          open
          onOpenChange={setSwapOpen}
          onPick={swap}
          busy={update.isPending}
          suggestHref={suggestHref(plan.day)}
        />
      )}
    </div>
  );
}

/**
 * One day's outfit: what was worn, or the plan with its actions, or a way to plan one.
 * Used for "Outfit of the day" and "for tomorrow" on the dashboard and for the selected day
 * in the calendars, so a day reads and works the same everywhere.
 */
export function DayPlanPanel({
  day,
  title,
  forecast,
  emptyHint = true,
  showWorn = true,
}: {
  day: string;
  title?: string;
  forecast?: DayWeather | null;
  emptyHint?: boolean;
  /** The calendars list worn outfits as cards already. */
  showWorn?: boolean;
}) {
  const t = useTranslations('plans');
  const describeError = useDescribeError();
  const today = useUserToday()();
  const suggestHref = useSuggestHref();
  const { data, isLoading } = useDayOutfits(day);
  const create = useCreatePlan();
  const [pickOpen, setPickOpen] = useState(false);
  // A plan counts as worn once its day is over (the server turns it into a wear record).
  const isPast = day < today;

  const pick = async (outfit: Outfit) => {
    try {
      await create.mutateAsync({ outfit_id: outfit.id, day });
      toast.success(t('plannedShort'));
      setPickOpen(false);
    } catch (err) {
      toast.error(describeError(err, t('error')));
    }
  };

  const plan = data?.plan ?? null;
  const worn = data?.worn ?? [];

  return (
    <div className="space-y-3" data-testid={`day-plan-${day}`}>
      {(title || forecast) && (
        <div className="space-y-0.5">
          {title && <p className="font-semibold">{title}</p>}
          <ForecastLine forecast={forecast} />
        </div>
      )}
      {isLoading ? (
        <Skeleton className="h-12 w-full" />
      ) : worn.length > 0 ? (
        !showWorn ? null : <div className="space-y-2">
          {worn.map((outfit) => (
            <div key={outfit.id} className="flex items-center justify-between gap-2">
              <OutfitLine outfit={outfit} href={`/dashboard/outfits/${outfit.id}`} />
              <Badge variant="secondary" className="shrink-0">
                <CheckCircle2 className="mr-1 h-3 w-3" aria-hidden="true" />
                {t('worn')}
              </Badge>
            </div>
          ))}
        </div>
      ) : plan ? (
        <div className="space-y-3">
          <div className="flex items-center justify-between gap-2">
            <OutfitLine outfit={plan.outfit} href={`/dashboard/outfits/${plan.outfit.id}`} />
            <Badge variant="outline" className="shrink-0">
              <CalendarClock className="mr-1 h-3 w-3" aria-hidden="true" />
              {t('planned_badge')}
            </Badge>
          </div>
          {plan.outfit.items.length === 0 && (
            <p className="text-sm text-destructive">{t('emptyLook')}</p>
          )}
          <PlanActions plan={plan} isPast={isPast} />
        </div>
      ) : isPast ? (
        emptyHint ? <p className="text-sm text-muted-foreground">{t('nothingThatDay')}</p> : null
      ) : (
        <div className="space-y-2">
          <p className="flex items-center gap-1.5 text-sm text-muted-foreground">
            <Shirt className="h-4 w-4" aria-hidden="true" />
            {t('nothingPlanned')}
          </p>
          <div className="flex flex-wrap gap-2">
            {suggestHref(day) && (
              <Button size="sm" asChild>
                <Link href={suggestHref(day) ?? '#'}>
                  <Sparkles className="mr-1.5 h-4 w-4" aria-hidden="true" />
                  {t('actions.suggest')}
                </Link>
              </Button>
            )}
            <Button size="sm" variant="outline" onClick={() => setPickOpen(true)}>
              {t('actions.fromLookbook')}
            </Button>
          </div>
        </div>
      )}
      {pickOpen && (
        <LookPickerDialog
          open
          onOpenChange={setPickOpen}
          onPick={pick}
          busy={create.isPending}
          suggestHref={suggestHref(day)}
        />
      )}
    </div>
  );
}

/** The plan part of a calendar day: the plan with its actions, or a way to plan a coming day.
 * Renders nothing for a past day without a plan, or a day already worn (its cards show it). */
export function CalendarDayPlan({ day }: { day: string }) {
  const today = useUserToday()();
  const { data } = useDayOutfits(day);
  if (!data) return null;
  const show = !!data.plan || (day >= today && data.worn.length === 0);
  if (!show) return null;
  return (
    <div className="rounded-lg border p-4" data-testid="calendar-day-plan">
      <DayPlanPanel day={day} showWorn={false} emptyHint={false} />
    </div>
  );
}
