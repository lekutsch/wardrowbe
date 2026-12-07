import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { queryKeys } from '@/lib/hooks/query-keys';

// The dashboard's "This week" card (backend app/services/week_insights.py).
export interface WeekStats {
  week_start: string;
  week_end: string;
  workdays_planned: number;
  workdays_total: number;
  suggestions: number;
  liked_percent: number | null;
  compliments: number;
  favorites: number;
  new_outfits: number;
  lookbook_added: number;
}

export interface Share {
  key: string;
  count: number;
  percent: number;
}

export interface WeekCharts {
  days: number;
  worn_days: number;
  pieces: number;
  types: Share[];
  colors: Share[];
}

export interface InsightPiece {
  id: string;
  name: string | null;
  type: string;
  primary_color: string | null;
  thumbnail_url: string | null;
}

export interface DailyInsightItem {
  icon: string;
  title: string;
  text: string;
  pieces: InsightPiece[];
}

export interface DailyInsights {
  status: 'ready' | 'generating' | 'failed' | 'disabled';
  day: string | null;
  stale: boolean;
  style_summary: string | null;
  consider: string | null;
  insights: DailyInsightItem[];
  error_code: string | null;
  charts: WeekCharts;
}

// Writing today's insights takes about a minute; the card asks again until they are there.
export const INSIGHTS_POLL_MS = 5000;

export function useWeekStats() {
  const { status } = useSession();
  useSetTokenIfAvailable();
  return useQuery({
    queryKey: queryKeys.analytics.weekStats,
    queryFn: () => api.get<WeekStats>('/analytics/week'),
    enabled: status !== 'loading',
    // Always fresh: the numbers follow every action (see lib/query-client.ts).
    staleTime: 0,
  });
}

export function useDailyInsights() {
  const { status } = useSession();
  useSetTokenIfAvailable();
  return useQuery({
    queryKey: queryKeys.analytics.dailyInsights,
    queryFn: () => api.get<DailyInsights>('/analytics/insights/daily'),
    enabled: status !== 'loading',
    staleTime: 0,
    refetchInterval: (query) =>
      query.state.data?.status === 'generating' ? INSIGHTS_POLL_MS : false,
  });
}

export function useRetryDailyInsights() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => api.post<DailyInsights>('/analytics/insights/daily/retry'),
    onSuccess: (data) => queryClient.setQueryData(queryKeys.analytics.dailyInsights, data),
  });
}
