import { QueryClient, QueryCache, MutationCache } from '@tanstack/react-query';
import { toast } from 'sonner';
import { ApiError, NetworkError, isSessionExpired, setUnauthorizedHandler } from '@/lib/api';
import { redirectToLogin } from '@/lib/session-expiry';
import { DEFAULT_STALE_TIME } from '@/lib/hooks/query-timing';
import { queryKeys } from '@/lib/hooks/query-keys';

export type DescribeError = (error: unknown) => string;

// Every 401 to a request that carried the current token ends the session, whichever query or
// mutation it came from and whether or not the caller shows its own errors. A 401 is never
// toasted: the sign-in page is the answer. 403 (such as ACCOUNT_INACTIVE) is a normal error.
function handleUnauthorized(error: unknown): boolean {
  if (!(error instanceof ApiError) || error.status !== 401) return false;
  if (isSessionExpired(error)) redirectToLogin();
  return true;
}

function handleError(error: unknown, describe: DescribeError) {
  if (error instanceof NetworkError) {
    toast.error(describe(error));
  } else if (error instanceof ApiError) {
    if (error.status === 503) {
      toast.error(describe(error), { duration: 8000 });
    } else {
      toast.error(describe(error));
    }
  }
}

// A caller that shows its own translated toast (or handles the failure silently) sets
// meta.toastsOwnErrors, so that a second, generic toast does not appear beside it.
export function createQueryClient(describe: DescribeError): QueryClient {
  // Direct api.* calls outside React Query (and form uploads) report expired sessions here.
  setUnauthorizedHandler(() => redirectToLogin());
  const client: QueryClient = new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: DEFAULT_STALE_TIME,
        retry: (failureCount, error) => {
          // Don't retry on auth errors or client errors
          if (error instanceof ApiError && error.status >= 400 && error.status < 500) {
            return false;
          }
          // Don't retry network errors (user is likely offline)
          if (error instanceof NetworkError) {
            return false;
          }
          return failureCount < 2;
        },
      },
      mutations: {
        retry: false,
      },
    },
    queryCache: new QueryCache({
      onError: (error, query) => {
        if (handleUnauthorized(error)) return;
        if (query.meta?.toastsOwnErrors) return;
        handleError(error, describe);
      },
    }),
    mutationCache: new MutationCache({
      onError: (error, _variables, _context, mutation) => {
        if (handleUnauthorized(error)) return;
        if (mutation.meta?.toastsOwnErrors) return;
        handleError(error, describe);
      },
      // The dashboard's "This week" numbers and charts follow every action (Michael,
      // 2026-12-07): a like, plan, compliment, favourite or new look anywhere in the app.
      // Only mounted queries refetch, so this costs nothing elsewhere.
      onSuccess: () => {
        client.invalidateQueries({ queryKey: queryKeys.analytics.week });
      },
    }),
  });
  return client;
}
