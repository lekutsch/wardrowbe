import type { JWT } from 'next-auth/jwt';

const DAY_MS = 24 * 60 * 60 * 1000;
export const DEFAULT_ACCESS_TOKEN_DAYS = 30;

// A backend token older than this is swapped for a fresh one on the next session read, so anyone
// who opens the app at least once within ACCESS_TOKEN_DAYS stays signed in.
export const REFRESH_AFTER_MS = DAY_MS;

/**
 * Days a sign-in lasts: ACCESS_TOKEN_DAYS, the same variable the backend reads for its tokens,
 * so the NextAuth session is never longer than the token it carries.
 */
export function accessTokenDays(raw: string | undefined = process.env.ACCESS_TOKEN_DAYS): number {
  const days = Number(raw?.trim());
  return Number.isInteger(days) && days >= 1 && days <= 365 ? days : DEFAULT_ACCESS_TOKEN_DAYS;
}

export function sessionMaxAgeSeconds(raw?: string): number {
  return accessTokenDays(raw ?? process.env.ACCESS_TOKEN_DAYS) * 24 * 60 * 60;
}

export interface BackendTokenTimes {
  accessTokenIssuedAt: number;
  accessTokenExpires: number;
}

function decodeBase64Url(segment: string): string {
  const base64 = segment.replace(/-/g, '+').replace(/_/g, '/');
  const padded = base64 + '='.repeat((4 - (base64.length % 4)) % 4);
  const binary = atob(padded);
  const bytes = Uint8Array.from(binary, (char) => char.charCodeAt(0));
  return new TextDecoder().decode(bytes);
}

/**
 * Issue and expiry time (ms) of a backend token, read from its payload. The frontend received the
 * token from the backend itself, so the claims are only read here, never trusted for access.
 */
export function backendTokenTimes(accessToken: string): BackendTokenTimes | null {
  const payload = accessToken.split('.')[1];
  if (!payload) return null;
  try {
    const claims = JSON.parse(decodeBase64Url(payload)) as { exp?: unknown; iat?: unknown };
    if (typeof claims.exp !== 'number') return null;
    const expires = claims.exp * 1000;
    // A token without iat is treated as due for renewal.
    const issued = typeof claims.iat === 'number' ? claims.iat * 1000 : 0;
    return { accessTokenIssuedAt: issued, accessTokenExpires: expires };
  } catch {
    return null;
  }
}

/** The session token with a new backend token and its times. */
export function withBackendToken(token: JWT, accessToken: string | undefined): JWT {
  const times = accessToken ? backendTokenTimes(accessToken) : null;
  return {
    ...token,
    accessToken,
    accessTokenIssuedAt: times?.accessTokenIssuedAt,
    accessTokenExpires: times?.accessTokenExpires,
  };
}

/**
 * The session token without its backend token. The client sees an authenticated session with no
 * accessToken and opens the sign-in page; syncError, when given, is the reason it shows there.
 */
export function withoutBackendToken(token: JWT, syncError?: string): JWT {
  const rest = { ...token };
  delete rest.accessToken;
  delete rest.accessTokenIssuedAt;
  delete rest.accessTokenExpires;
  return syncError ? { ...rest, syncError } : rest;
}

/**
 * maxAge for encoding the session cookie's JWT: never past the backend token's expiry, so the
 * NextAuth session ends no later than the token it carries.
 */
export function cappedMaxAge(token: JWT | undefined, maxAge: number, now = Date.now()): number {
  const expires = token?.accessTokenExpires;
  if (typeof expires !== 'number') return maxAge;
  const remaining = Math.floor((expires - now) / 1000);
  return Math.max(1, Math.min(maxAge, remaining));
}
