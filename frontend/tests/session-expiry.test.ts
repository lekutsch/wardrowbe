import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { signOut } from 'next-auth/react'
import { toast } from 'sonner'
import type { QueryClient } from '@tanstack/react-query'
import { createQueryClient } from '@/lib/query-client'
import { ApiError, api, getAccessToken, setAccessToken } from '@/lib/api'
import { loginUrlFor, redirectToLogin, resetSessionExpiryForTests } from '@/lib/session-expiry'

vi.mock('sonner', () => ({ toast: { error: vi.fn() } }))

const describeError = () => 'translated'
const TOKEN = 'current-token'

const unauthorized = (sentToken: string | null) =>
  new ApiError('Not authenticated', 401, { error_code: 'NOT_AUTHENTICATED' }, sentToken)

function failQuery(client: QueryClient, error: Error, key: string, meta?: Record<string, unknown>) {
  return client
    .fetchQuery({ queryKey: [key], queryFn: () => Promise.reject(error), retry: false, meta })
    .catch(() => undefined)
}

function failMutation(client: QueryClient, error: Error, meta?: Record<string, unknown>) {
  return client
    .getMutationCache()
    .build(client, { mutationFn: () => Promise.reject(error), meta })
    .execute(undefined)
    .catch(() => undefined)
}

function goTo(path: string) {
  window.history.replaceState(null, '', path)
}

describe('sign-in redirect on 401', () => {
  beforeEach(() => {
    resetSessionExpiryForTests()
    vi.mocked(signOut).mockReset()
    vi.mocked(signOut).mockResolvedValue(undefined as never)
    vi.mocked(toast.error).mockClear()
    setAccessToken(TOKEN)
    goTo('/dashboard/wardrobe?type=shirt')
  })

  afterEach(() => {
    setAccessToken(null)
    goTo('/')
  })

  it('ends the session and returns to the current page after sign-in', async () => {
    await failQuery(createQueryClient(describeError), unauthorized(TOKEN), 'items')

    expect(signOut).toHaveBeenCalledWith({
      callbackUrl: '/login?callbackUrl=%2Fdashboard%2Fwardrobe%3Ftype%3Dshirt',
    })
    expect(getAccessToken()).toBeNull()
    expect(toast.error).not.toHaveBeenCalled()
  })

  it('redirects once when many queries and mutations fail together', async () => {
    const client = createQueryClient(describeError)

    await Promise.all([
      failQuery(client, unauthorized(TOKEN), 'a'),
      failQuery(client, unauthorized(TOKEN), 'b'),
      failMutation(client, unauthorized(TOKEN)),
    ])
    setAccessToken(TOKEN)
    await failQuery(client, unauthorized(TOKEN), 'c')

    expect(signOut).toHaveBeenCalledTimes(1)
  })

  it.each([
    ['a query', (client: QueryClient) => failQuery(client, unauthorized(TOKEN), 'own', { toastsOwnErrors: true })],
    ['a mutation', (client: QueryClient) => failMutation(client, unauthorized(TOKEN), { toastsOwnErrors: true })],
  ])('also redirects for %s that shows its own errors', async (_name, fail) => {
    await fail(createQueryClient(describeError))

    expect(signOut).toHaveBeenCalledTimes(1)
  })

  it.each([
    ['without a token (sent before the session loaded)', null],
    ['with a token renewed since', 'previous-token'],
  ])('ignores a 401 to a request sent %s', async (_name, sentToken) => {
    await failQuery(createQueryClient(describeError), unauthorized(sentToken), 'x')

    expect(signOut).not.toHaveBeenCalled()
    expect(toast.error).not.toHaveBeenCalled()
  })

  it('does not redirect on 403 ACCOUNT_INACTIVE', async () => {
    const forbidden = new ApiError('inactive', 403, { error_code: 'ACCOUNT_INACTIVE' }, TOKEN)

    await failQuery(createQueryClient(describeError), forbidden, 'x')

    expect(signOut).not.toHaveBeenCalled()
    expect(toast.error).toHaveBeenCalledWith('translated')
  })

  it('does not redirect on a server error', async () => {
    const failure = new ApiError('boom', 500, { error_code: 'INTERNAL_ERROR' }, TOKEN)

    await failMutation(createQueryClient(describeError), failure)

    expect(signOut).not.toHaveBeenCalled()
  })

  it('never redirects from the sign-in page itself', async () => {
    goTo('/login?callbackUrl=%2Fdashboard')

    await failQuery(createQueryClient(describeError), unauthorized(TOKEN), 'x')

    expect(signOut).not.toHaveBeenCalled()
  })

  it('catches a direct api call outside React Query', async () => {
    createQueryClient(describeError)
    global.fetch = vi.fn().mockResolvedValue(
      new Response('{"detail":"Not authenticated"}', { status: 401 })
    ) as unknown as typeof fetch

    await expect(api.post('/outfits/1/accept')).rejects.toBeInstanceOf(ApiError)

    const [, init] = vi.mocked(global.fetch).mock.calls[0]
    expect((init?.headers as Record<string, string>).Authorization).toBe(`Bearer ${TOKEN}`)
    expect(signOut).toHaveBeenCalledTimes(1)
  })

  it('carries the sign-in error to the sign-in page', () => {
    redirectToLogin('ACCOUNT_INACTIVE')

    expect(signOut).toHaveBeenCalledWith({
      callbackUrl:
        '/login?callbackUrl=%2Fdashboard%2Fwardrobe%3Ftype%3Dshirt&syncError=ACCOUNT_INACTIVE',
    })
  })

  it('builds the sign-in URL with the hash', () => {
    expect(loginUrlFor({ pathname: '/dashboard', search: '', hash: '#top' })).toBe(
      '/login?callbackUrl=%2Fdashboard%23top'
    )
  })
})
