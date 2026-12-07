'use client';

import { useSession } from 'next-auth/react';
import { useTranslations } from 'next-intl';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import {
  Shirt,
  TrendingUp,
  Calendar,
  Lightbulb,
  ChevronRight,
  MessageCircle,
} from 'lucide-react';
import Link from 'next/link';
import { useAnalytics } from '@/lib/hooks/use-analytics';
import { useAnalyticsInsightLines } from '@/lib/hooks/use-insight-text';
import { useDayWeather } from '@/lib/hooks/use-weather';
import { DayPlanPanel, ForecastLine } from '@/components/plans/day-plan-panel';
import { addDays } from 'date-fns';
import { formatDateKey, parseDateString } from '@/lib/utils';
import { useUserToday } from '@/lib/hooks/use-user';
import { useDashboardDayShift } from '@/lib/hooks/use-dashboard-days';
import { useAiUiEnabled } from '@/lib/hooks/use-features';
import { ASK_EXAMPLES } from '@/lib/hooks/use-assistant';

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

function WeeklySummaryCard() {
  const { data: analytics, isLoading } = useAnalytics();
  const t = useTranslations('dashboard');

  if (isLoading) {
    return (
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-sm font-medium flex items-center gap-2">
            <TrendingUp className="h-4 w-4" />
            {t('weeklySummary.title')}
          </CardTitle>
        </CardHeader>
        <CardContent>
          <Skeleton className="h-8 w-16 mb-1" />
          <Skeleton className="h-4 w-32" />
        </CardContent>
      </Card>
    );
  }

  if (!analytics) {
    return null;
  }

  const { wardrobe } = analytics;

  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-sm font-medium flex items-center gap-2">
          <TrendingUp className="h-4 w-4" />
          {t('weeklySummary.title')}
        </CardTitle>
      </CardHeader>
      <CardContent>
        <div className="grid grid-cols-2 gap-4">
          <div>
            <p className="text-2xl font-bold">{wardrobe.outfits_this_week}</p>
            <p className="text-xs text-muted-foreground">{t('weeklySummary.outfits')}</p>
          </div>
          <div>
            <p className="text-2xl font-bold">
              {wardrobe.acceptance_rate != null ? `${wardrobe.acceptance_rate}%` : '-'}
            </p>
            <p className="text-xs text-muted-foreground">{t('weeklySummary.accepted')}</p>
          </div>
        </div>
        {wardrobe.average_rating != null && (
          <p className="text-xs text-muted-foreground mt-2">
            {t('weeklySummary.avgRatingValue', { rating: wardrobe.average_rating })}
          </p>
        )}
      </CardContent>
    </Card>
  );
}

function InsightsCard() {
  const { data: analytics, isLoading } = useAnalytics();
  const t = useTranslations('dashboard');
  const tc = useTranslations('common');
  const insights = useAnalyticsInsightLines(analytics);

  if (isLoading) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Lightbulb className="h-5 w-5" />
            {t('insights.title')}
          </CardTitle>
        </CardHeader>
        <CardContent>
          <div className="space-y-2">
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-3/4" />
          </div>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center justify-between">
          <CardTitle className="flex items-center gap-2">
            <Lightbulb className="h-5 w-5" />
            {t('insights.title')}
          </CardTitle>
          {insights.length > 3 && (
            <Link href="/dashboard/analytics" className="text-sm text-muted-foreground hover:text-foreground flex items-center">
              {tc('viewAll')} <ChevronRight className="h-4 w-4" />
            </Link>
          )}
        </div>
      </CardHeader>
      <CardContent>
        {insights.length > 0 ? (
          <ul className="space-y-2 text-sm">
            {insights.slice(0, 3).map((insight, i) => (
              <li key={i} className="flex items-start gap-2">
                <div className="h-1.5 w-1.5 rounded-full bg-primary mt-2 flex-shrink-0" />
                <span className="text-muted-foreground">{insight}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-muted-foreground text-sm">
            {t('insights.empty')}
          </p>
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
