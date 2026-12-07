'use client';

import { useEffect } from 'react';
import { usePathname, useRouter } from 'next/navigation';
import { isHiddenRoute } from '@/lib/navigation';
import { useAiUiEnabled } from '@/lib/hooks/use-features';

/** Pages the app does not offer right now (AI pages with the AI UI off, family pages while
 * family is switched off) lead to the dashboard. */
export function AiRouteGuard({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const aiUiEnabled = useAiUiEnabled();

  // undefined while the features call is out: hide AI pages until it answers, but only send
  // the user away once it is known that they are off.
  const hidden = isHiddenRoute(pathname, aiUiEnabled);
  const leave = isHiddenRoute(pathname, aiUiEnabled ?? true);

  useEffect(() => {
    if (leave) router.replace('/dashboard');
  }, [leave, router]);

  if (hidden) return null;
  return <>{children}</>;
}
