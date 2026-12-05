'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { queryKeys } from '@/lib/hooks/query-keys';

export type GapSlot = 'top' | 'bottom' | 'one_piece' | 'shoes';
export type GapStatus = 'missing' | 'thin' | 'covered';

export interface OccasionGap {
  occasion: string;
  days_per_week: number;
  outfits: number;
  status: GapStatus;
  counts: Record<GapSlot, number>;
  formality: string[];
  next_piece: GapSlot | null;
  next_piece_adds: number;
}

export interface GapReport {
  occasions: OccasionGap[];
  configured: boolean;
  missing_types: { type: string; count: number }[];
  favorite_colors: { color: string; count: number }[];
  ready_items: number;
}

export interface OccasionSetting {
  occasion: string;
  days_per_week: number;
}

export const gapReportKey = queryKeys.gapReport;

/** Counted on the server from type and formality; no AI, so it is cheap to refetch. */
export function useGapReport() {
  const { status } = useSession();
  useSetTokenIfAvailable();
  return useQuery({
    queryKey: gapReportKey,
    queryFn: () => api.get<GapReport>('/gap-report'),
    enabled: status !== 'loading',
  });
}

export function useSetGapOccasions() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: (occasions: OccasionSetting[]) =>
      api.put<GapReport>('/gap-report/occasions', { occasions }),
    onSuccess: (report) => queryClient.setQueryData(gapReportKey, report),
  });
}
