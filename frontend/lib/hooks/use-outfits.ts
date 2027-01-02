import {
  type InfiniteData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { BulkBatchResponse, drainCursor } from '@/lib/bulk-batches';
import { useSetTokenIfAvailable, applySessionToken } from '@/lib/hooks/use-session-token';
import type {
  FamilyRating,
  Outfit,
  OutfitGroupInfo,
  OutfitGroupScope,
  OutfitStatus,
  OutfitTag,
} from '@/lib/types';
import { formatDateKey } from '@/lib/utils';
import { useUserToday } from '@/lib/hooks/use-user';
import { DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE } from '@/lib/pagination';
import { queryKeys } from '@/lib/hooks/query-keys';
import { invalidateEveryItemWearCache, invalidateOutfitCaches } from '@/lib/hooks/cache-invalidation';

export type {
  FeedbackSummary,
  Outfit,
  OutfitGroupInfo,
  OutfitGroupMember,
  OutfitTag,
  OutfitItem,
  OutfitSource,
  OutfitStatus,
  WeatherData,
  WoreInsteadItem,
} from '@/lib/types';

export interface OutfitListResponse {
  outfits: Outfit[];
  total: number;
  page: number;
  page_size: number;
  has_more: boolean;
}

export interface OutfitFilters {
  status?: OutfitStatus;
  occasion?: string;
  date_from?: string;
  date_to?: string;
  source?: string;
  is_lookbook?: boolean;
  is_replacement?: boolean;
  has_source_item?: boolean;
  worn?: boolean;
  /** Worn outfits and looks planned for today or a coming day (the Worn / Planned chip). */
  worn_or_planned?: boolean;
  /** Only outfits complimented as a whole (the Complimented chip). */
  complimented?: boolean;
  // Only disliked outfits (thumbs down, "Try another"); every other list leaves them out.
  disliked?: boolean;
  search?: string;
  occasions?: string[];
  cloned_from_outfit_id?: string;
  // One entry per look, carrying the tags of all its records. 'outfit' groups every record
  // with the same items (Outfits list), 'day' only those on the same day (calendars, feeds).
  group?: OutfitGroupScope;
}

export interface FeedbackData {
  accepted?: boolean;
  rating?: number;
  comfort_rating?: number;
  style_rating?: number;
  comment?: string;
  worn?: boolean;
  worn_with_modifications?: boolean;
  modification_notes?: string;
  actually_worn?: boolean;
  wore_instead_items?: string[];
  /** The day holds another outfit: replace it (else 409 PLAN_DAY_TAKEN). */
  replace?: boolean;
}

export interface FeedbackResponse {
  id: string;
  outfit_id: string;
  accepted: boolean | null;
  rating: number | null;
  comfort_rating: number | null;
  style_rating: number | null;
  comment: string | null;
  worn_at: string | null;
  worn_with_modifications: boolean;
  modification_notes: string | null;
  actually_worn: boolean | null;
  wore_instead_items: string[] | null;
  created_at: string;
}

function outfitListParams(filters: OutfitFilters, page: number, pageSize: number) {
  const params: Record<string, string> = {
    page: String(page),
    page_size: String(pageSize),
  };

  if (filters.status) params.status = filters.status;
  if (filters.occasion) params.occasion = filters.occasion;
  if (filters.date_from) params.date_from = filters.date_from;
  if (filters.date_to) params.date_to = filters.date_to;
  if (filters.source) params.source = filters.source;
  if (filters.is_lookbook !== undefined) params.is_lookbook = String(filters.is_lookbook);
  if (filters.is_replacement !== undefined)
    params.is_replacement = String(filters.is_replacement);
  if (filters.has_source_item !== undefined)
    params.has_source_item = String(filters.has_source_item);
  if (filters.worn !== undefined) params.worn = String(filters.worn);
  if (filters.worn_or_planned) params.worn_or_planned = 'true';
  if (filters.complimented) params.complimented = 'true';
  if (filters.disliked) params.disliked = 'true';
  if (filters.search) params.search = filters.search;
  if (filters.occasions?.length) params.occasions = filters.occasions.join(',');
  if (filters.cloned_from_outfit_id)
    params.cloned_from_outfit_id = filters.cloned_from_outfit_id;
  if (filters.group) params.group = filters.group;

  return params;
}

export function useOutfits(filters: OutfitFilters = {}, page = 1, pageSize = DEFAULT_PAGE_SIZE) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.outfits.list(filters, page, pageSize),
    queryFn: () =>
      api.get<OutfitListResponse>('/outfits', {
        params: outfitListParams(filters, page, pageSize),
      }),
    enabled: status !== 'loading',
  });
}

export function useInfiniteOutfits(filters: OutfitFilters = {}, pageSize = DEFAULT_PAGE_SIZE) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useInfiniteQuery({
    queryKey: queryKeys.outfits.infinite(filters, pageSize),
    queryFn: ({ pageParam }) =>
      api.get<OutfitListResponse>('/outfits', {
        params: outfitListParams(filters, pageParam, pageSize),
      }),
    initialPageParam: 1,
    getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
    enabled: status !== 'loading',
    refetchInterval: (query) =>
      summaryPollInterval(query.state.data?.pages.flatMap((page) => page.outfits)),
  });
}

// After a look was saved, the AI writes its name and text in the background (about a minute).
// The list asks again until that is done, so the generated name appears by itself.
const SUMMARY_POLL_MS = 5000;

export function summaryPollInterval(outfits: Outfit[] | undefined): number | false {
  return outfits?.some((o) => o.summary_writing) ? SUMMARY_POLL_MS : false;
}

type CachedOutfitList = OutfitListResponse | InfiniteData<OutfitListResponse, number>;

// Every entry under queryKeys.outfits.all is either a single page or the infinite list's pages,
// so the optimistic updaters must rewrite both shapes.
function mapCachedOutfitPages(
  cached: CachedOutfitList | undefined,
  update: (page: OutfitListResponse) => OutfitListResponse,
): CachedOutfitList | undefined {
  if (!cached) return cached;
  if ('pages' in cached) return { ...cached, pages: cached.pages.map(update) };
  return update(cached);
}

export function useOutfit(outfitId: string | undefined) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.outfit(outfitId ?? ''),
    queryFn: () => api.get<Outfit>(`/outfits/${outfitId}`),
    enabled: !!outfitId && status !== 'loading',
  });
}

export function useAcceptOutfit() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (outfitId: string) => api.post<Outfit>(`/outfits/${outfitId}/accept`),
    onSuccess: (_, outfitId) => {
      invalidateOutfitCaches(queryClient, outfitId);
    },
  });
}

export function useRejectOutfit() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (outfitId: string) => api.post<Outfit>(`/outfits/${outfitId}/reject`),
    onSuccess: (_, outfitId) => {
      invalidateOutfitCaches(queryClient, outfitId);
    },
  });
}

export function useSubmitFeedback() {
  const queryClient = useQueryClient();

  return useMutation({
    // The feedback dialog shows its own error, or the Cancel / Replace question for a taken day.
    meta: { toastsOwnErrors: true },
    mutationFn: ({ outfitId, feedback }: { outfitId: string; feedback: FeedbackData }) =>
      api.post<FeedbackResponse>(`/outfits/${outfitId}/feedback`, feedback),
    onSuccess: (_, { outfitId, feedback }) => {
      invalidateOutfitCaches(queryClient, outfitId);
      if (feedback.worn) invalidateEveryItemWearCache(queryClient);
    },
  });
}

export function useDeleteOutfit() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (outfitId: string) => api.delete<void>(`/outfits/${outfitId}`),
    onSuccess: () => {
      invalidateOutfitCaches(queryClient);
    },
  });
}

export function useOutfitGroup(outfitId: string | undefined) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.outfitGroup(outfitId ?? ''),
    queryFn: () => api.get<OutfitGroupInfo>(`/outfits/${outfitId}/group`),
    enabled: !!outfitId && status !== 'loading',
  });
}

// Has the AI rewrite the headline, highlights and tip of an outfit whose pieces were changed.
// Takes as long as a suggestion (up to about a minute); the old text stays until it is done.
export function useRefreshOutfitSummary() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (outfitId: string) => api.post<Outfit>(`/outfits/${outfitId}/refresh-summary`),
    onSuccess: (outfit, outfitId) => {
      // Show the new text at once, without a flash of the old "may not fit" note.
      queryClient.setQueryData(queryKeys.outfit(outfitId), outfit);
    },
    onSettled: (_, __, outfitId) => {
      invalidateOutfitCaches(queryClient, outfitId);
    },
  });
}

export function useRemoveOutfitTag() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ outfitId, tag }: { outfitId: string; tag: OutfitTag }) =>
      api.post<OutfitGroupInfo>(`/outfits/${outfitId}/tags/remove`, { tag }),
    onSuccess: (_, { outfitId, tag }) => {
      invalidateOutfitCaches(queryClient, outfitId);
      if (tag === 'worn') invalidateEveryItemWearCache(queryClient);
      // The removed records' try-ons now belong to a record that stays.
      queryClient.invalidateQueries({ queryKey: queryKeys.tryOns });
    },
  });
}

export interface BulkDeleteOutfitsResponse extends BulkBatchResponse {
  deleted: number;
  failed: number;
}

export interface BulkOutfitOperationParams {
  // Either provide explicit outfit_ids, or use select_all with excluded_ids
  outfit_ids?: string[];
  select_all?: boolean;
  excluded_ids?: string[];
  // Filters to apply when using select_all (to match the current view)
  filters?: OutfitFilters;
  // Worn / Planned chip: a look that is only planned is unplanned, not deleted.
  keep_planned_looks?: boolean;
}

export function useBulkDeleteOutfits() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    mutationFn: async (params: BulkOutfitOperationParams) => {
      applySessionToken(session);
      if (params.select_all) {
        return drainCursor<BulkDeleteOutfitsResponse>('/outfits/bulk/delete', params, [
          'deleted',
          'failed',
        ]);
      }
      return api.post<BulkDeleteOutfitsResponse>('/outfits/bulk/delete', params);
    },
    onMutate: async (params) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.outfits.all });

      const previousData = queryClient.getQueriesData({ queryKey: queryKeys.outfits.all });

      if (params.select_all) {
        const excludedSet = new Set(params.excluded_ids || []);
        queryClient.setQueriesData<CachedOutfitList>({ queryKey: queryKeys.outfits.all }, (old) =>
          mapCachedOutfitPages(old, (page) => ({
            ...page,
            outfits: page.outfits.filter((outfit) => excludedSet.has(outfit.id)),
            total: excludedSet.size,
          })),
        );
      } else if (params.outfit_ids) {
        const deletedSet = new Set(params.outfit_ids);
        const isDeleted = (outfit: Outfit) =>
          outfit.group
            ? outfit.group.members.every((member) => deletedSet.has(member.id))
            : deletedSet.has(outfit.id);
        queryClient.setQueriesData<CachedOutfitList>({ queryKey: queryKeys.outfits.all }, (old) => {
          // total counts the whole list, so every page drops by the cards removed on any page.
          const pages: OutfitListResponse[] = !old ? [] : 'pages' in old ? old.pages : [old];
          const removed = pages.reduce(
            (sum, page) => sum + page.outfits.filter((outfit) => isDeleted(outfit)).length,
            0,
          );
          return mapCachedOutfitPages(old, (page) => ({
            ...page,
            outfits: page.outfits.filter((outfit) => !isDeleted(outfit)),
            total: page.total - removed,
          }));
        });
      }

      return { previousData };
    },
    onError: (_err, _params, context) => {
      if (context?.previousData) {
        context.previousData.forEach(([queryKey, data]) => {
          queryClient.setQueryData(queryKey, data);
        });
      }
    },
    onSettled: () => {
      invalidateOutfitCaches(queryClient);
    },
  });
}

export function useCalendarOutfits(year: number, month: number, filters: OutfitFilters = {}) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  const date_from = formatDateKey(new Date(year, month - 1, 1));
  const date_to = formatDateKey(new Date(year, month, 0));

  const params: Record<string, string> = {
    page: '1',
    page_size: String(MAX_PAGE_SIZE),
    date_from,
    date_to,
    // One card per day and look: a suggestion and its wear that day show once.
    group: 'day',
  };

  if (filters.status) params.status = filters.status;
  if (filters.occasion) params.occasion = filters.occasion;

  return useQuery({
    queryKey: queryKeys.calendarOutfits.month(year, month, filters),
    queryFn: () => api.get<OutfitListResponse>('/outfits', { params }),
    enabled: status !== 'loading',
  });
}

/** Suggestions for today or a coming day that wait for an answer. Lookbook looks and past
 * days are not waiting for anything, so they are not listed. */
export function usePendingOutfits(limit = 3) {
  const { status } = useSession();
  useSetTokenIfAvailable();
  const today = useUserToday()();

  const params: Record<string, string> = {
    page: '1',
    page_size: String(limit),
    status: 'pending,sent,viewed',
    source: 'scheduled,on_demand,external',
    date_from: today,
    worn: 'false',
  };

  return useQuery({
    queryKey: queryKeys.pendingOutfits.list(limit),
    queryFn: () => api.get<OutfitListResponse>('/outfits', { params }),
    enabled: status !== 'loading',
  });
}

// --- Family rating hooks ---

export function useSubmitFamilyRating() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ outfitId, rating, comment }: { outfitId: string; rating: number; comment?: string }) =>
      api.post<FamilyRating>(`/outfits/${outfitId}/family-rating`, { rating, comment }),
    onSuccess: (_, { outfitId }) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.outfits.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.outfit(outfitId) });
      queryClient.invalidateQueries({ queryKey: queryKeys.familyRatings(outfitId) });
      queryClient.invalidateQueries({ queryKey: queryKeys.calendarOutfits.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.familyOutfits.all });
    },
  });
}

export function useFamilyRatings(outfitId: string | undefined) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.familyRatings(outfitId ?? ''),
    queryFn: () => api.get<FamilyRating[]>(`/outfits/${outfitId}/family-ratings`),
    enabled: !!outfitId && status !== 'loading',
  });
}

export function useDeleteFamilyRating() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (outfitId: string) => api.delete<void>(`/outfits/${outfitId}/family-rating`),
    onSuccess: (_, outfitId) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.outfits.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.outfit(outfitId) });
      queryClient.invalidateQueries({ queryKey: queryKeys.familyRatings(outfitId) });
      queryClient.invalidateQueries({ queryKey: queryKeys.familyOutfits.all });
    },
  });
}

export function useFamilyOutfits(
  memberId: string | undefined,
  page = 1,
  pageSize = DEFAULT_PAGE_SIZE
) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  const params: Record<string, string> = {
    page: String(page),
    page_size: String(pageSize),
    family_member_id: memberId || '',
    group: 'day',
  };

  return useQuery({
    queryKey: queryKeys.familyOutfits.list(memberId, page, pageSize),
    queryFn: () => api.get<OutfitListResponse>('/outfits', { params }),
    enabled: !!memberId && status !== 'loading',
  });
}
