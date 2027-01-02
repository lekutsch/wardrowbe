import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import StudioEditorPage from '@/app/dashboard/outfits/new/page'
import { summaryPollInterval } from '@/lib/hooks/use-outfits'
import type { Outfit } from '@/lib/types'
import common from '@/messages/en/common.json'
import outfits from '@/messages/en/outfits.json'

const create = vi.fn()
const patch = vi.fn()
const edited = { id: 'o1', name: 'Old headline', occasion: 'casual', items: [{ id: 'i1', type: 'shirt' }], feedback: null }
let search = ''

vi.unmock('next-intl')
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(search),
}))
vi.mock('@/lib/hooks/use-studio', () => ({
  useCreateStudioOutfit: () => ({ mutateAsync: create, isPending: false }),
  usePatchOutfit: () => ({ mutateAsync: patch, isPending: false }),
}))
vi.mock('@/lib/hooks/use-items', () => ({ useItems: () => ({ data: undefined }) }))
vi.mock('@/lib/hooks/use-outfits', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/hooks/use-outfits')>()),
  useOutfit: (id?: string) => ({ data: id ? edited : undefined, isLoading: false, isError: false }),
}))
vi.mock('@/lib/hooks/use-features', () => ({ useAiUiEnabled: () => true }))
vi.mock('@/components/studio/canvas-panel', () => ({ CanvasPanel: () => null }))
vi.mock('@/components/plans/plan-day-sheet', () => ({ PlanDaySheet: () => null }))
vi.mock('@/components/shared/clone-to-lookbook-dialog', () => ({ CloneToLookbookDialog: () => null }))
vi.mock('@/components/shared/item-picker', () => ({
  ItemPicker: ({ onToggle }: { onToggle: (i: unknown) => void }) => (
    <button onClick={() => onToggle({ id: 'i1', type: 'shirt' })}>pick</button>
  ),
}))
vi.mock('@/components/shared/occasion-chips', () => ({
  OccasionChips: ({ onSelect }: { onSelect: (o: string) => void }) => (
    <button onClick={() => onSelect('office')}>office</button>
  ),
}))

const show = () =>
  render(
    <NextIntlClientProvider locale="en" messages={{ common, outfits }} onError={() => {}}>
      <StudioEditorPage />
    </NextIntlClientProvider>,
  )

// An empty name is no error: the AI names the look (Michael, 2027-01-02).
describe('studio without a name', () => {
  beforeEach(() => {
    create.mockReset().mockResolvedValue({ id: 'n1' })
    patch.mockReset().mockResolvedValue({ id: 'o1' })
    window.localStorage.clear()
  })

  it('saves a new look with an empty name', async () => {
    search = ''
    show()
    fireEvent.click(screen.getByText('pick'))
    fireEvent.click(screen.getByText('office'))
    fireEvent.click(screen.getByText(outfits.new.saveToLookbook))
    await waitFor(() => expect(create).toHaveBeenCalledTimes(1))
    expect(create.mock.calls[0][0]).toMatchObject({ items: ['i1'], occasion: 'office', name: undefined })
  })

  it('sends a cleared name and the new occasion when editing', async () => {
    search = 'edit=o1'
    show()
    fireEvent.change(await screen.findByDisplayValue('Old headline'), { target: { value: '' } })
    fireEvent.click(screen.getByText('office'))
    fireEvent.click(screen.getByText(outfits.new.saveChanges))
    await waitFor(() => expect(patch).toHaveBeenCalledTimes(1))
    expect(patch.mock.calls[0][0]).toEqual({
      id: 'o1',
      payload: { name: '', occasion: 'office', items: ['i1'] },
    })
  })
})

it('asks the list again only while the AI writes', () => {
  expect(summaryPollInterval([{ summary_writing: true } as Outfit])).toBeGreaterThan(0)
  expect(summaryPollInterval([{ summary_writing: false, summary_stale: true } as Outfit])).toBe(false)
  expect(summaryPollInterval(undefined)).toBe(false)
})
