'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { queryKeys } from '@/lib/hooks/query-keys';
import type { Item } from '@/lib/types';

export type ReviewDecision = 'keep' | 'unsure' | 'let_go';
export const LET_GO_REASONS = ['donated', 'sold', 'doesnt_fit', 'worn_out', 'other'] as const;
export type LetGoReason = (typeof LET_GO_REASONS)[number];

export interface ReviewQueue {
  items: Item[];
  remaining: number;
}

export const reviewKeys = {
  queue: ['review', 'queue'] as const,
};

/**
 * The pieces to review, least worn first. Loaded once per visit and not refetched in the
 * background, so the order doesn't shift under the user while they answer.
 */
export function useReviewQueue() {
  const { status } = useSession();
  useSetTokenIfAvailable();
  return useQuery({
    queryKey: reviewKeys.queue,
    queryFn: () => api.get<ReviewQueue>('/review', { params: { limit: '50' } }),
    enabled: status !== 'loading',
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    // Dropped when the page closes, so a later visit never starts from answered pieces.
    gcTime: 0,
  });
}

export function useReviewDecision() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: ({
      itemId,
      decision,
      reason,
    }: {
      itemId: string;
      decision: ReviewDecision;
      reason?: LetGoReason | null;
    }) => api.post(`/review/${itemId}`, { decision, reason: reason ?? null }),
    onSuccess: (_data, { decision }) => {
      if (decision === 'let_go') queryClient.invalidateQueries({ queryKey: queryKeys.items.all });
    },
  });
}

export function useUndoReview() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: (itemId: string) => api.delete<void>(`/review/${itemId}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.items.all }),
  });
}

export function useRestoreItem() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: (itemId: string) => api.post<Item>(`/items/${itemId}/restore`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.items.all });
      queryClient.invalidateQueries({ queryKey: reviewKeys.queue });
    },
  });
}
