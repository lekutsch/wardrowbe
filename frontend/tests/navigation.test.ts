import { describe, expect, it } from 'vitest'
import {
  FAMILY_ENABLED,
  HISTORY_ENABLED,
  SCHEDULED_SUGGESTIONS_ENABLED,
  bottomNavigation,
  isHiddenRoute,
  mainNavigation,
  secondaryNavigation,
} from '@/lib/navigation'

const hrefs = (entries: { href: string }[]) => entries.map((e) => e.href)

describe('menus', () => {
  it('family and its feed are switched off, not removed', () => {
    expect(FAMILY_ENABLED).toBe(false)
    for (const list of [mainNavigation(true), secondaryNavigation(true), bottomNavigation(true)]) {
      expect(hrefs(list).filter((h) => h.includes('family'))).toEqual([])
    }
    expect(isHiddenRoute('/dashboard/family', true)).toBe(true)
    expect(isHiddenRoute('/dashboard/family/feed', true)).toBe(true)
    expect(isHiddenRoute('/invite', true)).toBe(true)
  })

  it('the calendar is in the side menu and the bottom bar', () => {
    expect(hrefs(mainNavigation(true))).toContain('/dashboard/calendar')
    expect(hrefs(bottomNavigation(true))).toContain('/dashboard/calendar')
    expect(isHiddenRoute('/dashboard/calendar', false)).toBe(false)
  })

  it('the bottom bar keeps to six tabs, settings stays in the menu', () => {
    expect(bottomNavigation(true).length).toBeLessThanOrEqual(6)
    expect(hrefs(secondaryNavigation(true))).toContain('/dashboard/settings')
  })

  it('AI pages still follow the AI switch', () => {
    expect(hrefs(bottomNavigation(false))).not.toContain('/dashboard/suggest')
    expect(isHiddenRoute('/dashboard/suggest', false)).toBe(true)
    expect(isHiddenRoute('/dashboard/suggest', true)).toBe(false)
  })

  it('schedules and notifications are switched off with the scheduled suggestions', () => {
    expect(SCHEDULED_SUGGESTIONS_ENABLED).toBe(false)
    for (const list of [mainNavigation(true), secondaryNavigation(true), bottomNavigation(true)]) {
      expect(hrefs(list)).not.toContain('/dashboard/notifications')
    }
    expect(isHiddenRoute('/dashboard/notifications', true)).toBe(true)
  })

  it('bottom bar and menu start in the same order (Michael, 2026-12-07)', () => {
    const start = [
      '/dashboard',
      '/dashboard/calendar',
      '/dashboard/suggest',
      '/dashboard/try-on',
      '/dashboard/outfits',
      '/dashboard/wardrobe',
    ]
    expect(hrefs(bottomNavigation(true))).toEqual(start)
    expect(hrefs(mainNavigation(true)).slice(0, 6)).toEqual(start)
    expect(hrefs(bottomNavigation(true))).not.toContain('/dashboard/settings')
  })

  it('the history page is switched off; the calendar takes its place', () => {
    expect(HISTORY_ENABLED).toBe(false)
    for (const list of [mainNavigation(true), secondaryNavigation(true), bottomNavigation(true)]) {
      expect(hrefs(list)).not.toContain('/dashboard/history')
    }
    expect(isHiddenRoute('/dashboard/history', true)).toBe(true)
  })
})
