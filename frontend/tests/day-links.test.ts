import { describe, expect, it } from 'vitest'
import { dayParam, dayReturnHref, safeBackPath, suggestHrefForDay } from '@/lib/day-links'

describe('day links', () => {
  it('only return to pages inside the app', () => {
    expect(safeBackPath('/dashboard/calendar')).toBe('/dashboard/calendar')
    expect(safeBackPath('https://evil.example')).toBeNull()
    expect(safeBackPath('//evil.example')).toBeNull()
    expect(safeBackPath('/dashboardx')).toBeNull()
    expect(suggestHrefForDay('2026-12-10', { back: 'https://evil.example' })).toBe(
      '/dashboard/suggest?day=2026-12-10',
    )
  })

  it('return to the filled day, moving the shown month with it', () => {
    expect(dayReturnHref('/dashboard/calendar', '2027-01-03')).toBe('/dashboard/calendar?day=2027-01-03')
    expect(dayReturnHref('/dashboard/outfits?view=calendar&month=2026-12', '2027-01-03')).toBe(
      '/dashboard/outfits?view=calendar&month=2027-01&day=2027-01-03',
    )
    expect(dayReturnHref('/dashboard', '2026-12-08')).toBe('/dashboard?day=2026-12-08')
    expect(dayReturnHref(null, '2026-12-08')).toBeNull()
  })

  it('read a day from the URL', () => {
    expect(dayParam('2026-12-08')).toBe('2026-12-08')
    expect(dayParam('tomorrow')).toBeNull()
    expect(dayParam(null)).toBeNull()
  })
})
