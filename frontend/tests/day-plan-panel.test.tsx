import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { DayPlanPanel } from '@/components/plans/day-plan-panel'
import { ApiError, api } from '@/lib/api'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn(), delete: vi.fn() },
}))
vi.mock('next/image', () => ({ default: () => null }))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/hooks/use-user', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/hooks/use-user')>()),
  useUserToday: () => () => TODAY,
}))
vi.mock('@/lib/hooks/use-features', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/hooks/use-features')>()),
  useAiUiEnabled: () => true,
}))

const TODAY = '2026-12-06'
const LOOK = { id: 'look1', name: 'Office', occasion: 'work', items: [{ id: 'i1', type: 'shirt' }] }

let days: Record<string, unknown> = {}

function day(d: string, extra: Record<string, unknown> = {}) {
  return { day: d, plan: null, worn: [], ...extra }
}

beforeEach(() => {
  vi.clearAllMocks()
  days = {}
  vi.mocked(api.get).mockImplementation(async (path: string) => {
    if (path.startsWith('/plans/day/')) return days[path.slice('/plans/day/'.length)] ?? day(path.slice(11))
    if (path === '/outfits') return { outfits: [LOOK], total: 1, page: 1, page_size: 100, has_more: false }
    if (path === '/items') return { items: [{ id: 'i1', type: 'shirt', name: 'Shirt', image_path: 'x' }, { id: 'i2', type: 'pants', name: 'Pants', image_path: 'x' }], total: 2, page: 1, page_size: 40, has_more: false }
    return {}
  })
  vi.mocked(api.post).mockResolvedValue({})
  vi.mocked(api.delete).mockResolvedValue(undefined)
})

function renderPanel(d: string, back?: string, complimentable = false, large = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  return render(<DayPlanPanel day={d} back={back} complimentable={complimentable} large={large} />, { wrapper })
}

describe('a coming day offers every way to plan it', () => {
  it('AI suggestion, Lookbook and own selection, each for that day', async () => {
    renderPanel('2026-12-10')
    const ways = await screen.findByTestId('day-fill-ways')
    expect(within(ways).getByRole('link', { name: /actions.suggest/ })).toHaveAttribute(
      'href',
      '/dashboard/suggest?day=2026-12-10',
    )
    expect(within(ways).getByRole('link', { name: /actions.ownSelection/ })).toHaveAttribute(
      'href',
      '/dashboard/outfits/new?day=2026-12-10',
    )
    expect(within(ways).getByRole('button', { name: /actions.fromLookbook/ })).toBeInTheDocument()
  })

  it('a Lookbook look is planned for the day', async () => {
    renderPanel('2026-12-10')
    fireEvent.click(await screen.findByRole('button', { name: /actions.fromLookbook/ }))
    fireEvent.click(await screen.findByRole('button', { name: /Office/ }))
    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith('/plans', {
        outfit_id: 'look1',
        day: '2026-12-10',
        replace: false,
      }),
    )
  })
})

describe('a day that is over is filled in as worn', () => {
  it('offers the Lookbook and own selection, no AI suggestion', async () => {
    renderPanel('2026-12-01')
    const ways = await screen.findByTestId('day-fill-ways')
    expect(within(ways).queryByRole('link', { name: /actions.suggest/ })).toBeNull()
    expect(within(ways).queryByRole('link')).toBeNull()
    expect(within(ways).getByRole('button', { name: /actions.ownSelection/ })).toBeInTheDocument()
  })

  it('a Lookbook look is worn on that day, and a taken day asks before replacing', async () => {
    days['2026-12-01'] = day('2026-12-01')
    vi.mocked(api.post)
      .mockRejectedValueOnce(new ApiError('taken', 409, { error_code: 'PLAN_DAY_TAKEN' }))
      .mockResolvedValueOnce({})
    renderPanel('2026-12-01')
    fireEvent.click(await screen.findByRole('button', { name: /actions.fromLookbook/ }))
    fireEvent.click(await screen.findByRole('button', { name: /Office/ }))
    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith('/outfits/look1/wear-today', {
        scheduled_for: '2026-12-01',
        replace: false,
      }),
    )
    fireEvent.click(await screen.findByRole('button', { name: 'taken.replace' }))
    await waitFor(() =>
      expect(api.post).toHaveBeenLastCalledWith('/outfits/look1/wear-today', {
        scheduled_for: '2026-12-01',
        replace: true,
      }),
    )
  })

  it('own selection saves the picked pieces for that day', async () => {
    renderPanel('2026-12-01')
    fireEvent.click(await screen.findByRole('button', { name: /actions.ownSelection/ }))
    fireEvent.click(await screen.findByText('Shirt'))
    fireEvent.click(screen.getByRole('button', { name: 'pieces.save' }))
    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith('/wear-check/log', {
        worn_on: '2026-12-01',
        items: ['i1'],
        replace: false,
      }),
    )
  })
})

describe('a worn day can be swapped or emptied', () => {
  beforeEach(() => {
    days['2026-12-01'] = day('2026-12-01', { worn: [{ ...LOOK, id: 'w1' }] })
  })

  it('swap offers the same ways as an empty day', async () => {
    renderPanel('2026-12-01')
    fireEvent.click(await screen.findByRole('button', { name: /actions.swap/ }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByRole('button', { name: /actions.fromLookbook/ })).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: /actions.ownSelection/ })).toBeInTheDocument()
  })

  it('emptying asks first, then takes the day back', async () => {
    renderPanel('2026-12-01')
    fireEvent.click(await screen.findByRole('button', { name: /actions.remove/ }))
    expect(api.delete).not.toHaveBeenCalled()
    fireEvent.click(await screen.findByRole('button', { name: /emptyDay.confirm/ }))
    await waitFor(() => expect(api.delete).toHaveBeenCalledWith('/plans/day/2026-12-01/worn'))
  })
})

describe('a planned day', () => {
  it('can move, swap through every way, or be removed', async () => {
    days['2026-12-10'] = day('2026-12-10', { plan: { id: 'p1', day: '2026-12-10', outfit: LOOK } })
    renderPanel('2026-12-10')
    expect(await screen.findByRole('button', { name: /actions.move/ })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /actions.swap/ }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: /actions.fromLookbook/ }))
    fireEvent.click(await screen.findByRole('button', { name: /Office/ }))
    await waitFor(() => expect(api.patch).toHaveBeenCalledWith('/plans/p1', { outfit_id: 'look1' }))
  })
})

describe('the AI suggestion and the studio lead back to the day', () => {
  it('carry the page to return to', async () => {
    renderPanel('2026-12-10', '/dashboard/calendar')
    const ways = await screen.findByTestId('day-fill-ways')
    expect(within(ways).getByRole('link', { name: /actions.suggest/ })).toHaveAttribute(
      'href',
      '/dashboard/suggest?day=2026-12-10&back=%2Fdashboard%2Fcalendar',
    )
    expect(within(ways).getByRole('link', { name: /actions.ownSelection/ })).toHaveAttribute(
      'href',
      '/dashboard/outfits/new?day=2026-12-10&back=%2Fdashboard%2Fcalendar',
    )
  })

  it('swapping a planned day through them replaces it without asking again', async () => {
    days['2026-12-10'] = day('2026-12-10', { plan: { id: 'p1', day: '2026-12-10', outfit: LOOK } })
    renderPanel('2026-12-10', '/dashboard/calendar')
    fireEvent.click(await screen.findByRole('button', { name: /actions.swap/ }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByRole('link', { name: /actions.suggest/ })).toHaveAttribute(
      'href',
      '/dashboard/suggest?day=2026-12-10&back=%2Fdashboard%2Fcalendar&swap=1',
    )
    expect(within(dialog).getByRole('link', { name: /actions.ownSelection/ })).toHaveAttribute(
      'href',
      '/dashboard/outfits/new?day=2026-12-10&back=%2Fdashboard%2Fcalendar&swap=1',
    )
  })
})

describe('swapping a worn day replaces it at once, whichever way', () => {
  beforeEach(() => {
    days['2026-12-01'] = day('2026-12-01', { worn: [{ ...LOOK, id: 'w1' }] })
  })

  it('a Lookbook look', async () => {
    renderPanel('2026-12-01')
    fireEvent.click(await screen.findByRole('button', { name: /actions.swap/ }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: /actions.fromLookbook/ }))
    fireEvent.click(await screen.findByRole('button', { name: /Office/ }))
    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith('/outfits/look1/wear-today', {
        scheduled_for: '2026-12-01',
        replace: true,
      }),
    )
  })

  it('picked pieces', async () => {
    renderPanel('2026-12-01')
    fireEvent.click(await screen.findByRole('button', { name: /actions.swap/ }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: /actions.ownSelection/ }))
    fireEvent.click(await screen.findByText('Shirt'))
    fireEvent.click(screen.getByRole('button', { name: 'pieces.save' }))
    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith('/wear-check/log', {
        worn_on: '2026-12-01',
        items: ['i1'],
        replace: true,
      }),
    )
  })
})

describe('the pieces of a worn day can be changed one by one', () => {
  it('starts from what the day holds and replaces it with the new pieces', async () => {
    days['2026-12-01'] = day('2026-12-01', { worn: [{ ...LOOK, id: 'w1' }] })
    renderPanel('2026-12-01')
    fireEvent.click(await screen.findByRole('button', { name: /actions.editPieces/ }))
    fireEvent.click(await screen.findByText('Pants'))
    fireEvent.click(screen.getByRole('button', { name: 'pieces.save' }))
    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith('/wear-check/log', {
        worn_on: '2026-12-01',
        items: ['i1', 'i2'],
        replace: true,
        occasion: 'work',
        keep_reaction: true,
      }),
    )
  })
})

describe('thumbs up on a day that has come (Michael, 2026-12-07)', () => {
  it('a worn day: the toggle is sent as the answer for the day', async () => {
    days['2026-12-01'] = day('2026-12-01', {
      worn: [{ ...LOOK, id: 'w1' }],
      reaction: { liked: true },
    })
    vi.mocked(api.put).mockResolvedValue({ liked: false })
    renderPanel('2026-12-01')
    const bar = await screen.findByTestId('day-reaction')
    const like = within(bar).getByRole('button', { name: /reaction.like/ })
    expect(like).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(like)
    await waitFor(() =>
      expect(api.put).toHaveBeenCalledWith('/plans/day/2026-12-01/reaction', { liked: false }),
    )
  })

  it("today's plan can be answered, a day ahead cannot", async () => {
    days[TODAY] = day(TODAY, { plan: { id: 'p1', day: TODAY, outfit: LOOK } })
    days['2026-12-10'] = day('2026-12-10', { plan: { id: 'p2', day: '2026-12-10', outfit: LOOK } })
    const { unmount } = renderPanel(TODAY)
    expect(await screen.findByTestId('day-reaction')).toBeInTheDocument()
    unmount()
    renderPanel('2026-12-10')
    await screen.findByRole('button', { name: /actions.move/ })
    expect(screen.queryByTestId('day-reaction')).toBeNull()
  })
})

describe("compliments: only today's outfit on the dashboard (Michael, 2026-12-07)", () => {
  const TWO = { ...LOOK, items: [{ id: 'i1', type: 'shirt', name: 'Shirt' }, { id: 'i2', type: 'pants', name: 'Pants' }] }

  it('the calendar and other days have no compliment button', async () => {
    days[TODAY] = day(TODAY, { plan: { id: 'p1', day: TODAY, outfit: TWO } })
    days['2026-12-01'] = day('2026-12-01', { worn: [{ ...TWO, id: 'w1' }] })
    const { unmount } = renderPanel(TODAY)
    await screen.findByTestId('day-reaction')
    expect(screen.queryByTestId('compliment-button')).toBeNull()
    unmount()
    renderPanel('2026-12-01', undefined, true)
    await screen.findByTestId('day-reaction')
    expect(screen.queryByTestId('compliment-button')).toBeNull()
  })

  it('entire outfit: one tap counts every piece', async () => {
    days[TODAY] = day(TODAY, { plan: { id: 'p1', day: TODAY, outfit: TWO }, compliments: 1 })
    vi.mocked(api.post).mockResolvedValue({ compliments: 2 })
    renderPanel(TODAY, undefined, true)
    const button = await screen.findByTestId('compliment-button')
    expect(within(button).getByTestId('compliment-count')).toBeInTheDocument()
    fireEvent.click(button)
    fireEvent.click(await screen.findByRole('button', { name: /compliment.wholeOutfit/ }))
    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith(`/plans/day/${TODAY}/compliments`, {}),
    )
  })

  it('individual piece: lists the pieces and counts only the chosen one', async () => {
    days[TODAY] = day(TODAY, { worn: [{ ...TWO, id: 'w1' }] })
    vi.mocked(api.post).mockResolvedValue({ compliments: 1 })
    renderPanel(TODAY, undefined, true)
    fireEvent.click(await screen.findByTestId('compliment-button'))
    fireEvent.click(await screen.findByRole('button', { name: /compliment.piece/ }))
    const list = await screen.findByTestId('compliment-pieces')
    expect(within(list).getByText('Shirt')).toBeInTheDocument()
    fireEvent.click(within(list).getByText('Pants'))
    await waitFor(() =>
      expect(api.post).toHaveBeenCalledWith(`/plans/day/${TODAY}/compliments`, { item_id: 'i2' }),
    )
  })
})

describe("today's dashboard card shows big photos (Michael, 2026-12-07)", () => {
  const PICTURED = {
    ...LOOK,
    items: [
      { id: 'i1', type: 'shirt', name: 'Shirt', thumbnail_url: '/a.png' },
      { id: 'i2', type: 'pants', name: 'Pants', thumbnail_url: '/b.png' },
    ],
  }

  it('every piece as its own photo, with the name and buttons beside them', async () => {
    days[TODAY] = day(TODAY, { plan: { id: 'p1', day: TODAY, outfit: PICTURED } })
    renderPanel(TODAY, undefined, true, true)
    const gallery = await screen.findByTestId('piece-gallery')
    expect(within(gallery).getAllByRole('img')).toHaveLength(2)
    const side = screen.getByTestId('day-side')
    expect(within(side).getByText('Office')).toBeInTheDocument()
    expect(within(side).getByTestId('compliment-button')).toBeInTheDocument()
    expect(within(side).getByRole('button', { name: /actions.swap/ })).toBeInTheDocument()
  })

  it('other cards keep the small photo stack', async () => {
    days[TODAY] = day(TODAY, { plan: { id: 'p1', day: TODAY, outfit: PICTURED } })
    renderPanel(TODAY)
    await screen.findByText('Office')
    expect(screen.queryByTestId('piece-gallery')).toBeNull()
  })
})
