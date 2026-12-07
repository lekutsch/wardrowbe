import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useDashboardDayShift } from '@/lib/hooks/use-dashboard-days'

afterEach(() => {
  vi.useRealTimers()
})

describe('dashboard days (Michael, 2026-12-07)', () => {
  it('shows today and tomorrow before 11:00 on the device', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date(2026, 11, 7, 10, 59))
    const { result } = renderHook(() => useDashboardDayShift())
    expect(result.current).toBe(0)
  })

  it('moves on to tomorrow and the day after at 11:00, also on an open page', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date(2026, 11, 7, 10, 59, 30))
    const { result } = renderHook(() => useDashboardDayShift())
    expect(result.current).toBe(0)
    act(() => {
      vi.advanceTimersByTime(60_000)
    })
    expect(result.current).toBe(1)
  })
})
