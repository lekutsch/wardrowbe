'use client';

import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '@/lib/api';
import {
  invalidateEveryItemWearCache,
  invalidateOutfitCaches,
} from '@/lib/hooks/cache-invalidation';
import { gapReportKey } from '@/lib/hooks/use-gap-report';
import type { Outfit } from '@/lib/types';


function useAfterWear() {
  const queryClient = useQueryClient();
  return () => {
    // Calendar, history, outfit tags, analytics and that day's plan all show what was worn.
    invalidateOutfitCaches(queryClient);
    queryClient.invalidateQueries({ queryKey: gapReportKey });
    invalidateEveryItemWearCache(queryClient);
  };
}

export function useLogWorn() {
  const after = useAfterWear();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: (input: { worn_on: string; items: string[]; occasion?: string; replace?: boolean }) =>
      api.post<Outfit>('/wear-check/log', input),
    onSuccess: after,
  });
}
