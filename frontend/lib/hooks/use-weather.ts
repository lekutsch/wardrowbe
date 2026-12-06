'use client';

import { useQuery } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import type { CurrentWeather } from '@/lib/types';
import { queryKeys } from '@/lib/hooks/query-keys';
import { WEATHER_STALE_TIME } from '@/lib/hooks/query-timing';

export function useWeather() {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.weather,
    queryFn: () => api.get<CurrentWeather>('/weather/current'),
    enabled: status !== 'loading',
    staleTime: WEATHER_STALE_TIME,
    retry: false, // Don't retry if location not set
  });
}

export interface DayWeather {
  date: string;
  temp_min: number;
  temp_max: number;
  precipitation_chance: number;
  condition: string;
  condition_code: number;
  /** "forecast" up to 7 days ahead (rolling), "history" = the usual weather of that date. */
  source: 'forecast' | 'history';
  /** Rain is likely: take an umbrella. */
  umbrella: boolean;
}

/** One day's weather from today on, for plans, the dashboard and suggestions for a day. */
export function useDayWeather(day: string | null) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.weatherDay(day ?? ''),
    queryFn: () => api.get<DayWeather | null>(`/weather/day/${day}`),
    enabled: status !== 'loading' && !!day,
    staleTime: WEATHER_STALE_TIME,
    retry: false,
  });
}
