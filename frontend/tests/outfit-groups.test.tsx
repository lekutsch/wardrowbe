import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, renderHook, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { OutfitCard } from '@/components/outfits/outfit-card'
import { OutfitTags } from '@/components/outfits/outfit-tags'
import { api } from '@/lib/api'
import { queryKeys } from '@/lib/hooks/query-keys'
import { useBulkDeleteOutfits } from '@/lib/hooks/use-outfits'
import { recordIdsForCards } from '@/lib/outfit-groups'
import type { Outfit, OutfitGroupInfo } from '@/lib/types'

vi.mock('@/lib/api', () => ({
  api: { get: vi.fn(), post: vi.fn() },
  setAccessToken: vi.fn(),
}))
vi.mock('@/lib/hooks/use-user', () => ({ useUserToday: () => () => '2026-12-05' }))

const group: OutfitGroupInfo = {
  representative_id: 'lookbook',
  tags: ['lookbook', 'worn', 'ai'],
  members: [
    { id: 'lookbook', tags: ['lookbook'], source: 'manual', occasion: 'casual', status: 'pending', scheduled_for: null, worn_at: null, matches_filter: false },
    { id: 'wear', tags: ['worn'], source: 'manual', occasion: 'casual', status: 'pending', scheduled_for: '2026-12-05', worn_at: '2026-12-05', matches_filter: true },
    { id: 'ai', tags: ['ai'], source: 'on_demand', occasion: 'casual', status: 'accepted', scheduled_for: '2026-12-04', worn_at: null, matches_filter: false },
  ],
  wear_count: 1,
  last_worn: '2026-12-05',
}

const card = {
  id: 'lookbook',
  occasion: 'casual',
  scheduled_for: null,
  source: 'manual',
  items: [],
  group,
} as unknown as Outfit

afterEach(() => {
  vi.mocked(api.post).mockReset()
})

describe('one outfit, several tags', () => {
  it('shows every tag of the outfit on its one card', () => {
    render(<OutfitCard outfit={card} />)

    expect(screen.getByText('lookbook')).toBeInTheDocument()
    expect(screen.getByText('worn')).toBeInTheDocument()
    expect(screen.getByText('ai')).toBeInTheDocument()
  })

  it('gives history and family cards the same tags as the list', () => {
    render(<OutfitTags outfit={card} />)

    expect(screen.getByText('worn')).toBeInTheDocument()
    expect(screen.getByText('ai')).toBeInTheDocument()
  })

  it('deletes the whole outfit under All but only the chip records under a tag chip', () => {
    const selected = new Set(['lookbook'])

    expect(recordIdsForCards([card], selected, false).sort()).toEqual(['ai', 'lookbook', 'wear'])
    expect(recordIdsForCards([card], selected, true)).toEqual(['wear'])
  })

  it('keeps an ungrouped outfit id as it is', () => {
    expect(recordIdsForCards([], new Set(['plain']), true)).toEqual(['plain'])
  })

  it('keeps the card while some of its records remain', async () => {
    vi.mocked(api.post).mockResolvedValue({ deleted: 1, failed: 0 })
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const key = queryKeys.outfits.infinite({ group: 'outfit' }, 24)
    client.setQueryData(key, {
      pages: [{ outfits: [card], total: 1, page: 1, page_size: 24, has_more: false }],
      pageParams: [1],
    })
    const { result } = renderHook(useBulkDeleteOutfits, {
      wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
    })

    await act(() => result.current.mutateAsync({ outfit_ids: ['wear'] }))
    const after = client.getQueryData<{ pages: { outfits: Outfit[]; total: number }[] }>(key)
    expect(after?.pages[0].outfits.map((o) => o.id)).toEqual(['lookbook'])

    await act(() => result.current.mutateAsync({ outfit_ids: ['lookbook', 'wear', 'ai'] }))
    const gone = client.getQueryData<{ pages: { outfits: Outfit[]; total: number }[] }>(key)
    expect(gone?.pages[0].outfits).toEqual([])
    expect(gone?.pages[0].total).toBe(0)
  })
})
