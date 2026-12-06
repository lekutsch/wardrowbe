import { act, renderHook } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { ApiError, api } from '@/lib/api'
import { useDayConflict } from '@/components/plans/day-taken'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  api: { get: vi.fn() },
}))

// Every way to put an outfit on a day (plan, log, "worn" feedback) shares this: a taken day
// turns into the Cancel / Replace question with what is on that day; other errors do not.
describe('useDayConflict', () => {
  it('asks about a taken day with what is there', async () => {
    const day = { day: '2026-12-08', plan: null, worn: [{ id: 'o1' }] }
    vi.mocked(api.get).mockResolvedValue(day)
    const { result } = renderHook(() => useDayConflict())
    const taken = new ApiError('taken', 409, { error_code: 'PLAN_DAY_TAKEN' })
    let shown = false
    await act(async () => {
      shown = await result.current.catchTaken(taken, '2026-12-08')
    })
    expect(shown).toBe(true)
    expect(api.get).toHaveBeenCalledWith('/plans/day/2026-12-08')
    expect(result.current.conflict).toEqual({ day: '2026-12-08', outfits: day })
    act(() => result.current.clear())
    expect(result.current.conflict).toBeNull()
  })

  it('leaves other errors to the caller', async () => {
    const { result } = renderHook(() => useDayConflict())
    const other = new ApiError('nope', 400, { error_code: 'WEAR_DATE_IN_FUTURE' })
    let shown = true
    await act(async () => {
      shown = await result.current.catchTaken(other, '2026-12-08')
    })
    expect(shown).toBe(false)
    expect(result.current.conflict).toBeNull()
  })
})
