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

export type WearAnswer = 'wore' | 'not_this' | 'something_else';

export const wearCheckKey = queryKeys.wearCheck;

/** Chosen outfits from the last days still waiting for "Did you wear it?". */
export function useWearChecks() {
  const { status } = useSession();
  useSetTokenIfAvailable();
  return useQuery({
    queryKey: wearCheckKey,
    queryFn: () => api.get<{ outfits: Outfit[] }>('/wear-check'),
    enabled: status !== 'loading',
  });
}

function useAfterWear() {
  const queryClient = useQueryClient();
  return () => {
    // Calendar, history, outfit tags, analytics and the wear check itself all show this answer.
    invalidateOutfitCaches(queryClient);
    queryClient.invalidateQueries({ queryKey: gapReportKey });
    invalidateEveryItemWearCache(queryClient);
  };
}

export function useAnswerWearCheck() {
  const after = useAfterWear();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: ({
      outfitId,
      answer,
      items,
    }: {
      outfitId: string;
      answer: WearAnswer;
      items?: string[];
    }) => api.post<Outfit>(`/wear-check/${outfitId}`, { answer, items: items ?? [] }),
    onSuccess: after,
  });
}

export function useLogWorn() {
  const after = useAfterWear();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: (input: { worn_on: string; items: string[]; occasion?: string }) =>
      api.post<Outfit>('/wear-check/log', input),
    onSuccess: after,
  });
}
