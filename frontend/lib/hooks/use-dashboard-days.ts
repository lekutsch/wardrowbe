'use client';

import { useEffect, useState } from 'react';

/** From this hour on the device's clock, the dashboard shows tomorrow and the day after instead
 * of today and tomorrow (Michael, 2026-12-07): by late morning today's outfit is on. Only the
 * display moves; today's plan still counts as worn once the day is over. */
export const DASHBOARD_NEXT_DAYS_HOUR = 11;

/** 0 before 11:00 on the device (today and tomorrow), 1 from then on (tomorrow and the day
 * after). Checked every minute, so an open dashboard moves on by itself. */
export function useDashboardDayShift(): number {
  const read = () => (new Date().getHours() >= DASHBOARD_NEXT_DAYS_HOUR ? 1 : 0);
  const [shift, setShift] = useState(read);
  useEffect(() => {
    const timer = setInterval(() => setShift(read()), 60_000);
    return () => clearInterval(timer);
  }, []);
  return shift;
}
