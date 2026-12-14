'use client';

import { useEffect } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api, ApiError } from '@/lib/api';
import { applySessionToken } from '@/lib/hooks/use-session-token';
import { redirectToLogin } from '@/lib/session-expiry';
import type { UserProfile } from './use-user';
import { queryKeys } from '@/lib/hooks/query-keys';
import { SLOW_STALE_TIME } from '@/lib/hooks/query-timing';

const ACCOUNT_INACTIVE = 'ACCOUNT_INACTIVE';

export function useAuth() {
  const { data: session, status } = useSession();

  applySessionToken(session);

  const hasToken = !!session?.accessToken;
  const syncError = session?.syncError;

  const userQuery = useQuery({
    queryKey: queryKeys.authUser,
    queryFn: () => api.get<UserProfile>('/users/me'),
    // Only fetch when session is loaded AND we have an access token
    enabled: status === 'authenticated' && hasToken,
    retry: false,
    staleTime: SLOW_STALE_TIME,
    // Checked again whenever the app comes back to the foreground (a Home Screen app resumes
    // without reloading), so a session that ended while it was in the background leads to the
    // sign-in page at once instead of "Failed to load" on the next screen. A 401 here goes
    // through the query client's sign-in redirect.
    refetchOnWindowFocus: 'always',
  });

  useEffect(() => {
    // A session whose backend token is gone: the sign-in failed, the renewal was refused, or
    // the token expired. syncError carries the reason the sign-in page shows.
    if (status === 'authenticated' && !hasToken) {
      redirectToLogin(syncError);
      return;
    }
    // A blocked account ends its session so the sign-in page can say why. Other 403s are
    // ordinary errors on their own screens.
    if (userQuery.error instanceof ApiError && userQuery.error.code === ACCOUNT_INACTIVE) {
      redirectToLogin(ACCOUNT_INACTIVE);
    }
  }, [userQuery.error, status, hasToken, syncError]);

  const isAuthenticated = userQuery.isSuccess && !!userQuery.data;
 
  const isLoading = status === 'loading' || (status === 'authenticated' && userQuery.isPending);

  return {
    user: userQuery.data,
    isAuthenticated,
    isLoading,
    error: userQuery.error,
    // For components that still need session info
    session,
    sessionStatus: status,
  };
}
