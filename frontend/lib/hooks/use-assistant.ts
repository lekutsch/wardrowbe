import { useQuery } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api, ApiError } from '@/lib/api';
import { queryKeys } from '@/lib/hooks/query-keys';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';

/**
 * Ask AI. The chat and inspo pictures live only in this page's memory: the server keeps no
 * copy, so leaving the page ends the chat. Each answer is a job the page polls, because the AI
 * thinks for up to a minute and an image can take longer.
 */

export interface InspoKeepItem {
  id: string;
  type: string;
  name: string | null;
  thumbnail_url: string | null;
}

export interface InspoNewPiece {
  type: string;
  description: string;
}

export interface InspoPlan {
  title: string | null;
  base_outfit_id: string | null;
  base_outfit_name: string | null;
  keep_items: InspoKeepItem[];
  new_pieces: InspoNewPiece[];
}

export interface ChatAnswer {
  answer: string;
  inspo: InspoPlan | null;
  make_inspo_now: boolean;
}

export interface InspoImage {
  image: string;
  model: string;
}

interface Job<T> {
  id: string;
  kind: 'chat' | 'inspo';
  status: 'running' | 'done' | 'failed';
  result: T | null;
  error_code: string | null;
  error_params: Record<string, string | number> | null;
}

export interface ChatTurn {
  role: 'user' | 'assistant';
  content: string;
  inspo?: { title: string | null; keep_item_ids: string[]; new_pieces: InspoNewPiece[] } | null;
}

export interface InspoConfig {
  enabled: boolean;
  has_photo: boolean;
  daily_limit: number;
  used_today: number;
}

const POLL_MS = 2000;
// Longer than the server's text timeout plus every image model's timeout.
const GIVE_UP_MS = 12 * 60 * 1000;

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

async function waitFor<T>(job: Job<T>, signal?: AbortSignal): Promise<T> {
  const started = Date.now();
  let current = job;
  while (current.status === 'running') {
    if (signal?.aborted) throw new DOMException('aborted', 'AbortError');
    if (Date.now() - started > GIVE_UP_MS) {
      throw new ApiError('timeout', 504, { error_code: 'AI_ANSWER_TIMEOUT' });
    }
    await sleep(POLL_MS);
    current = await api.get<Job<T>>(`/assistant/jobs/${current.id}`);
  }
  if (current.status === 'failed' || !current.result) {
    throw new ApiError('Ask AI failed', 500, {
      error_code: current.error_code ?? 'ASSISTANT_FAILED',
      params: current.error_params ?? {},
    });
  }
  return current.result;
}

export async function askAssistant(
  message: string,
  history: ChatTurn[],
  signal?: AbortSignal
): Promise<ChatAnswer> {
  const job = await api.post<Job<ChatAnswer>>('/assistant/chat', { message, history });
  return waitFor(job, signal);
}

export async function createInspo(
  plan: InspoPlan,
  includeExtras: boolean,
  signal?: AbortSignal
): Promise<InspoImage> {
  const job = await api.post<Job<InspoImage>>('/assistant/inspo', {
    keep_item_ids: plan.keep_items.map((i) => i.id),
    new_pieces: plan.new_pieces,
    include_extras: includeExtras,
  });
  return waitFor(job, signal);
}

export function useInspoConfig() {
  const { status } = useSession();
  useSetTokenIfAvailable();
  return useQuery({
    queryKey: queryKeys.inspoConfig,
    queryFn: () => api.get<InspoConfig>('/assistant/inspo/config'),
    enabled: status !== 'loading',
  });
}

/** The ready-made questions on the dashboard card and the empty chat (assistant.examples.*). */
export const ASK_EXAMPLES = ['color', 'wearMore', 'nextBuy'] as const;
export type AskExample = (typeof ASK_EXAMPLES)[number];

export interface OutfitChoice {
  id: string;
  name: string | null;
  occasion: string;
  kind: 'lookbook' | 'worn' | 'planned';
  day: string | null;
  items: InspoKeepItem[];
}

/** Owned outfits a new piece can be shown on ("Choose another outfit"). Loaded when asked. */
export function useInspoOutfits(enabled: boolean) {
  const { status } = useSession();
  useSetTokenIfAvailable();
  return useQuery({
    queryKey: queryKeys.inspoOutfits,
    queryFn: () => api.get<{ outfits: OutfitChoice[] }>('/assistant/inspo/outfits'),
    enabled: enabled && status !== 'loading',
    select: (data) => data.outfits,
  });
}
