'use client';

import { Suspense, useMemo } from 'react';
import Link from 'next/link';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { useLocale, useTranslations } from 'next-intl';

import { Card, CardContent } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { OutfitCalendar } from '@/components/outfit-calendar';
import { DayPlanPanel, ForecastLine } from '@/components/plans/day-plan-panel';
import { useCalendarOutfits } from '@/lib/hooks/use-outfits';
import { usePlans } from '@/lib/hooks/use-plans';
import { useUserToday } from '@/lib/hooks/use-user';
import { useDayWeather } from '@/lib/hooks/use-weather';
import { formatDate, formatDateKey, parseDateString } from '@/lib/utils';

const DAY_PATTERN = /^\d{4}-\d{2}-\d{2}$/;

/** The day's weather: from today on, live forecast or the usual weather of that date. */
function DayWeather({ day, today }: { day: string; today: string }) {
  const t = useTranslations('plans');
  const { data, isError } = useDayWeather(day >= today ? day : null);
  if (day < today) return null;
  if (data) return <ForecastLine forecast={data} />;
  if (isError) {
    return (
      <Link href="/dashboard/settings" className="text-xs text-muted-foreground underline">
        {t('dashboard.setLocation')}
      </Link>
    );
  }
  return null;
}

/**
 * Calendar: pick a day first, then put an outfit on it in any of the usual ways (Lookbook,
 * own selection, AI suggestion), or change what is there. Another way to plan, equal to the
 * buttons elsewhere in the app, with the same rules (components/plans/day-plan-panel.tsx).
 */
function CalendarContent() {
  const t = useTranslations('calendar');
  const locale = useLocale();
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const today = useUserToday()();

  const asked = searchParams.get('day');
  const day = asked && DAY_PATTERN.test(asked) ? asked : today;
  const date = parseDateString(day);
  const monthParam = searchParams.get('month');
  const shown = monthParam && /^\d{4}-\d{2}$/.test(monthParam)
    ? { year: Number(monthParam.slice(0, 4)), month: Number(monthParam.slice(5, 7)) }
    : { year: date.getFullYear(), month: date.getMonth() + 1 };

  const { data, isLoading } = useCalendarOutfits(shown.year, shown.month);
  const monthFrom = formatDateKey(new Date(shown.year, shown.month - 1, 1));
  const monthTo = formatDateKey(new Date(shown.year, shown.month, 0));
  const { data: plans } = usePlans(monthFrom, monthTo);
  const plannedDays = useMemo(() => new Set((plans ?? []).map((p) => p.day)), [plans]);

  const go = (params: Record<string, string>) => {
    const next = new URLSearchParams(searchParams.toString());
    for (const [k, v] of Object.entries(params)) next.set(k, v);
    router.replace(`${pathname}?${next.toString()}`, { scroll: false });
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">{t('title')}</h1>
        <p className="text-muted-foreground">{t('subtitle')}</p>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[350px_1fr]">
        <Card className="h-fit">
          <CardContent className="p-4">
            {isLoading ? (
              <Skeleton className="h-72 w-full" />
            ) : (
              <OutfitCalendar
                year={shown.year}
                month={shown.month}
                outfits={data?.outfits ?? []}
                selectedDate={date}
                onSelectDate={(d) => {
                  const key = formatDateKey(d);
                  go({ day: key, month: key.slice(0, 7) });
                }}
                onMonthChange={(y, m) => go({ month: `${y}-${String(m).padStart(2, '0')}` })}
                plannedDays={plannedDays}
              />
            )}
          </CardContent>
        </Card>

        <Card className="h-fit" data-testid="calendar-day">
          <CardContent className="space-y-4 p-4">
            <div className="space-y-1 border-b pb-3">
              <h2 className="text-lg font-semibold">
                {formatDate(date, locale, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })}
              </h2>
              <DayWeather day={day} today={today} />
            </div>
            <DayPlanPanel key={day} day={day} />
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

export default function CalendarPage() {
  return (
    <Suspense fallback={null}>
      <CalendarContent />
    </Suspense>
  );
}
