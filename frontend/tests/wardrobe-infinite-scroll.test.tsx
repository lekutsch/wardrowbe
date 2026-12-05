import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import WardrobePage from '@/app/dashboard/wardrobe/page'
import { api } from '@/lib/api'

const nav = vi.hoisted(() => ({ replace: vi.fn() }))

vi.mock('@/components/next-piece-banner', () => ({ NextPieceBanner: () => null }))
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: nav.replace, prefetch: vi.fn(), back: vi.fn() }),
  usePathname: () => '/dashboard/wardrobe',
  useSearchParams: () => new URLSearchParams('page=3&pageSize=50'),
}))
vi.mock('@/lib/api', () => ({
  api: { get: vi.fn(), post: vi.fn() },
  setAccessToken: vi.fn(),
}))

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  })
  client.setQueryData(['user-profile'], { timezone: 'UTC' })
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

function item(n: number) {
  return { id: `item-${n}`, name: `Item ${n}`, type: 'shirt', status: 'ready', tags: {}, colors: [] }
}

const requestedPages: string[] = []

function mockTwoPages() {
  vi.mocked(api.get).mockImplementation(async (path, options) => {
    if (path === '/items') {
      const params = (options as { params: Record<string, string> }).params
      requestedPages.push(params.page)
      const page = Number(params.page)
      return {
        items: [item(page * 10 + 1), item(page * 10 + 2)],
        total: 4,
        page,
        page_size: Number(params.page_size),
        has_more: page < 2,
      }
    }
    return path === '/items/types' ? [] : {}
  })
}

afterEach(() => {
  vi.mocked(api.get).mockReset()
  requestedPages.length = 0
  nav.replace.mockReset()
})

describe('wardrobe infinite scroll', () => {
  it('starts at the first page and drops the old page params from the URL', async () => {
    mockTwoPages()
    render(<WardrobePage />, { wrapper })

    await screen.findAllByText('Item 11')
    expect(requestedPages).toEqual(['1'])
    await waitFor(() => expect(nav.replace).toHaveBeenCalledWith('/dashboard/wardrobe', { scroll: false }))
  })

  it('appends the next page when the end of the grid comes into view', async () => {
    mockTwoPages()
    render(<WardrobePage />, { wrapper })
    await screen.findAllByText('Item 11')
    const sentinel = await screen.findByTestId('wardrobe-load-more')

    const observer = vi.mocked(IntersectionObserver)
    const call = observer.mock.calls.findLast(() => true)!
    const callback = call[0] as IntersectionObserverCallback
    act(() => {
      callback([{ isIntersecting: true, target: sentinel } as unknown as IntersectionObserverEntry], {} as IntersectionObserver)
    })

    await screen.findAllByText('Item 21')
    expect(screen.getAllByText('Item 11').length).toBeGreaterThan(0)
    expect(requestedPages).toContain('2')
    await waitFor(() => expect(screen.queryByTestId('wardrobe-load-more')).not.toBeInTheDocument())
  })

  it('keeps a load-more button as a fallback', async () => {
    mockTwoPages()
    render(<WardrobePage />, { wrapper })
    await screen.findAllByText('Item 11')

    fireEvent.click(await screen.findByRole('button', { name: 'loadMore' }))

    await screen.findAllByText('Item 22')
  })
})
