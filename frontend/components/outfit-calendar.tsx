'use client';

import { useMemo } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn, formatDate, formatDateKey } from '@/lib/utils';
import { useUserToday } from '@/lib/hooks/use-user';
import {
  startOfMonth,
  endOfMonth,
  startOfWeek,
  endOfWeek,
  eachDayOfInterval,
  isSameMonth,
  isSameDay,
  addMonths,
  subMonths,
} from 'date-fns';
import type { Outfit } from '@/lib/hooks/use-outfits';
import { buildWornDays, dayMark } from '@/lib/outfits/calendar-indicators';
import { useLocale, useTranslations } from 'next-intl';

const WEEKDAY_KEYS = ['sun', 'mon', 'tue', 'wed', 'thu', 'fri', 'sat'] as const;

interface OutfitCalendarProps {
  year: number;
  month: number;
  outfits: Outfit[];
  selectedDate: Date | null;
  onSelectDate: (date: Date) => void;
  onMonthChange: (year: number, month: number) => void;
  /** Days with a plan: a ring instead of the filled worn dot. */
  plannedDays?: Set<string>;
}

export function OutfitCalendar({
  year,
  month,
  outfits,
  selectedDate,
  onSelectDate,
  onMonthChange,
  plannedDays,
}: OutfitCalendarProps) {
  const tp = useTranslations('plans');
  const t = useTranslations('outfits.calendar');
  const locale = useLocale();
  const currentMonth = new Date(year, month - 1, 1);

  const wornDays = useMemo(() => buildWornDays(outfits), [outfits]);
  const todayKey = useUserToday()();

  // Generate calendar days
  const calendarDays = useMemo(() => {
    const monthStart = startOfMonth(currentMonth);
    const monthEnd = endOfMonth(currentMonth);
    const calendarStart = startOfWeek(monthStart, { weekStartsOn: 0 });
    const calendarEnd = endOfWeek(monthEnd, { weekStartsOn: 0 });

    return eachDayOfInterval({ start: calendarStart, end: calendarEnd });
  }, [currentMonth]);

  const handlePrevMonth = () => {
    const prev = subMonths(currentMonth, 1);
    onMonthChange(prev.getFullYear(), prev.getMonth() + 1);
  };

  const handleNextMonth = () => {
    const next = addMonths(currentMonth, 1);
    onMonthChange(next.getFullYear(), next.getMonth() + 1);
  };

  const weekDays = WEEKDAY_KEYS.map((key) => ({ key, label: t(`weekDays.${key}`) }));

  return (
    <div className="w-full">
      {/* Month navigation */}
      <div className="flex items-center justify-between mb-4">
        <Button
          variant="ghost"
          size="icon"
          onClick={handlePrevMonth}
          aria-label={t('previousMonth')}
        >
          <ChevronLeft className="h-4 w-4" />
        </Button>
        <h3 className="font-semibold text-lg">
          {formatDate(currentMonth, locale, { month: 'long', year: 'numeric' })}
        </h3>
        <Button variant="ghost" size="icon" onClick={handleNextMonth} aria-label={t('nextMonth')}>
          <ChevronRight className="h-4 w-4" />
        </Button>
      </div>

      {/* Weekday headers */}
      <div className="grid grid-cols-7 mb-2">
        {weekDays.map((day) => (
          <div
            key={day.key}
            className="text-center text-xs text-muted-foreground font-medium py-1"
          >
            {day.label}
          </div>
        ))}
      </div>

      {/* Calendar grid */}
      <div className="grid grid-cols-7 gap-1">
        {calendarDays.map((day) => {
          const dateKey = formatDateKey(day);
          const mark = dayMark(dateKey, wornDays, plannedDays);
          const isSelected = selectedDate && isSameDay(day, selectedDate);
          const isCurrentMonth = isSameMonth(day, currentMonth);
          const isDayToday = dateKey === todayKey;

          return (
            <button
              key={dateKey}
              type="button"
              onClick={() => onSelectDate(day)}
              aria-current={isDayToday ? 'date' : undefined}
              className={cn(
                'relative h-10 w-full rounded-md text-sm transition-colors',
                'hover:bg-accent hover:text-accent-foreground',
                'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                !isCurrentMonth && 'text-muted-foreground/50',
                isSelected && 'bg-primary text-primary-foreground hover:bg-primary hover:text-primary-foreground',
                isDayToday && !isSelected && 'bg-accent font-semibold'
              )}
            >
              <span>{day.getDate()}</span>
              {/* One dot: worn (filled) or planned (ring) */}
              {mark && (
                <span
                  data-testid={mark === 'worn' ? 'worn-marker' : 'planned-marker'}
                  className={cn(
                    'absolute bottom-1 left-1/2 h-1.5 w-1.5 -translate-x-1/2 rounded-full',
                    mark === 'worn'
                      ? isSelected
                        ? 'bg-primary-foreground'
                        : 'bg-emerald-600'
                      : cn('border', isSelected ? 'border-primary-foreground' : 'border-emerald-600')
                  )}
                />
              )}
            </button>
          );
        })}
      </div>

      {/* Legend */}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 mt-4 text-xs text-muted-foreground">
        <div className="flex items-center gap-1.5">
          <span className="h-2 w-2 rounded-full bg-emerald-600" />
          <span>{t('legendWorn')}</span>
        </div>
        {plannedDays && (
          <div className="flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-full border border-emerald-600" />
            <span>{tp('legendPlanned')}</span>
          </div>
        )}
      </div>
    </div>
  );
}
