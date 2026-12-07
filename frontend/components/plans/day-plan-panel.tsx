'use client';

import { useState } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { addDays } from 'date-fns';
import {
  BookHeart,
  CalendarDays,
  Droplets,
  History,
  Loader2,
  Repeat,
  Shirt,
  Shapes,
  Sparkles,
  ThumbsUp,
  Trash2,
  Umbrella,
} from 'lucide-react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';

import { OutfitTagBadge } from '@/components/outfits/outfit-tag-badge';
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
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Skeleton } from '@/components/ui/skeleton';
import { LookPickerDialog } from '@/components/plans/look-picker-dialog';
import { PiecesDialog } from '@/components/plans/pieces-dialog';
import { PlanDaySheet } from '@/components/plans/plan-day-sheet';
import { DayTakenView, useDayConflict, usePlanDayLabel } from '@/components/plans/day-taken';
import { OutfitThumbs } from '@/components/outfit-thumbs';
import { useDescribeError } from '@/lib/errors';
import { useAiUiEnabled } from '@/lib/hooks/use-features';
import {
  type DayReaction,
  type Plan,
  SUGGEST_DAYS_AHEAD,
  WEAR_DAYS_BACK,
  useCreatePlan,
  useDayOutfits,
  useDeletePlan,
  useUnwearDay,
  useSetDayReaction,
  useUpdatePlan,
  useWearLookOnDay,
  useWearPiecesOnDay,
} from '@/lib/hooks/use-plans';
import { usePreferences } from '@/lib/hooks/use-preferences';
import { useOccasionLabel, useWeatherConditionLabel } from '@/lib/hooks/use-translated-constants';
import { useUserToday } from '@/lib/hooks/use-user';
import type { DayWeather } from '@/lib/hooks/use-weather';
import { displayValue, tempSymbol, type TempUnit } from '@/lib/temperature';
import type { Outfit } from '@/lib/types';
import { formatDateKey, parseDateString } from '@/lib/utils';
import { type DayLinkOptions, studioHrefForDay, suggestHrefForDay } from '@/lib/day-links';

/** Link to a suggestion for a day that can still be planned (null when there is none). */
export function useSuggestHref() {
  const aiUiEnabled = useAiUiEnabled();
  const today = useUserToday()();
  const last = formatDateKey(addDays(parseDateString(today), SUGGEST_DAYS_AHEAD));
  return (day: string, options?: DayLinkOptions) =>
    aiUiEnabled && day >= today && day <= last ? suggestHrefForDay(day, options) : null;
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

type Way = 'lookbook' | 'pieces';

/**
 * Every way to put an outfit on a day, in one place, so the calendar, the dashboard and the
 * history page all offer the same and follow the same rules:
 *
 * - A day from today on is planned: a Lookbook look, a new look made in the studio
 *   ("own selection", saved to the Lookbook and planned), or an AI suggestion for that day.
 * - A day that is over is filled in as worn: a Lookbook look, or the pieces picked by hand.
 * - A day holds one outfit: a taken day asks Cancel / Replace (PLAN_DAY_TAKEN), whichever way.
 *   "Swap" is that answer given up front: every way then replaces the day's outfit at once.
 * - The AI suggestion and the studio return to the page the person started from.
 */
function useDayFill(day: string, plan: Plan | null, backTo?: string) {
  const t = useTranslations('plans');
  const describeError = useDescribeError();
  const today = useUserToday()();
  const suggestHref = useSuggestHref();
  const pathname = usePathname();
  const back = backTo ?? pathname;
  const dayLabel = usePlanDayLabel();
  const create = useCreatePlan();
  const update = useUpdatePlan();
  const wearLook = useWearLookOnDay();
  const wearPieces = useWearPiecesOnDay();
  const { conflict, catchTaken, clear } = useDayConflict();
  const [way, setWay] = useState<Way | null>(null);
  const [swapping, setSwapping] = useState(false);
  const [retry, setRetry] = useState<(() => Promise<void>) | null>(null);

  const plannable = day >= today;
  const oldest = formatDateKey(addDays(parseDateString(today), -WEAR_DAYS_BACK));
  const fillable = plannable || day >= oldest;
  const busy = create.isPending || update.isPending || wearLook.isPending || wearPieces.isPending;

  const run = async (action: (replace: boolean) => Promise<unknown>, done: string) => {
    try {
      await action(swapping);
      toast.success(done);
      setWay(null);
    } catch (err) {
      if (await catchTaken(err, day)) {
        setRetry(() => async () => {
          try {
            await action(true);
            toast.success(done);
            clear();
            setWay(null);
          } catch (again) {
            toast.error(describeError(again, t('error')));
          }
        });
        return;
      }
      toast.error(describeError(err, t('error')));
    }
  };

  const pickLook = (outfit: Outfit) =>
    run(
      (replace) =>
        plannable
          ? plan
            ? update.mutateAsync({ planId: plan.id, outfit_id: outfit.id })
            : create.mutateAsync({ outfit_id: outfit.id, day, replace })
          : wearLook.mutateAsync({ outfit_id: outfit.id, day, replace }),
      plannable ? (plan ? t('swapped') : t('planned', { day: dayLabel(day) })) : t('filledIn')
    );

  const pickPieces = (items: string[]) =>
    run(
      (replace) => wearPieces.mutateAsync({ day, items, replace }),
      t('filledIn')
    );

  const dialogs = (
    <>
      {way === 'lookbook' && !conflict && (
        <LookPickerDialog
          open
          onOpenChange={(o) => !o && setWay(null)}
          onPick={pickLook}
          busy={busy}
          body={plannable ? undefined : t('picker.bodyWorn')}
        />
      )}
      {way === 'pieces' && !conflict && (
        <PiecesDialog
          open
          onOpenChange={(o) => !o && setWay(null)}
          title={t('pieces.title')}
          description={t('pieces.body', { day: dayLabel(day) })}
          confirmLabel={t('pieces.save')}
          busy={busy}
          onConfirm={pickPieces}
        />
      )}
      <Dialog open={!!conflict} onOpenChange={(o) => !o && !busy && clear()}>
        <DialogContent className="max-h-dialog grid-cols-1 overflow-y-auto sm:max-w-md">
          {conflict && (
            <DayTakenView
              conflict={conflict}
              busy={busy}
              onCancel={() => {
                clear();
                setWay(null);
              }}
              onReplace={() => retry?.()}
            />
          )}
        </DialogContent>
      </Dialog>
    </>
  );

  return {
    plannable,
    fillable,
    suggest: (swap: boolean) => (plannable ? suggestHref(day, { back, swap }) : null),
    studio: (swap: boolean) => (plannable ? studioHrefForDay(day, { back, swap }) : null),
    openLookbook: (swap: boolean) => {
      setSwapping(swap);
      setWay('lookbook');
    },
    openPieces: (swap: boolean) => {
      setSwapping(swap);
      setWay('pieces');
    },
    dialogs,
  };
}

/** The ways onto a day as buttons: AI suggestion, Lookbook, own selection. */
function FillButtons({
  fill,
  onChoose,
  swap = false,
}: {
  fill: ReturnType<typeof useDayFill>;
  onChoose?: () => void;
  /** Replacing the day's outfit: no second Cancel / Replace question. */
  swap?: boolean;
}) {
  const t = useTranslations('plans');
  const suggest = fill.suggest(swap);
  const studio = fill.studio(swap);
  return (
    <div className="flex flex-wrap gap-2" data-testid="day-fill-ways">
      {suggest && (
        <Button size="sm" asChild>
          <Link href={suggest} onClick={onChoose}>
            <Sparkles className="mr-1.5 h-4 w-4" aria-hidden="true" />
            {t('actions.suggest')}
          </Link>
        </Button>
      )}
      <Button
        size="sm"
        variant="outline"
        onClick={() => {
          onChoose?.();
          fill.openLookbook(swap);
        }}
      >
        <BookHeart className="mr-1.5 h-4 w-4" aria-hidden="true" />
        {t('actions.fromLookbook')}
      </Button>
      {studio ? (
        <Button size="sm" variant="outline" asChild>
          <Link href={studio} onClick={onChoose}>
            <Shapes className="mr-1.5 h-4 w-4" aria-hidden="true" />
            {t('actions.ownSelection')}
          </Link>
        </Button>
      ) : (
        <Button
          size="sm"
          variant="outline"
          onClick={() => {
            onChoose?.();
            fill.openPieces(swap);
          }}
        >
          <Shapes className="mr-1.5 h-4 w-4" aria-hidden="true" />
          {t('actions.ownSelection')}
        </Button>
      )}
    </div>
  );
}

/** "Swap": the same ways as for an empty day, in a small dialog. */
function SwapButton({ fill }: { fill: ReturnType<typeof useDayFill> }) {
  const t = useTranslations('plans');
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button size="sm" variant="outline" onClick={() => setOpen(true)}>
        <Repeat className="mr-1.5 h-4 w-4" aria-hidden="true" />
        {t('actions.swap')}
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-h-dialog grid-cols-1 overflow-y-auto sm:max-w-md">
          <DialogHeader>
            <DialogTitle>{t('swap.title')}</DialogTitle>
            <DialogDescription>{t('swap.body')}</DialogDescription>
          </DialogHeader>
          <FillButtons fill={fill} swap onChoose={() => setOpen(false)} />
        </DialogContent>
      </Dialog>
    </>
  );
}

function PlanActions({ plan, fill }: { plan: Plan; fill: ReturnType<typeof useDayFill> }) {
  const t = useTranslations('plans');
  const describeError = useDescribeError();
  const remove = useDeletePlan();
  const [moveOpen, setMoveOpen] = useState(false);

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
      <Button size="sm" variant="outline" onClick={() => setMoveOpen(true)}>
        <CalendarDays className="mr-1.5 h-4 w-4" aria-hidden="true" />
        {t('actions.move')}
      </Button>
      <SwapButton fill={fill} />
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
    </div>
  );
}

/** Thumbs up and "Complimented" (the burning heart) for the outfit of a day that has come.
 * A planned or worn outfit already counts as liked; thumbs up makes it stronger, and
 * "Complimented" counts twice as much. One answer per day: the dashboard and the calendar show
 * the same. */
function ReactionBar({ day, reaction }: { day: string; reaction?: DayReaction }) {
  const t = useTranslations('plans');
  const describeError = useDescribeError();
  const setReaction = useSetDayReaction();
  const liked = reaction?.liked ?? false;
  const complimented = reaction?.complimented ?? false;

  const save = (next: DayReaction) =>
    setReaction.mutate(
      { day, ...next },
      { onError: (err) => toast.error(describeError(err, t('error'))) }
    );

  return (
    <div className="flex flex-wrap gap-2" data-testid="day-reaction">
      <Button
        size="sm"
        variant={liked ? 'default' : 'outline'}
        aria-pressed={liked}
        onClick={() => save({ liked: !liked, complimented })}
      >
        <ThumbsUp className="mr-1.5 h-4 w-4" aria-hidden="true" />
        {t('reaction.like')}
      </Button>
      <Button
        size="sm"
        variant={complimented ? 'default' : 'outline'}
        aria-pressed={complimented}
        onClick={() => save({ liked, complimented: !complimented })}
      >
        <span className="mr-1.5" aria-hidden="true">
          ❤️‍🔥
        </span>
        {t('reaction.complimented')}
      </Button>
    </div>
  );
}

function WornActions({
  day,
  worn,
  fill,
}: {
  day: string;
  worn: Outfit[];
  fill: ReturnType<typeof useDayFill>;
}) {
  const t = useTranslations('plans');
  const describeError = useDescribeError();
  const dayLabel = usePlanDayLabel();
  const unwear = useUnwearDay();
  const wearPieces = useWearPiecesOnDay();
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [editOpen, setEditOpen] = useState(false);
  // What the day holds, piece by piece. Changing it replaces the day's outfit with the new
  // pieces: a removed piece loses this wear, an added one gains it (counted once the day is over).
  const pieces = Array.from(new Set(worn.flatMap((o) => o.items.map((i) => i.id))));

  const savePieces = async (items: string[]) => {
    try {
      await wearPieces.mutateAsync({
        day,
        items,
        replace: true,
        occasion: worn[0]?.occasion,
        keepReaction: true,
      });
      toast.success(t('piecesChanged'));
      setEditOpen(false);
    } catch (err) {
      toast.error(describeError(err, t('error')));
    }
  };

  const empty = async () => {
    try {
      await unwear.mutateAsync(day);
      toast.success(t('emptied'));
      setConfirmOpen(false);
    } catch (err) {
      toast.error(describeError(err, t('error')));
    }
  };

  return (
    <div className="flex flex-wrap gap-2">
      {fill.fillable && (
        <Button size="sm" variant="outline" onClick={() => setEditOpen(true)}>
          <Shapes className="mr-1.5 h-4 w-4" aria-hidden="true" />
          {t('actions.editPieces')}
        </Button>
      )}
      {fill.fillable && <SwapButton fill={fill} />}
      {editOpen && (
        <PiecesDialog
          open
          onOpenChange={setEditOpen}
          title={t('pieces.editTitle')}
          description={t('pieces.editBody', { day: dayLabel(day) })}
          confirmLabel={t('pieces.save')}
          busy={wearPieces.isPending}
          initial={pieces}
          onConfirm={savePieces}
        />
      )}
      <Button
        size="sm"
        variant="ghost"
        className="text-muted-foreground"
        onClick={() => setConfirmOpen(true)}
      >
        <Trash2 className="mr-1.5 h-4 w-4" aria-hidden="true" />
        {t('actions.remove')}
      </Button>
      <AlertDialog open={confirmOpen} onOpenChange={(o) => !unwear.isPending && setConfirmOpen(o)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t('emptyDay.title', { day: dayLabel(day) })}</AlertDialogTitle>
            <AlertDialogDescription>{t('emptyDay.body')}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={unwear.isPending}>{t('taken.cancel')}</AlertDialogCancel>
            <AlertDialogAction
              disabled={unwear.isPending}
              onClick={(e) => {
                e.preventDefault();
                empty();
              }}
            >
              {unwear.isPending && <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />}
              {t('emptyDay.confirm')}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

/**
 * One day's outfit: what was worn, or the plan, or the ways to put an outfit on the day.
 * Used for "Outfit of the day" and "for tomorrow" on the dashboard, the calendar tab and the
 * history page, so a day reads and works the same everywhere.
 */
export function DayPlanPanel({
  day,
  title,
  forecast,
  emptyHint = true,
  showWorn = true,
  back,
}: {
  day: string;
  title?: string;
  forecast?: DayWeather | null;
  emptyHint?: boolean;
  /** The history page lists worn outfits as cards already. */
  showWorn?: boolean;
  /** The page to return to after the AI suggestion or the studio; defaults to this page. */
  back?: string;
}) {
  const t = useTranslations('plans');
  const { data, isLoading } = useDayOutfits(day);
  const today = useUserToday()();
  const plan = data?.plan ?? null;
  const worn = data?.worn ?? [];
  const fill = useDayFill(day, plan, back);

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
        <div className="space-y-3">
          {showWorn &&
            worn.map((outfit) => (
              <div key={outfit.id} className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <OutfitLine outfit={outfit} href={`/dashboard/outfits/${outfit.id}`} />
                  <span className="shrink-0">
                    <OutfitTagBadge tag="worn" />
                  </span>
                </div>
              </div>
            ))}
          {day <= today && <ReactionBar day={day} reaction={data?.reaction} />}
          <WornActions day={day} worn={worn} fill={fill} />
        </div>
      ) : plan ? (
        <div className="space-y-3">
          <div className="flex items-center justify-between gap-2">
            <OutfitLine outfit={plan.outfit} href={`/dashboard/outfits/${plan.outfit.id}`} />
            <span className="shrink-0">
              <OutfitTagBadge tag="planned" />
            </span>
          </div>
          {plan.outfit.items.length === 0 && (
            <p className="text-sm text-destructive">{t('emptyLook')}</p>
          )}
          {day <= today && <ReactionBar day={day} reaction={data?.reaction} />}
          <PlanActions plan={plan} fill={fill} />
        </div>
      ) : (
        <div className="space-y-2">
          {(emptyHint || fill.plannable) && (
            <p className="flex items-center gap-1.5 text-sm text-muted-foreground">
              <Shirt className="h-4 w-4" aria-hidden="true" />
              {fill.plannable ? t('nothingPlanned') : t('nothingThatDay')}
            </p>
          )}
          {fill.fillable && <FillButtons fill={fill} />}
        </div>
      )}
      {fill.dialogs}
    </div>
  );
}

/** The plan part of a history day: the day panel, without repeating the worn cards. */
export function CalendarDayPlan({ day, back }: { day: string; back?: string }) {
  const { data } = useDayOutfits(day);
  if (!data) return null;
  return (
    <div className="rounded-lg border p-4" data-testid="calendar-day-plan">
      <DayPlanPanel day={day} showWorn={false} emptyHint={false} back={back} />
    </div>
  );
}

/** After 11:00 the dashboard shows tomorrow and the day after; this slim row keeps today's
 * outfit there with thumbs up and "Complimented", since compliments come during the day. Shows
 * nothing when today holds no outfit. */
export function TodayReactionRow() {
  const t = useTranslations('plans');
  const today = useUserToday()();
  const { data } = useDayOutfits(today);
  const outfit = data?.worn[0] ?? data?.plan?.outfit ?? null;
  if (!outfit) return null;
  return (
    <div
      className="flex flex-wrap items-center justify-between gap-3 rounded-lg border px-4 py-3"
      data-testid="today-reaction-row"
    >
      <div className="flex min-w-0 items-center gap-2">
        <span className="shrink-0 text-sm font-medium text-muted-foreground">
          {t('dashboard.todayShort')}
        </span>
        <OutfitLine outfit={outfit} href={`/dashboard/outfits/${outfit.id}`} />
      </div>
      <ReactionBar day={today} reaction={data?.reaction} />
    </div>
  );
}
