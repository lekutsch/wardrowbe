'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';

import { api } from '@/lib/api';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { queryKeys } from '@/lib/hooks/query-keys';
import {
  invalidateEveryItemWearCache,
  invalidateOutfitCaches,
} from '@/lib/hooks/cache-invalidation';
import { gapReportKey } from '@/lib/hooks/use-gap-report';
import type { Outfit } from '@/lib/types';

/** A look the user means to wear on a day. Planned is not worn: see backend plan_service.py. */
export interface Plan {
  id: string;
  day: string;
  outfit: Outfit;
}

/** What a day holds: what was worn, and the plan while it is still open. */
export interface DayOutfits {
  day: string;
  plan: Plan | null;
  worn: Outfit[];
  /** Thumbs up for the day's outfit (backend day_reactions.py). */
  reaction?: DayReaction;
  /** How many compliments the day got (backend compliments.py; only today's can be added). */
  compliments?: number;
}

export interface DayReaction {
  liked: boolean;
}

/** How far ahead a day can be planned. Suggestions reach every plannable day: the live
 * forecast up to 7 days ahead, the usual weather of that date after (backend day_weather.py). */
export const PLAN_DAYS_AHEAD = 365;
export const SUGGEST_DAYS_AHEAD = PLAN_DAYS_AHEAD;
/** How far back a day can still be filled in or corrected as worn (backend WEAR_DAYS_BACK). */
export const WEAR_DAYS_BACK = 365;

export function usePlans(from: string, to: string, enabled = true) {
  const { status } = useSession();
  useSetTokenIfAvailable();
  return useQuery({
    queryKey: queryKeys.plans.range(from, to),
    queryFn: () => api.get<Plan[]>('/plans', { params: { date_from: from, date_to: to } }),
    enabled: enabled && status !== 'loading',
  });
}

export function useDayOutfits(day: string | null) {
  const { status } = useSession();
  useSetTokenIfAvailable();
  return useQuery({
    queryKey: queryKeys.plans.day(day ?? ''),
    queryFn: () => api.get<DayOutfits>(`/plans/day/${day}`),
    enabled: !!day && status !== 'loading',
  });
}

export function fetchDayOutfits(day: string) {
  return api.get<DayOutfits>(`/plans/day/${day}`);
}

function useAfterPlanChange() {
  const queryClient = useQueryClient();
  return () => {
    // Plans show in the calendars, on the dashboard and in the outfit cards' planned days;
    // choosing a suggestion also accepts it, and replacing a worn day takes its wears back.
    invalidateOutfitCaches(queryClient);
    queryClient.invalidateQueries({ queryKey: gapReportKey });
    invalidateEveryItemWearCache(queryClient);
  };
}

export function useCreatePlan() {
  const after = useAfterPlanChange();
  useSetTokenIfAvailable();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: (input: { outfit_id: string; day: string; replace?: boolean }) =>
      api.post<Plan>('/plans', input),
    onSuccess: after,
  });
}

export function useUpdatePlan() {
  const after = useAfterPlanChange();
  useSetTokenIfAvailable();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: ({
      planId,
      ...input
    }: {
      planId: string;
      day?: string;
      outfit_id?: string;
      replace?: boolean;
    }) => api.patch<Plan>(`/plans/${planId}`, input),
    onSuccess: after,
  });
}

export function useDeletePlan() {
  const after = useAfterPlanChange();
  useSetTokenIfAvailable();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: (planId: string) => api.delete(`/plans/${planId}`),
    onSuccess: after,
  });
}

/** A day that has come: this Lookbook look was worn on it (a dated wear record of the look).
 * A taken day answers PLAN_DAY_TAKEN until replace is set. */
export function useWearLookOnDay() {
  const after = useAfterPlanChange();
  useSetTokenIfAvailable();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: ({ outfit_id, day, replace }: { outfit_id: string; day: string; replace?: boolean }) =>
      api.post<Outfit>(`/outfits/${outfit_id}/wear-today`, { scheduled_for: day, replace }),
    onSuccess: after,
  });
}

/** A day that has come: these pieces were worn on it. */
export function useWearPiecesOnDay() {
  const after = useAfterPlanChange();
  useSetTokenIfAvailable();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: (input: {
      day: string;
      items: string[];
      replace?: boolean;
      occasion?: string;
      /** Changing the pieces of a day keeps its thumbs up. */
      keepReaction?: boolean;
    }) =>
      api.post<Outfit>('/wear-check/log', {
        worn_on: input.day,
        items: input.items,
        replace: input.replace,
        ...(input.occasion ? { occasion: input.occasion } : {}),
        ...(input.keepReaction ? { keep_reaction: true } : {}),
      }),
    onSuccess: after,
  });
}

/** Take back what was worn on a day: the day is empty again, as after removing "Worn". */
export function useUnwearDay() {
  const after = useAfterPlanChange();
  useSetTokenIfAvailable();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: (day: string) => api.delete(`/plans/day/${day}/worn`),
    onSuccess: after,
  });
}

/** Thumbs up for a day that has come. One answer per day, so the dashboard card and the
 * calendar show the same. */
export function useSetDayReaction() {
  const queryClient = useQueryClient();
  useSetTokenIfAvailable();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: ({ day, ...reaction }: DayReaction & { day: string }) =>
      api.put<DayReaction>(`/plans/day/${day}/reaction`, reaction),
    onMutate: async ({ day, ...reaction }) => {
      const key = queryKeys.plans.day(day);
      await queryClient.cancelQueries({ queryKey: key });
      const before = queryClient.getQueryData<DayOutfits>(key);
      if (before) queryClient.setQueryData<DayOutfits>(key, { ...before, reaction });
      return { before };
    },
    onError: (_err, { day }, context) => {
      if (context?.before) queryClient.setQueryData(queryKeys.plans.day(day), context.before);
    },
    onSettled: (_data, _err, { day }) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.plans.day(day) });
      queryClient.invalidateQueries({ queryKey: queryKeys.outfits.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.wearStats.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.analytics.all });
    },
  });
}

function useAfterCompliment() {
  const queryClient = useQueryClient();
  return (day: string, compliments?: number) => {
    const key = queryKeys.plans.day(day);
    const before = queryClient.getQueryData<DayOutfits>(key);
    if (before && compliments !== undefined) {
      queryClient.setQueryData<DayOutfits>(key, { ...before, compliments });
    }
    queryClient.invalidateQueries({ queryKey: key });
    queryClient.invalidateQueries({ queryKey: queryKeys.wearStats.all });
    queryClient.invalidateQueries({ queryKey: queryKeys.analytics.all });
    // An entire-outfit compliment raises the outfit's counter and may add a Lookbook entry.
    queryClient.invalidateQueries({ queryKey: queryKeys.outfits.all });
  };
}

/** Someone complimented today's outfit (dashboard only): every piece gets +1, or only itemId.
 * Every tap counts again; each piece keeps its own counter. */
export function useComplimentDay() {
  const after = useAfterCompliment();
  useSetTokenIfAvailable();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: ({ day, itemId }: { day: string; itemId?: string }) =>
      api.post<{ compliments: number }>(
        `/plans/day/${day}/compliments`,
        itemId ? { item_id: itemId } : {}
      ),
    onSuccess: (data, { day }) => after(day, data?.compliments),
  });
}

/** Take back today's last compliment (a mistap). */
export function useUndoCompliment() {
  const after = useAfterCompliment();
  useSetTokenIfAvailable();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: (day: string) =>
      api.delete<{ compliments: number }>(`/plans/day/${day}/compliments/last`),
    onSuccess: (data, day) => after(day, data?.compliments),
  });
}
