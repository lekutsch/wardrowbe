// @vitest-environment node
import { describe, it, expect, vi, beforeEach } from 'vitest'
import type { JWT } from 'next-auth/jwt'
import { decode } from 'next-auth/jwt'
import { authOptions, keepBackendTokenFresh } from '@/lib/auth'
import {
  accessTokenDays,
  backendTokenTimes,
  cappedMaxAge,
  sessionMaxAgeSeconds,
} from '@/lib/session-lifetime'

const DAY = 24 * 60 * 60 * 1000
const NOW = Date.UTC(2026, 11, 14, 12)

function backendJwt(issuedAt: number, days = 30) {
  const part = (value: object) => Buffer.from(JSON.stringify(value)).toString('base64url')
  const claims = { sub: 'u', iid: 'i', iat: issuedAt / 1000, exp: (issuedAt + days * DAY) / 1000 }
  return `${part({ alg: 'HS256' })}.${part(claims)}.sig`
}

function mockFetch(response: Response | Error) {
  const spy =
    response instanceof Error ? vi.fn().mockRejectedValue(response) : vi.fn().mockResolvedValue(response)
  global.fetch = spy as unknown as typeof fetch
  return spy
}

const json = (body: object, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

describe('session lifetime', () => {
  it('defaults to 30 days and reads ACCESS_TOKEN_DAYS', () => {
    expect(accessTokenDays(undefined)).toBe(30)
    expect(accessTokenDays('45')).toBe(45)
    expect(accessTokenDays('0')).toBe(30)
    expect(accessTokenDays('soon')).toBe(30)
    expect(sessionMaxAgeSeconds('30')).toBe(30 * 24 * 60 * 60)
  })

  it('gives NextAuth the same maxAge as the backend token', () => {
    expect(authOptions.session?.maxAge).toBe(30 * 24 * 60 * 60)
  })

  it('reads the backend token times', () => {
    expect(backendTokenTimes(backendJwt(NOW))).toEqual({
      accessTokenIssuedAt: NOW,
      accessTokenExpires: NOW + 30 * DAY,
    })
    expect(backendTokenTimes('not-a-jwt')).toBeNull()
  })

  it('never encodes a session that outlives its backend token', async () => {
    const maxAge = 30 * 24 * 60 * 60
    expect(cappedMaxAge({ accessTokenExpires: NOW + 2 * DAY }, maxAge, NOW)).toBe(2 * 24 * 60 * 60)
    expect(cappedMaxAge({ accessTokenExpires: NOW + 40 * DAY }, maxAge, NOW)).toBe(maxAge)
    expect(cappedMaxAge({}, maxAge, NOW)).toBe(maxAge)

    const secret = 'test-secret'
    const expires = Date.now() + 2 * DAY
    const encoded = await authOptions.jwt!.encode!({
      token: { sub: 'u', accessToken: 'x', accessTokenExpires: expires },
      secret,
      maxAge,
    })
    const decoded = await decode({ token: encoded, secret })
    expect(Math.abs((decoded!.exp as number) * 1000 - expires)).toBeLessThan(2000)
  })
})

describe('keepBackendTokenFresh', () => {
  beforeEach(() => vi.restoreAllMocks())

  const session = (issuedAt: number): JWT => {
    const accessToken = backendJwt(issuedAt)
    return { sub: 'u', accessToken, ...backendTokenTimes(accessToken)! }
  }

  it('leaves a token younger than a day alone', async () => {
    const fetchSpy = mockFetch(json({}))
    const token = session(NOW - DAY / 2)

    expect(await keepBackendTokenFresh(token, NOW)).toEqual(token)
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('renews a token older than a day through /auth/refresh', async () => {
    const renewed = backendJwt(NOW)
    const fetchSpy = mockFetch(json({ access_token: renewed }))
    const old = session(NOW - 2 * DAY)

    const result = await keepBackendTokenFresh(old, NOW)

    const [url, init] = fetchSpy.mock.calls[0]
    expect(String(url)).toMatch(/\/api\/v1\/auth\/refresh$/)
    expect(init.method).toBe('POST')
    expect(init.headers).toEqual({ Authorization: `Bearer ${old.accessToken}` })
    expect(result).toMatchObject({
      sub: 'u',
      accessToken: renewed,
      accessTokenIssuedAt: NOW,
      accessTokenExpires: NOW + 30 * DAY,
    })
  })

  it('renews a session stored before the times were kept', async () => {
    const renewed = backendJwt(NOW)
    mockFetch(json({ access_token: renewed }))

    const result = await keepBackendTokenFresh(
      { sub: 'u', accessToken: backendJwt(NOW - 3 * DAY) },
      NOW
    )

    expect(result.accessToken).toBe(renewed)
  })

  it.each([
    ['an expired or revoked token', json({ error_code: 'AUTH_TOKEN_INVALID' }, 401), undefined],
    ['a deactivated account', json({ error_code: 'ACCOUNT_INACTIVE' }, 401), 'ACCOUNT_INACTIVE'],
  ])('ends the session for %s', async (_name, response, syncError) => {
    mockFetch(response)

    const result = await keepBackendTokenFresh(session(NOW - 2 * DAY), NOW)

    expect(result.accessToken).toBeUndefined()
    expect(result.accessTokenExpires).toBeUndefined()
    expect(result.syncError).toBe(syncError)
    expect(result.sub).toBe('u')
  })

  it.each([
    ['a rate limit', json({}, 429)],
    ['a server error', json({}, 500)],
    ['an unreachable backend', new Error('ECONNREFUSED')],
  ])('keeps the current token on %s', async (_name, response) => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    mockFetch(response)
    const token = session(NOW - 2 * DAY)

    expect(await keepBackendTokenFresh(token, NOW)).toEqual(token)
  })

  it('ends a session whose backend token has expired without asking the backend', async () => {
    const fetchSpy = mockFetch(json({}))

    const result = await keepBackendTokenFresh(session(NOW - 31 * DAY), NOW)

    expect(result.accessToken).toBeUndefined()
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('renews from the jwt callback on a session read', async () => {
    const renewed = backendJwt(Date.now())
    mockFetch(json({ access_token: renewed }))
    const accessToken = backendJwt(Date.now() - 2 * DAY)

    const result = await authOptions.callbacks!.jwt!({
      token: { sub: 'u', accessToken },
    } as Parameters<NonNullable<NonNullable<typeof authOptions.callbacks>['jwt']>>[0])

    expect(result.accessToken).toBe(renewed)
  })
})
