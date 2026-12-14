'use client';

import { signOut } from 'next-auth/react';
import { setAccessToken } from '@/lib/api';

const LOGIN_PATH = '/login';

let redirecting = false;

function onLoginPage(pathname: string): boolean {
  return pathname === LOGIN_PATH || pathname.startsWith(`${LOGIN_PATH}/`);
}

/** The sign-in page that brings the user back to where they are now. */
export function loginUrlFor(location: Pick<Location, 'pathname' | 'search' | 'hash'>, syncError?: string) {
  const params = new URLSearchParams({
    callbackUrl: `${location.pathname}${location.search}${location.hash}`,
  });
  if (syncError) params.set('syncError', syncError);
  return `${LOGIN_PATH}?${params.toString()}`;
}

/**
 * Ends the NextAuth session and opens the sign-in page with a callbackUrl to the current page.
 * Runs once per page load however many requests fail together, and never on the sign-in page
 * itself, so a 401 there cannot start a loop. The forward-auth proxy session is left alone: the
 * sign-in page signs straight back in through it with a fresh token.
 */
export function redirectToLogin(syncError?: string) {
  if (redirecting || typeof window === 'undefined') return;
  if (onLoginPage(window.location.pathname)) return;
  redirecting = true;
  setAccessToken(null);
  const target = loginUrlFor(window.location, syncError);
  signOut({ callbackUrl: target }).catch(() => window.location.assign(target));
}

/** Test hook: a real redirect reloads the page, which resets this. */
export function resetSessionExpiryForTests() {
  redirecting = false;
}
