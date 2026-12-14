'use client';

import { QueryClientProvider } from '@tanstack/react-query';
import { SessionProvider } from 'next-auth/react';
import { useEffect, useRef, useState } from 'react';
import { Toaster } from 'sonner';
import { ThemeProvider } from '@/components/theme-provider';
import { AuthProvider } from '@/components/auth-provider';
import { ProfileLocaleSync } from '@/components/profile-locale-sync';
import { useDescribeError } from '@/lib/errors';
import { createQueryClient } from '@/lib/query-client';

const SESSION_RECHECK_SECONDS = 60 * 60;

export function Providers({ children }: { children: React.ReactNode }) {
  const describe = useDescribeError();
  const describeRef = useRef(describe);
  useEffect(() => {
    describeRef.current = describe;
  }, [describe]);
  const [queryClient] = useState(() =>
    createQueryClient((error) => describeRef.current(error))
  );

  return (
    // The session is read again whenever the app returns to the foreground (SessionProvider's
    // default) and hourly while it stays open; each read renews a backend token older than a
    // day, so a Home Screen app that is never reloaded stays signed in too.
    <SessionProvider refetchInterval={SESSION_RECHECK_SECONDS}>
      <AuthProvider>
        <QueryClientProvider client={queryClient}>
          <ProfileLocaleSync />
          <ThemeProvider
            attribute="class"
            defaultTheme="system"
            enableSystem
            disableTransitionOnChange
          >
            {children}
            <Toaster richColors position="top-center" />
          </ThemeProvider>
        </QueryClientProvider>
      </AuthProvider>
    </SessionProvider>
  );
}
