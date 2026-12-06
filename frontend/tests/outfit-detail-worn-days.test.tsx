import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { render, screen } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { describe, expect, it, vi } from 'vitest'
import OutfitDetailPage from '@/app/dashboard/outfits/[id]/page'

vi.unmock('next-intl')

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useParams: () => ({ id: 'tpl' }),
}))

// The lookbook copy of a look that was worn as an AI suggestion before it was saved: no dated
// copies made from the lookbook entry, but the outfit's "Worn" tag comes from the AI record.
const template = {
  replaces_outfit_id: null,
  cloned_from_outfit_id: 'ai1',
  id: 'tpl',
  scheduled_for: null,
  source: 'manual',
  occasion: 'casual',
  name: 'Blue weekend',
  items: [],
  feedback: null,
}
const group = vi.hoisted(() => ({
  value: undefined as unknown,
}))

vi.mock('@/lib/hooks/use-outfits', () => ({
  useOutfit: () => ({ data: template, isLoading: false }),
  useOutfits: () => ({ data: { outfits: [], total: 0, page: 1, page_size: 10, has_more: false } }),
  useDeleteOutfit: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useBulkDeleteOutfits: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useOutfitGroup: () => ({ data: group.value }),
  useRemoveOutfitTag: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useRefreshOutfitSummary: () => ({ mutate: vi.fn(), isPending: false, error: null }),
}))
vi.mock('@/lib/hooks/use-studio', () => ({
  useWearToday: () => ({ mutateAsync: vi.fn(), isPending: false }),
}))
vi.mock('@/lib/hooks/use-user', () => ({ useUserToday: () => () => '2026-12-05' }))
vi.mock('@/components/tryon/outfit-try-on', () => ({ OutfitTryOn: () => null }))
vi.mock('@/components/shared/lineage-card', () => ({ LineageCard: () => null }))
vi.mock('@/components/shared/clone-to-lookbook-dialog', () => ({
  CloneToLookbookDialog: () => null,
}))

function messages(namespace: string) {
  return JSON.parse(
    readFileSync(resolve(__dirname, '..', 'messages', 'en', `${namespace}.json`), 'utf8'),
  )
}
const en = {
  outfits: messages('outfits'),
  common: messages('common'),
  history: messages('history'),
  constants: messages('constants'),
}

function renderPage() {
  render(
    <NextIntlClientProvider locale="en" messages={en} onError={() => {}}>
      <OutfitDetailPage />
    </NextIntlClientProvider>,
  )
}

describe('lookbook outfit worn days', () => {
  it('lists a day the outfit was worn under another tag instead of "not worn yet"', () => {
    group.value = {
      representative_id: 'tpl',
      tags: ['lookbook', 'worn', 'ai'],
      members: [
        { id: 'tpl', tags: ['lookbook'], scheduled_for: null, worn_at: null, matches_filter: true },
        {
          id: 'ai1',
          tags: ['worn', 'ai'],
          scheduled_for: '2026-12-01',
          worn_at: '2026-12-01',
          matches_filter: true,
        },
      ],
      wear_count: 1,
      last_worn: '2026-12-01',
    }
    renderPage()

    expect(screen.queryByText(en.outfits.detail.notWornYet)).not.toBeInTheDocument()
    const day = screen
      .getAllByRole('link')
      .find((element) => element.getAttribute('href') === '/dashboard/outfits/ai1')
    expect(day).toBeDefined()
  })

  it('still says "not worn yet" when no record of the outfit was worn', () => {
    group.value = {
      representative_id: 'tpl',
      tags: ['lookbook', 'ai'],
      members: [
        { id: 'tpl', tags: ['lookbook'], scheduled_for: null, worn_at: null, matches_filter: true },
        { id: 'ai1', tags: ['ai'], scheduled_for: '2026-12-01', worn_at: null, matches_filter: true },
      ],
      wear_count: 0,
      last_worn: null,
    }
    renderPage()

    expect(screen.getByText(en.outfits.detail.notWornYet)).toBeInTheDocument()
  })
})
