import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api, API_BASE_PATH, apiErrorFromBody, getAccessToken, networkErrorNow } from '@/lib/api';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { queryKeys } from '@/lib/hooks/query-keys';

export type TryOnCategory = 'upper_body' | 'lower_body' | 'full_body';
export type TryOnStatus = 'pending' | 'processing' | 'completed' | 'failed';

export interface TryOnGarment {
  item_id: string | null;
  type: string | null;
  name: string | null;
  label: string;
  image_url: string | null;
}

export interface TryOn {
  id: string;
  status: TryOnStatus;
  category: TryOnCategory;
  person_image_url: string | null;
  result_image_url: string | null;
  garments: TryOnGarment[];
  skipped: TryOnGarment[];
  outfit_id: string | null;
  /** Set when the try-on dresses a piece scanned in "Should I buy this?". */
  scan_id?: string | null;
  /** Shoes and accessories were dressed ("Include shoes and accessories" was on). */
  include_extras: boolean;
  model: string | null;
  error: string | null;
  duration_ms: number | null;
  created_at: string;
  completed_at: string | null;
}

export interface TryOnConfig {
  enabled: boolean;
  daily_limit: number;
  used_today: number;
  profile_photo_url: string | null;
  profile_photo_category: TryOnCategory | null;
}

interface TryOnList {
  items: TryOn[];
  total: number;
}

export const tryOnKeys = {
  config: ['try-on', 'config'] as const,
  list: (outfitId?: string) => ['try-on', 'list', outfitId ?? 'all'] as const,
  scan: (scanId: string) => ['try-on', 'scan', scanId] as const,
  all: queryKeys.tryOns,
};

export function isRunning(tryOn: Pick<TryOn, 'status'>): boolean {
  return tryOn.status === 'pending' || tryOn.status === 'processing';
}

/** Multipart requests go through fetch directly: api.post always sends JSON. */
export async function sendForm<T>(
  endpoint: string,
  method: 'POST' | 'PUT',
  form: FormData,
  sessionToken?: string
): Promise<T> {
  const token = sessionToken || getAccessToken();
  let response: Response;
  try {
    response = await fetch(`${API_BASE_PATH}${endpoint}`, {
      method,
      body: form,
      credentials: 'include',
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
  } catch {
    throw networkErrorNow();
  }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw apiErrorFromBody(response.status, data);
  }
  return response.json();
}

export function useTryOnConfig() {
  const { status } = useSession();
  useSetTokenIfAvailable();
  return useQuery({
    queryKey: tryOnKeys.config,
    queryFn: () => api.get<TryOnConfig>('/try-on/config'),
    enabled: status !== 'loading',
  });
}

/**
 * Try-ons, newest first. Polls every 3 seconds while one is still generating.
 * For an outfit this includes the try-ons of its other records with the same items (its AI
 * suggestion, lookbook copy and worn days), since the outfit list shows them as one outfit.
 */
export function useTryOns(outfitId?: string) {
  const { status } = useSession();
  useSetTokenIfAvailable();
  return useQuery({
    queryKey: tryOnKeys.list(outfitId),
    queryFn: () =>
      api.get<TryOnList>('/try-on', {
        params: {
          limit: '60',
          ...(outfitId ? { outfit_id: outfitId, same_items: 'true' } : {}),
        },
      }),
    enabled: status !== 'loading',
    refetchInterval: (query) =>
      query.state.data?.items.some(isRunning) ? 3000 : false,
  });
}

/** Try-ons of one scanned piece, newest first; polls while one is generating. */
export function useScanTryOns(scanId: string, enabled = true) {
  const { status } = useSession();
  useSetTokenIfAvailable();
  return useQuery({
    queryKey: tryOnKeys.scan(scanId),
    queryFn: () =>
      api.get<TryOnList>('/try-on', { params: { limit: '10', scan_id: scanId } }),
    enabled: enabled && status !== 'loading',
    refetchInterval: (query) =>
      query.state.data?.items.some(isRunning) ? 3000 : false,
  });
}

export interface StartTryOn {
  personPhoto?: File | null;
  saveAsProfilePhoto?: boolean;
  category?: TryOnCategory;
  itemId?: string;
  /** Wardrobe pieces picked on the Try-On tab; they follow the same rules as an outfit. */
  itemIds?: string[];
  outfitId?: string;
  /** A piece scanned in "Should I buy this?"; itemIds are then worn with it. */
  scanId?: string;
  garmentPhoto?: File | null;
  garmentLabel?: string;
  /** Wardrobe pieces and outfits: also dress shoes, socks, tights, ties and accessories. */
  includeExtras?: boolean;
}

export function useStartTryOn() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: (input: StartTryOn) => {
      const form = new FormData();
      if (input.personPhoto) form.append('person_photo', input.personPhoto);
      if (input.saveAsProfilePhoto) form.append('save_as_profile_photo', 'true');
      if (input.category) form.append('category', input.category);
      if (input.itemId) form.append('item_id', input.itemId);
      input.itemIds?.forEach((id) => form.append('item_ids', id));
      if (input.outfitId) form.append('outfit_id', input.outfitId);
      if (input.scanId) form.append('scan_id', input.scanId);
      if (input.garmentPhoto) form.append('garment_photo', input.garmentPhoto);
      if (input.garmentLabel) form.append('garment_label', input.garmentLabel);
      if (input.includeExtras) form.append('include_extras', 'true');
      return sendForm<TryOn>('/try-on', 'POST', form, session?.accessToken);
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: tryOnKeys.all }),
  });
}

export function useSaveTryOnPhoto() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: ({ photo, category }: { photo: File; category: TryOnCategory }) => {
      const form = new FormData();
      form.append('photo', photo);
      form.append('category', category);
      return sendForm<TryOnConfig>('/try-on/profile-photo', 'PUT', form, session?.accessToken);
    },
    onSuccess: (config) => queryClient.setQueryData(tryOnKeys.config, config),
  });
}

export function useDeleteTryOnPhoto() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: () => api.delete<void>('/try-on/profile-photo'),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: tryOnKeys.config }),
  });
}

export function useDeleteTryOn() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: (id: string) => api.delete<void>(`/try-on/${id}`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: tryOnKeys.all }),
  });
}
