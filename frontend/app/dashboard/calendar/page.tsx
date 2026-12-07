'use client';

import { Suspense, useEffect } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';

/**
 * The calendar lives in Outfits > Calendar (Michael, 2026-12-07). Old links and bookmarks to
 * this page go there, keeping the day and month they asked for.
 */
function CalendarRedirect() {
  const router = useRouter();
  const searchParams = useSearchParams();
  useEffect(() => {
    const params = new URLSearchParams(searchParams.toString());
    params.set('view', 'calendar');
    router.replace(`/dashboard/outfits?${params.toString()}`);
  }, [router, searchParams]);
  return null;
}

export default function CalendarPage() {
  return (
    <Suspense fallback={null}>
      <CalendarRedirect />
    </Suspense>
  );
}
