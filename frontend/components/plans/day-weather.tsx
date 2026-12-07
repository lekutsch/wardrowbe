'use client';

import Link from 'next/link';
import { useTranslations } from 'next-intl';

import { ForecastLine } from '@/components/plans/day-plan-panel';
import { useDayWeather } from '@/lib/hooks/use-weather';

/** The day's weather: from today on, live forecast or the usual weather of that date. */
export function DayWeather({ day, today }: { day: string; today: string }) {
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
