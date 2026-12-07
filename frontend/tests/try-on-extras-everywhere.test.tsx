import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import TryOnPage from '@/app/dashboard/try-on/page'
import { splitTryable } from '@/lib/tryon-pieces'

vi.unmock('next-intl')

// "Include shoes and accessories" must work the same on every way into a try-on:
// the Try-On tab, "See it on me" on an outfit, and "Try again" (Michael, 2026-12-07).

const nav = vi.hoisted(() => ({ outfit: null as string | null, push: vi.fn() }))
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: nav.push }),
  useSearchParams: () => ({ get: (key: string) => (key === 'outfit' ? nav.outfit : null) }),
}))

const start = vi.hoisted(() => vi.fn())
const state = vi.hoisted(() => ({ tryOns: [] as Array<Record<string, unknown>> }))
vi.mock('@/lib/hooks/use-tryon', () => ({
  isRunning: () => false,
  useTryOnConfig: () => ({
    data: {
      enabled: true,
      daily_limit: 20,
      used_today: 0,
      profile_photo_url: '/me.jpg',
      profile_photo_category: 'full_body',
    },
    isLoading: false,
  }),
  useTryOns: () => ({ data: { items: state.tryOns, total: state.tryOns.length }, isLoading: false }),
  useStartTryOn: () => ({ mutateAsync: start, isPending: false }),
  useDeleteTryOnPhoto: () => ({ mutateAsync: vi.fn(), isPending: false }),
}))

const shirt = { id: 'shirt', type: 'shirt', name: 'Shirt', thumbnail_url: null }
const sneakers = { id: 'sneakers', type: 'sneakers', name: 'Sneakers', thumbnail_url: null }
vi.mock('@/lib/hooks/use-outfits', () => ({
  useOutfit: (id?: string) => ({
    data: id ? { id, items: [shirt, sneakers] } : undefined,
    isError: false,
  }),
}))
vi.mock('@/components/shared/item-picker', () => ({
  ItemPicker: ({ onToggle }: { onToggle: (item: unknown) => void }) => (
    <div>
      <button type="button" onClick={() => onToggle(shirt)}>pick shirt</button>
      <button type="button" onClick={() => onToggle(sneakers)}>pick sneakers</button>
    </div>
  ),
}))
vi.mock('@/components/tryon/tryon-details-dialog', () => ({
  TryOnStatusBadge: () => null,
  TryOnDetailsDialog: ({
    tryOn,
    onRetry,
  }: {
    tryOn: Record<string, unknown> | null
    onRetry?: (t: unknown) => void
  }) =>
    tryOn && onRetry ? (
      <button type="button" onClick={() => onRetry(tryOn)}>
        retry
      </button>
    ) : null,
}))

function messages(namespace: string) {
  return JSON.parse(
    readFileSync(resolve(__dirname, '..', 'messages', 'de', `${namespace}.json`), 'utf8'),
  )
}
const de = { tryon: messages('tryon'), errors: messages('errors'), outfits: messages('outfits') }

function renderPage() {
  return render(
    <NextIntlClientProvider locale="de" messages={de} onError={() => {}}>
      <TryOnPage />
    </NextIntlClientProvider>,
  )
}

function extrasSwitch() {
  return screen.getByTestId('include-extras')
}

beforeEach(() => {
  nav.outfit = null
  nav.push.mockReset()
  start.mockReset()
  start.mockResolvedValue({ id: 'new' })
  state.tryOns = []
})

describe('shoes and accessories switch on every try-on path', () => {
  it('Try-On tab: picked pieces show the switch and send it', async () => {
    renderPage()
    fireEvent.click(screen.getByText('pick shirt'))
    fireEvent.click(screen.getByText('pick sneakers'))
    expect(screen.getByText(de.tryon.pieces.skippedTag)).toBeInTheDocument()

    fireEvent.click(extrasSwitch())
    expect(screen.queryByText(de.tryon.pieces.skippedTag)).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: de.tryon.seeItOnMe }))

    await waitFor(() => expect(start).toHaveBeenCalled())
    expect(start.mock.calls[0][0]).toMatchObject({
      itemIds: ['shirt', 'sneakers'],
      includeExtras: true,
    })
    expect(start.mock.calls[0][0].category).toBeUndefined()
  })

  it('Try-On tab: a lone shoe needs the switch before it can start', () => {
    renderPage()
    fireEvent.click(screen.getByText('pick sneakers'))
    expect(screen.getByTestId('only-extras')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: de.tryon.generate })).toBeDisabled()

    fireEvent.click(extrasSwitch())
    expect(screen.queryByTestId('only-extras')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: de.tryon.generate })).toBeEnabled()
  })

  it('See it on me: the outfit uses the same switch', async () => {
    nav.outfit = 'o1'
    renderPage()
    expect(screen.getByText(de.tryon.pieces.skippedTag)).toBeInTheDocument()
    fireEvent.click(extrasSwitch())
    fireEvent.click(screen.getByRole('button', { name: de.tryon.seeItOnMe }))
    await waitFor(() => expect(start).toHaveBeenCalled())
    expect(start.mock.calls[0][0]).toMatchObject({ outfitId: 'o1', includeExtras: true })
  })

  it('Try again restores the pieces and the switch of the failed try-on', async () => {
    state.tryOns = [
      {
        id: 'failed',
        status: 'failed',
        outfit_id: null,
        include_extras: true,
        created_at: '2026-12-07T08:00:00Z',
        result_image_url: null,
        person_image_url: null,
        garments: [
          { item_id: 'shirt', type: 'shirt', name: 'Shirt', label: 'shirt', image_url: null },
          { item_id: 'sneakers', type: 'sneakers', name: 'Sneakers', label: 'sneakers', image_url: null },
        ],
        skipped: [],
      },
    ]
    renderPage()
    fireEvent.click(screen.getByText('Outfit (2 Teile)'))
    fireEvent.click(screen.getByText('retry'))
    expect(extrasSwitch()).toHaveAttribute('data-state', 'checked')
    fireEvent.click(screen.getByRole('button', { name: de.tryon.seeItOnMe }))
    await waitFor(() => expect(start).toHaveBeenCalled())
    expect(start.mock.calls[0][0]).toMatchObject({
      itemIds: ['shirt', 'sneakers'],
      includeExtras: true,
    })
  })

  it('Try again on an outfit keeps the switch setting', () => {
    state.tryOns = [
      {
        id: 'failed',
        status: 'failed',
        outfit_id: 'o1',
        include_extras: true,
        created_at: '2026-12-07T08:00:00Z',
        result_image_url: null,
        person_image_url: null,
        garments: [],
        skipped: [],
      },
    ]
    renderPage()
    fireEvent.click(screen.getByText(de.tryon.history.customGarment))
    fireEvent.click(screen.getByText('retry'))
    expect(nav.push).toHaveBeenCalledWith('/dashboard/try-on?outfit=o1')
    expect(extrasSwitch()).toHaveAttribute('data-state', 'checked')
  })
})

describe('splitTryable matches the server rule', () => {
  const p = (id: string, type: string) => ({ id, type })
  it('skips shoes and accessories unless included', () => {
    const pieces = [p('a', 'jeans'), p('b', 'boots'), p('c', 'watch'), p('d', 'tights')]
    expect(splitTryable(pieces, false).skipped.map((x) => x.id)).toEqual(['b', 'c', 'd'])
    expect(splitTryable(pieces, true).skipped).toEqual([])
  })
  it('drops extras before clothing past ten pieces', () => {
    const clothing = ['jeans', 'shirt', 'cardigan', 'jacket'].map((t) => p(t, t))
    const extras = ['watch', 'bag', 'hat', 'scarf', 'belt', 'accessories', 'sneakers', 'socks'].map(
      (t) => p(t, t),
    )
    const { wearable, skipped } = splitTryable([...extras, ...clothing], true)
    expect(wearable).toHaveLength(10)
    expect(skipped.map((x) => x.id)).toEqual(['sneakers', 'socks'])
  })
})
