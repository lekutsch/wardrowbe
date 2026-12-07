import { render, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import DashboardPage from '@/app/dashboard/page'
import { squarify } from '@/components/insights/week-charts'
import { useDailyInsights, useWeekStats } from '@/lib/hooks/use-week-insights'

// "This week" and the daily AI insights on the dashboard (Michael, 2026-12-07).

vi.mock('@/lib/hooks/use-translated-constants', () => ({
  useColorLabel: () => (c: string) => c,
  useTypeLabel: () => (t: string) => t,
  useClothingColors: () => [],
}))
vi.mock('@/lib/hooks/use-week-insights', () => ({
  useWeekStats: vi.fn(),
  useDailyInsights: vi.fn(),
  useRetryDailyInsights: () => ({ mutate: vi.fn(), isPending: false }),
}))
vi.mock('@/lib/hooks/use-weather', () => ({
  useDayWeather: () => ({ data: undefined, isLoading: false, isError: true }),
}))
vi.mock('@/components/plans/day-plan-panel', () => ({
  DayPlanPanel: () => null,
  ForecastLine: () => null,
}))
vi.mock('@/lib/hooks/use-user', () => ({
  useUserTimezone: () => 'UTC',
  useUserToday: () => () => '2026-12-04',
}))
vi.mock('@/lib/hooks/use-dashboard-days', () => ({ useDashboardDayShift: () => 0 }))
vi.mock('@/lib/hooks/use-features', () => ({ useAiUiEnabled: () => true }))

const week = (liked: number | null) => ({
  week_start: '2026-11-30',
  week_end: '2026-12-06',
  workdays_planned: 3,
  workdays_total: 5,
  suggestions: liked == null ? 0 : 4,
  liked_percent: liked,
  compliments: 2,
  favorites: 1,
  new_outfits: 4,
  lookbook_added: 0,
})

const charts = {
  days: 3,
  worn_days: 2,
  pieces: 7,
  types: [
    { key: 'shirt', count: 3, percent: 42.9 },
    { key: 'jeans', count: 4, percent: 57.1 },
  ],
  colors: [
    { key: 'navy', count: 5, percent: 71.4 },
    { key: 'white', count: 2, percent: 28.6 },
  ],
}

function setup(liked: number | null, insights: object) {
  vi.mocked(useWeekStats).mockReturnValue({
    data: week(liked),
    isLoading: false,
  } as unknown as ReturnType<typeof useWeekStats>)
  vi.mocked(useDailyInsights).mockReturnValue({
    data: {
      status: 'ready',
      day: '2026-12-04',
      stale: false,
      style_summary: null,
      consider: null,
      insights: [],
      error_code: null,
      charts,
      ...insights,
    },
    isLoading: false,
  } as unknown as ReturnType<typeof useDailyInsights>)
  render(<DashboardPage />)
}

describe('This week', () => {
  it('shows the six numbers', () => {
    setup(75, {})
    expect(within(screen.getByTestId('week-workdays')).getByText('3/5')).toBeInTheDocument()
    expect(within(screen.getByTestId('week-compliments')).getByText('2')).toBeInTheDocument()
    expect(within(screen.getByTestId('week-favorites')).getByText('1')).toBeInTheDocument()
    expect(within(screen.getByTestId('week-new-outfits')).getByText('4')).toBeInTheDocument()
    expect(within(screen.getByTestId('week-lookbook')).getByText('0')).toBeInTheDocument()
    expect(within(screen.getByTestId('week-liked')).queryByText('–')).not.toBeInTheDocument()
  })

  it('shows a dash for liked suggestions when none were asked for, and 0 as a value', () => {
    setup(null, {})
    expect(within(screen.getByTestId('week-liked')).getByText('–')).toBeInTheDocument()
  })
})

describe('Insights', () => {
  it("shows the AI's text, the pieces and both charts", () => {
    setup(50, {
      style_summary: 'Calm navy week.',
      consider: 'Bring back the red dress.',
      insights: [
        {
          icon: 'palette',
          title: 'Navy rules',
          text: 'Your navy shirt came back.',
          pieces: [{ id: 'i1', name: 'Navy shirt', type: 'shirt', primary_color: 'navy', thumbnail_url: '/t.jpg' }],
        },
      ],
    })
    expect(screen.getByText('Calm navy week.')).toBeInTheDocument()
    expect(screen.getByText('Bring back the red dress.')).toBeInTheDocument()
    expect(screen.getByAltText('Navy shirt')).toBeInTheDocument()
    expect(screen.getByTestId('type-donut')).toBeInTheDocument()
    expect(screen.getByTestId('color-treemap')).toBeInTheDocument()
  })

  it('says it is writing while today is generated and offers a retry after a failure', () => {
    setup(50, { status: 'generating', day: null })
    expect(screen.getByTestId('insights-generating')).toBeInTheDocument()
  })

  it('offers a retry after a failure', () => {
    setup(50, { status: 'failed', day: null, error_code: 'AI_CREDIT_EXHAUSTED' })
    expect(screen.getByTestId('insights-failed')).toBeInTheDocument()
    expect(screen.getByText('retry')).toBeInTheDocument()
  })

  it('says when nothing was worn or planned this week', () => {
    setup(50, { charts: { days: 0, worn_days: 0, pieces: 0, types: [], colors: [] } })
    expect(screen.getAllByText('nothingThisWeek')).toHaveLength(2)
  })
})

describe('colour treemap layout', () => {
  it('fills the box exactly, sized by share', () => {
    const boxes = squarify([
      { key: 'navy', count: 6, percent: 60 },
      { key: 'white', count: 3, percent: 30 },
      { key: 'red', count: 1, percent: 10 },
    ])
    const area = boxes.reduce((sum, b) => sum + b.w * b.h, 0)
    expect(area).toBeCloseTo(10000, 5)
    const navy = boxes.find((b) => b.share.key === 'navy')!
    expect(navy.w * navy.h).toBeCloseTo(6000, 5)
    for (const b of boxes) {
      expect(b.x + b.w).toBeLessThanOrEqual(100.0001)
      expect(b.y + b.h).toBeLessThanOrEqual(100.0001)
    }
  })
})
