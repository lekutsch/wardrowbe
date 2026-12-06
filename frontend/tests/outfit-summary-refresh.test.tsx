import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api'
import { useOutfitSummaryRefresh } from '@/components/outfits/outfit-summary-refresh'

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  api: { post: vi.fn() },
}))

function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider>
}

// After pieces of an AI outfit were swapped, the outfit page asks the AI once to rewrite its
// text; a fresh outfit is never sent, and a failure can be retried by hand.
describe('useOutfitSummaryRefresh', () => {
  it('asks once for a stale outfit, not again on re-render', async () => {
    vi.mocked(api.post).mockResolvedValue({ id: 'o1', summary_stale: false })
    const { result, rerender } = renderHook(
      ({ stale }) => useOutfitSummaryRefresh('o1', stale),
      { wrapper, initialProps: { stale: true } },
    )
    await waitFor(() => expect(result.current.refreshing).toBe(false))
    rerender({ stale: true })
    expect(api.post).toHaveBeenCalledTimes(1)
    expect(api.post).toHaveBeenCalledWith('/outfits/o1/refresh-summary')
  })

  it('leaves a fresh outfit alone', () => {
    vi.mocked(api.post).mockClear()
    renderHook(() => useOutfitSummaryRefresh('o2', false), { wrapper })
    expect(api.post).not.toHaveBeenCalled()
  })

  it('keeps the error and retries on request', async () => {
    vi.mocked(api.post).mockReset()
    vi.mocked(api.post).mockRejectedValueOnce(new Error('AI down'))
    const { result } = renderHook(() => useOutfitSummaryRefresh('o3', true), { wrapper })
    await waitFor(() => expect(result.current.error).toBeTruthy())
    vi.mocked(api.post).mockResolvedValue({ id: 'o3', summary_stale: false })
    act(() => {
      result.current.retry()
    })
    await waitFor(() => expect(api.post).toHaveBeenCalledTimes(2))
  })
})
