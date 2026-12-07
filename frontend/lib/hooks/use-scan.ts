'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { queryKeys } from '@/lib/hooks/query-keys';
import { gapReportKey } from '@/lib/hooks/use-gap-report';
import { sendForm } from '@/lib/hooks/use-tryon';

export type ScanVerdict = 'good_fit' | 'second_look' | 'skip' | 'already_own' | 'add_more';
export type ScanReasonKind =
  | 'avoid_color'
  | 'style_disliked'
  | 'style_liked'
  | 'no_occasion'
  | 'no_outfits'
  | 'few_outfits'
  | 'many_outfits'
  | 'already_own'
  | 'similar_owned'
  | 'new_piece'
  | 'fills_gap'
  | 'favorite_color'
  // From the person's own settings (Michael, 2026-12-07). The colour type is tone "info":
  // shown, never counted for or against. The about-me notes are the AI's own words.
  | 'about_me_conflict'
  | 'about_me_fits'
  | 'color_type_flattering'
  | 'color_type_unflattering'
  | 'color_type_neutral';

export interface ScanReason {
  kind: ScanReasonKind;
  tone: 'pro' | 'con' | 'info';
  color?: string | null;
  style?: string | null;
  count?: number | null;
  // about_me_*: the AI's sentence, already in the person's language.
  note?: string | null;
  // color_type_*: the colour type it was read against.
  season?: string | null;
}
export type ScanStatus = 'pending' | 'processing' | 'completed' | 'failed';
export type MatchLabel = 'same' | 'very_close' | 'similar';

export interface ScanPiece {
  id: string;
  type: string;
  name: string | null;
  primary_color: string | null;
  image_url: string | null;
  score: number | null;
  label: MatchLabel | null;
}

export interface ScanGap {
  kind: 'occasion' | 'type' | 'color';
  occasion?: string | null;
  status?: 'missing' | 'thin' | null;
  adds?: number | null;
  type?: string | null;
  color?: string | null;
  owned?: number | null;
}

export interface Scan {
  id: string;
  status: ScanStatus;
  image_url: string | null;
  source_url: string | null;
  title: string | null;
  tags: {
    type?: string;
    primary_color?: string | null;
    colors?: string[];
    pattern?: string | null;
    material?: string | null;
    formality?: string | null;
    description?: string | null;
  } | null;
  verdict: ScanVerdict | null;
  matches: ScanPiece[];
  outfits: { occasion: string; items: ScanPiece[] }[];
  outfit_count: number;
  /** No shoes in the wardrobe yet, so outfits were counted without them. */
  without_shoes?: boolean;
  gaps: ScanGap[];
  /** Every point for and against; missing on scans made before reasons existed. */
  reasons?: ScanReason[];
  item_id: string | null;
  error: string | null;
  created_at: string;
}

export const scanKeys = { all: ['scans'] as const };

export function isScanRunning(scan: Pick<Scan, 'status'>): boolean {
  return scan.status === 'pending' || scan.status === 'processing';
}

/** Recent scans, newest first. Polls every 2 seconds while one is still being analysed. */
export function useScans() {
  const { status } = useSession();
  useSetTokenIfAvailable();
  return useQuery({
    queryKey: scanKeys.all,
    queryFn: () => api.get<{ items: Scan[] }>('/scans', { params: { limit: '20' } }),
    enabled: status !== 'loading',
    refetchInterval: (query) => (query.state.data?.items.some(isScanRunning) ? 2000 : false),
  });
}

export function useStartScan() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: (input: { photo?: File | null; url?: string }) => {
      const form = new FormData();
      if (input.photo) form.append('photo', input.photo);
      if (input.url) form.append('url', input.url);
      return sendForm<Scan>('/scans', 'POST', form, session?.accessToken);
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: scanKeys.all }),
  });
}

export function useBoughtScan() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: (scanId: string) => api.post<{ item_id: string }>(`/scans/${scanId}/bought`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: scanKeys.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.items.all });
      queryClient.invalidateQueries({ queryKey: gapReportKey });
    },
  });
}

export function useDeleteScan() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: (scanId: string) => api.delete<void>(`/scans/${scanId}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: scanKeys.all }),
  });
}
