'use client';

import { type CSSProperties, type ReactNode, useState } from 'react';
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
import { ComplimentButton } from '@/components/plans/compliment-button';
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
import {
  useOccasionLabel,
  useTypeLabel,
  useWeatherConditionLabel,
} from '@/lib/hooks/use-translated-constants';
import { useUserToday } from '@/lib/hooks/use-user';
import type { DayWeather } from '@/lib/hooks/use-weather';
import { displayValue, tempSymbol, type TempUnit } from '@/lib/temperature';
import type { Outfit, OutfitItem } from '@/lib/types';
import { cn, formatDateKey, parseDateString } from '@/lib/utils';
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

/** Columns for the photos: two pieces side by side, four as two by two, otherwise three per row. */
function galleryColumns(count: number) {
  if (count <= 2) return Math.max(count, 1);
  return count === 4 ? 2 : 3;
}

/** Every piece of an outfit as a big square photo, for today's dashboard card. Its columns
 * (--cols) and width come from LargeDay. */
function PieceGallery({ outfit, href }: { outfit: Outfit; href: string }) {
  const typeLabel = useTypeLabel();
  const occasionLabel = useOccasionLabel();
  return (
    <Link
      href={href}
      aria-label={outfit.name || occasionLabel(outfit.occasion)}
      className="grid w-full grid-cols-[repeat(var(--cols),minmax(0,1fr))] gap-2 rounded-lg hover:opacity-90 sm:gap-3"
      data-testid="piece-gallery"
    >
      {outfit.items.map((item) => (
        <div key={item.id} className="aspect-square overflow-hidden rounded-lg border bg-muted">
          {item.thumbnail_url || item.image_url ? (
            // eslint-disable-next-line @next/next/no-img-element -- signed private URL
            <img
              src={item.thumbnail_url || item.image_url || ''}
              alt={item.name || typeLabel(item.type)}
              title={item.name || typeLabel(item.type)}
              className="h-full w-full object-cover"
            />
          ) : (
            <div className="flex h-full w-full items-center justify-center">
              <Shirt className="h-8 w-8 text-muted-foreground" aria-hidden="true" />
            </div>
          )}
        </div>
      ))}
    </Link>
  );
}

/** Name of the day's outfit with its Worn / Planned tag. */
function OutfitTitle({
  outfit,
  href,
  tag,
}: {
  outfit: Outfit;
  href: string;
  tag: 'worn' | 'planned';
}) {
  const occasionLabel = useOccasionLabel();
  return (
    <div className="flex items-start justify-between gap-2">
      <Link
        href={href}
        className="min-w-0 line-clamp-2 break-words text-lg font-semibold hover:opacity-80"
      >
        {outfit.name || occasionLabel(outfit.occasion)}
      </Link>
      <span className="shrink-0">
        <OutfitTagBadge tag={tag} />
      </span>
    </div>
  );
}

/** Today's card: big photos, and from tablet width the name and buttons beside them. The photo
 * block is only as wide as its tiles (which grow with the screen, up to about 60% of the card),
 * so the buttons sit right next to the photos and neither half of the card stays empty. */
function LargeDay({
  outfits,
  tag,
  children,
}: {
  outfits: Outfit[];
  tag: 'worn' | 'planned';
  children: ReactNode;
}) {
  // All galleries share one width, so the photos line up when a day holds two outfits.
  const columns = Math.max(...outfits.map((outfit) => galleryColumns(outfit.items.length)), 1);
  return (
    <div className="flex flex-col gap-4 md:flex-row md:items-start md:gap-6">
      {outfits.length > 0 && (
        <div
          style={{ '--cols': columns } as CSSProperties}
          className="w-[min(100%,calc(var(--cols)*10rem))] space-y-3 sm:w-[min(100%,calc(var(--cols)*11rem))] md:w-[min(58%,calc(var(--cols)*11rem))] md:flex-none lg:w-[min(58%,calc(var(--cols)*12rem))] xl:w-[min(60%,calc(var(--cols)*13rem))]"
        >
          {outfits.map((outfit) => (
            <PieceGallery key={outfit.id} outfit={outfit} href={`/dashboard/outfits/${outfit.id}`} />
          ))}
        </div>
      )}
      <div className="min-w-0 flex-1 space-y-3" data-testid="day-side">
        {outfits.map((outfit) => (
          <OutfitTitle
            key={outfit.id}
            outfit={outfit}
            href={`/dashboard/outfits/${outfit.id}`}
            tag={tag}
          />
        ))}
        {children}
      </div>
    </div>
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

/** Thumbs up for the outfit of a day that has come. A planned or worn outfit already counts
 * as liked; thumbs up makes it stronger. One answer per day: the dashboard and the calendar show
 * the same. On today's dashboard card the compliment button sits next to it. */
function ReactionBar({
  day,
  reaction,
  compliment,
}: {
  day: string;
  reaction?: DayReaction;
  /** Only today's outfit on the dashboard can be complimented. */
  compliment?: { pieces: OutfitItem[]; count: number };
}) {
  const t = useTranslations('plans');
  const describeError = useDescribeError();
  const setReaction = useSetDayReaction();
  const liked = reaction?.liked ?? false;

  return (
    <div className="flex flex-wrap gap-2" data-testid="day-reaction">
      <Button
        size="sm"
        variant={liked ? 'default' : 'outline'}
        aria-pressed={liked}
        onClick={() =>
          setReaction.mutate(
            { day, liked: !liked },
            { onError: (err) => toast.error(describeError(err, t('error'))) }
          )
        }
      >
        <ThumbsUp className="mr-1.5 h-4 w-4" aria-hidden="true" />
        {t('reaction.like')}
      </Button>
      {compliment && compliment.pieces.length > 0 && (
        <ComplimentButton day={day} pieces={compliment.pieces} count={compliment.count} />
      )}
    </div>
  );
}

/** The pieces of a day's outfit, once each. */
function dayPieces(outfits: Outfit[]): OutfitItem[] {
  const seen = new Set<string>();
  return outfits
    .flatMap((outfit) => outfit.items)
    .filter((item) => !seen.has(item.id) && !!seen.add(item.id));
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
  complimentable = false,
  large = false,
}: {
  day: string;
  title?: string;
  forecast?: DayWeather | null;
  emptyHint?: boolean;
  /** The history page lists worn outfits as cards already. */
  showWorn?: boolean;
  /** The page to return to after the AI suggestion or the studio; defaults to this page. */
  back?: string;
  /** Today's card on the dashboard: the only place an outfit can be complimented. */
  complimentable?: boolean;
  /** Today's dashboard card: big photos of every piece instead of the small stack. */
  large?: boolean;
}) {
  const t = useTranslations('plans');
  const { data, isLoading } = useDayOutfits(day);
  const today = useUserToday()();
  const plan = data?.plan ?? null;
  const worn = data?.worn ?? [];
  const fill = useDayFill(day, plan, back);
  const dayOutfits = worn.length > 0 ? worn : plan ? [plan.outfit] : [];
  const compliment =
    complimentable && day === today
      ? { pieces: dayPieces(dayOutfits), count: data?.compliments ?? 0 }
      : undefined;

  return (
    <div className="space-y-3" data-testid={`day-plan-${day}`}>
      {(title || forecast) && (
        <div className="space-y-0.5">
          {title && <p className="font-semibold">{title}</p>}
          <ForecastLine forecast={forecast} />
        </div>
      )}
      {isLoading ? (
        <Skeleton className={cn('w-full', large ? 'h-36' : 'h-12')} />
      ) : large && (worn.length > 0 || plan) ? (
        <LargeDay outfits={showWorn ? dayOutfits : []} tag={worn.length > 0 ? 'worn' : 'planned'}>
          {worn.length === 0 && plan && plan.outfit.items.length === 0 && (
            <p className="text-sm text-destructive">{t('emptyLook')}</p>
          )}
          {day <= today && <ReactionBar day={day} reaction={data?.reaction} compliment={compliment} />}
          {worn.length > 0 ? (
            <WornActions day={day} worn={worn} fill={fill} />
          ) : (
            plan && <PlanActions plan={plan} fill={fill} />
          )}
        </LargeDay>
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
          {day <= today && <ReactionBar day={day} reaction={data?.reaction} compliment={compliment} />}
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
          {day <= today && <ReactionBar day={day} reaction={data?.reaction} compliment={compliment} />}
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
