'use client';

import { useSession } from 'next-auth/react';
import { useFormatter, useLocale, useTranslations } from 'next-intl';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import {
  BookHeart,
  Calendar,
  CalendarCheck,
  ChevronRight,
  Heart,
  Lightbulb,
  Loader2,
  MessageCircle,
  MessageCircleHeart,
  Palette,
  RefreshCw,
  Repeat,
  Shirt,
  Sparkles,
  Star,
  Sun,
  ThumbsUp,
  TrendingUp,
  type LucideIcon,
} from 'lucide-react';
import Link from 'next/link';
import {
  useDailyInsights,
  useRetryDailyInsights,
  useWeekStats,
  type InsightPiece,
} from '@/lib/hooks/use-week-insights';
import { ColorTreemap, TypeDonut } from '@/components/insights/week-charts';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { useDescribeError } from '@/lib/errors';
import { ApiError } from '@/lib/api';
import { useDayWeather } from '@/lib/hooks/use-weather';
import { DayPlanPanel, ForecastLine } from '@/components/plans/day-plan-panel';
import { addDays } from 'date-fns';
import { cn, formatDate, formatDateKey, parseDateString } from '@/lib/utils';
import { useUserToday } from '@/lib/hooks/use-user';
import { useDashboardDayShift } from '@/lib/hooks/use-dashboard-days';
import { useAiUiEnabled } from '@/lib/hooks/use-features';
import { ASK_EXAMPLES } from '@/lib/hooks/use-assistant';

// The insights failure arrives as a code in the payload; this makes it describable like any
// API error.
function errorFromCode(code: string | null) {
  return new ApiError('Insights failed', 500, { error_code: code ?? 'INSIGHTS_FAILED' });
}

const DAY_TITLES = ['dashboard.today', 'dashboard.tomorrow', 'dashboard.dayAfter'] as const;

/** One dashboard day: what is planned or worn, with that day's forecast and an umbrella hint
 * when rain is likely. offset: 0 today, 1 tomorrow, 2 the day after. Today's card is the only
 * place where an outfit can be complimented. */
function DayCard({ offset }: { offset: 0 | 1 | 2 }) {
  const t = useTranslations('plans');
  const today = useUserToday()();
  const day = offset === 0 ? today : formatDateKey(addDays(parseDateString(today), offset));
  const { data: forecastDay, isError } = useDayWeather(day);

  return (
    <Card data-testid={`day-card-${offset}`}>
      <CardHeader className="pb-2">
        <CardTitle className="text-sm font-medium flex items-center gap-2">
          {offset === 0 ? <Shirt className="h-4 w-4" /> : <Calendar className="h-4 w-4" />}
          {t(DAY_TITLES[offset])}
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-2">
        {forecastDay ? (
          <ForecastLine forecast={forecastDay} />
        ) : (
          isError && (
            <Link href="/dashboard/settings" className="text-xs text-muted-foreground underline">
              {t('dashboard.setLocation')}
            </Link>
          )
        )}
        <DayPlanPanel day={day} complimentable={offset === 0} large={offset === 0} />
      </CardContent>
    </Card>
  );
}

/** One number of the week: icon, value and what it counts. */
function WeekStat({
  icon: Icon,
  value,
  label,
  testId,
}: {
  icon: LucideIcon;
  value: string;
  label: string;
  testId: string;
}) {
  return (
    <div className="flex min-w-0 items-start gap-3 rounded-lg bg-muted/50 p-3" data-testid={testId}>
      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-background text-muted-foreground">
        <Icon className="h-4 w-4" aria-hidden="true" />
      </span>
      <div className="min-w-0">
        <p className="text-xl font-semibold leading-tight tabular-nums">{value}</p>
        <p className="text-xs leading-snug text-muted-foreground">{label}</p>
      </div>
    </div>
  );
}

/** "This week" (Michael, 2026-12-07): six numbers that follow every action in the app. */
function WeeklySummaryCard() {
  const { data: week, isLoading } = useWeekStats();
  const t = useTranslations('dashboard.weeklySummary');
  const format = useFormatter();

  return (
    <Card className="flex h-full flex-col" data-testid="week-card">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <TrendingUp className="h-5 w-5" />
          {t('title')}
        </CardTitle>
        <CardDescription>{t('description')}</CardDescription>
      </CardHeader>
      <CardContent className="flex-1">
        {isLoading || !week ? (
          <div className="grid grid-cols-1 gap-3 min-[360px]:grid-cols-2">
            {Array.from({ length: 6 }, (_, i) => (
              <Skeleton key={i} className="h-16 w-full rounded-lg" />
            ))}
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3 min-[360px]:grid-cols-2">
            <WeekStat
              icon={CalendarCheck}
              value={`${week.workdays_planned}/${week.workdays_total}`}
              label={t('workdaysPlanned')}
              testId="week-workdays"
            />
            <WeekStat
              icon={ThumbsUp}
              value={
                week.liked_percent == null
                  ? '–'
                  : format.number(week.liked_percent / 100, { style: 'percent' })
              }
              label={t('likedSuggestions')}
              testId="week-liked"
            />
            <WeekStat
              icon={MessageCircleHeart}
              value={String(week.compliments)}
              label={t('compliments', { count: week.compliments })}
              testId="week-compliments"
            />
            <WeekStat
              icon={Heart}
              value={String(week.favorites)}
              label={t('favorites', { count: week.favorites })}
              testId="week-favorites"
            />
            <WeekStat
              icon={Sparkles}
              value={String(week.new_outfits)}
              label={t('newOutfits', { count: week.new_outfits })}
              testId="week-new-outfits"
            />
            <WeekStat
              icon={BookHeart}
              value={String(week.lookbook_added)}
              label={t('lookbookAdded', { count: week.lookbook_added })}
              testId="week-lookbook"
            />
          </div>
        )}
      </CardContent>
    </Card>
  );
}

const INSIGHT_ICONS: Record<string, LucideIcon> = {
  sparkles: Sparkles,
  palette: Palette,
  shirt: Shirt,
  heart: Heart,
  repeat: Repeat,
  sun: Sun,
  calendar: Calendar,
  star: Star,
};

function InsightPieces({ pieces }: { pieces: InsightPiece[] }) {
  const typeLabel = useTypeLabel();
  if (pieces.length === 0) return null;
  return (
    <div className="mt-2 flex gap-2">
      {pieces.map((p) => (
        <Link
          key={p.id}
          href={`/dashboard/wardrobe?item=${p.id}`}
          className="h-12 w-12 shrink-0 overflow-hidden rounded-md border bg-muted"
          title={p.name || typeLabel(p.type)}
        >
          {p.thumbnail_url && (
            // eslint-disable-next-line @next/next/no-img-element -- signed private URL
            <img src={p.thumbnail_url} alt={p.name || typeLabel(p.type)} className="h-full w-full object-cover" />
          )}
        </Link>
      ))}
    </div>
  );
}

/** Insights (Michael, 2026-12-07): written by the AI once a day for this person, beside two
 * charts of the week that are counted live. */
function InsightsCard() {
  const aiUiEnabled = useAiUiEnabled();
  const { data, isLoading } = useDailyInsights();
  const retry = useRetryDailyInsights();
  const t = useTranslations('dashboard.insights');
  const describeError = useDescribeError();
  const format = useFormatter();
  const locale = useLocale();

  const charts = data?.charts;
  const hasText = Boolean(data?.style_summary || data?.consider || data?.insights.length);

  return (
    <Card data-testid="insights-card">
      <CardHeader>
        <div className="flex items-start justify-between gap-2">
          <div className="space-y-1.5">
            <CardTitle className="flex items-center gap-2">
              <Lightbulb className="h-5 w-5" />
              {t('title')}
            </CardTitle>
            <CardDescription>
              {data?.day && !data.stale
                ? t('writtenFor', { day: formatDate(data.day, locale, { weekday: 'long', day: 'numeric', month: 'long' }) })
                : t('description')}
            </CardDescription>
          </div>
          <Link
            href="/dashboard/analytics"
            className="flex shrink-0 items-center text-sm text-muted-foreground hover:text-foreground"
          >
            {t('more')} <ChevronRight className="h-4 w-4" />
          </Link>
        </div>
      </CardHeader>
      <CardContent className="space-y-6">
        {aiUiEnabled && (
          <section className="space-y-4" aria-live="polite">
            {data?.status === 'generating' && (
              <p className="flex items-center gap-2 text-sm text-muted-foreground" data-testid="insights-generating">
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                {hasText ? t('updating') : t('generating')}
              </p>
            )}
            {data?.status === 'failed' && (
              <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground" data-testid="insights-failed">
                <span>{t('failed', { reason: describeError(errorFromCode(data.error_code)) })}</span>
                <Button variant="outline" size="sm" onClick={() => retry.mutate()} disabled={retry.isPending}>
                  <RefreshCw className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
                  {t('retry')}
                </Button>
              </div>
            )}
            {isLoading && (
              <div className="space-y-2">
                <Skeleton className="h-4 w-full" />
                <Skeleton className="h-4 w-3/4" />
              </div>
            )}
            {hasText && (
              <div className={cn('space-y-4', data?.stale && 'opacity-70')}>
                {(data?.style_summary || data?.consider) && (
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                    {data?.style_summary && (
                      <div className="rounded-lg bg-muted/50 p-4" data-testid="insights-style">
                        <p className="mb-1 text-xs font-medium uppercase tracking-wide text-muted-foreground">
                          {t('styleTitle')}
                        </p>
                        <p className="text-sm">{data.style_summary}</p>
                      </div>
                    )}
                    {data?.consider && (
                      <div className="rounded-lg bg-muted/50 p-4" data-testid="insights-consider">
                        <p className="mb-1 text-xs font-medium uppercase tracking-wide text-muted-foreground">
                          {t('considerTitle')}
                        </p>
                        <p className="text-sm">{data.consider}</p>
                      </div>
                    )}
                  </div>
                )}
                {data && data.insights.length > 0 && (
                  <ul className="grid grid-cols-1 gap-3 md:grid-cols-2" data-testid="insights-list">
                    {data.insights.map((insight, i) => {
                      const Icon = INSIGHT_ICONS[insight.icon] ?? Sparkles;
                      return (
                        <li key={i} className="flex gap-3 rounded-lg border p-3">
                          <Icon className="mt-0.5 h-4 w-4 shrink-0 text-primary" aria-hidden="true" />
                          <div className="min-w-0">
                            {insight.title && <p className="text-sm font-medium">{insight.title}</p>}
                            <p className="text-sm text-muted-foreground">{insight.text}</p>
                            <InsightPieces pieces={insight.pieces} />
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            )}
          </section>
        )}

        {charts && (
          <section className="grid grid-cols-1 gap-6 md:grid-cols-2" data-testid="insights-charts">
            <div className="space-y-3">
              <h3 className="text-sm font-medium">{t('typesTitle')}</h3>
              {charts.types.length > 0 ? (
                <TypeDonut shares={charts.types} />
              ) : (
                <p className="text-sm text-muted-foreground">{t('nothingThisWeek')}</p>
              )}
            </div>
            <div className="space-y-3">
              <h3 className="text-sm font-medium">{t('colorsTitle')}</h3>
              {charts.colors.length > 0 ? (
                <ColorTreemap shares={charts.colors} />
              ) : (
                <p className="text-sm text-muted-foreground">{t('nothingThisWeek')}</p>
              )}
            </div>
            {charts.pieces > 0 && (
              <p className="text-xs text-muted-foreground md:col-span-2">
                {t('chartsBasis', {
                  days: charts.days,
                  pieces: format.number(charts.pieces),
                })}
              </p>
            )}
          </section>
        )}
      </CardContent>
    </Card>
  );
}

/** Ask AI (Michael, 2026-12-07): replaces the Quick Actions card. Each question opens the chat
 * and asks it right away; "Own question" opens the empty chat. */
function AskAiCard() {
  const t = useTranslations('assistant');
  const aiUiEnabled = useAiUiEnabled();
  if (!aiUiEnabled) return null;

  return (
    <Card data-testid="ask-ai-card">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <MessageCircle className="h-5 w-5" />
          {t('title')}
        </CardTitle>
        <CardDescription>{t('widget.description')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-2">
        {ASK_EXAMPLES.map((key) => (
          <Link
            key={key}
            href={`/dashboard/ask?ask=${key}`}
            className="block rounded-lg border bg-card px-3 py-2 text-left text-sm hover:bg-accent"
            data-testid={`ask-ai-${key}`}
          >
            {t(`examples.${key}`)}
          </Link>
        ))}
        <Button asChild variant="outline" className="w-full justify-start">
          <Link href="/dashboard/ask">
            <MessageCircle className="mr-2 h-4 w-4" />
            {t('widget.ownQuestion')}
          </Link>
        </Button>
      </CardContent>
    </Card>
  );
}

export default function DashboardPage() {
  const shift = useDashboardDayShift();
  const { data: session } = useSession();
  const t = useTranslations('dashboard');

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">
          {t('welcomeBack', { name: session?.user?.name?.split(' ')[0] || t('userFallback') })}
        </h1>
        <p className="text-muted-foreground">
          {t('subtitle')}
        </p>
      </div>

      {/* Today's outfit stays on top all day, with thumbs up and compliments (Michael,
          2026-12-07). Below it tomorrow; from 11:00 also the day after. */}
      <DayCard offset={0} />
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <DayCard offset={1} />
        {shift === 1 && <DayCard offset={2} />}
      </div>

      {/* No scheduled suggestions (Michael, 2026-12-07): outfits are made on the Suggest page,
          from the Lookbook, in the studio or from a calendar day. */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <WeeklySummaryCard />
        <AskAiCard />
      </div>

      <InsightsCard />
    </div>
  );
}
