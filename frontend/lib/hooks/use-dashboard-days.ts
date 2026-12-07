'use client';

import { useEffect, useState } from 'react';

/** From this hour on the device's clock, the dashboard also shows the day after tomorrow
 * (Michael, 2026-12-07). Today's outfit stays on top all day, since compliments come during the
 * day. Only the display changes; today's plan still counts as worn once the day is over. */
export const DASHBOARD_NEXT_DAYS_HOUR = 11;

/** 0 before 11:00 on the device (today and tomorrow), 1 from then on (today, tomorrow and the
 * day after). Checked every minute, so an open dashboard moves on by itself. */
export function useDashboardDayShift(): number {
  const read = () => (new Date().getHours() >= DASHBOARD_NEXT_DAYS_HOUR ? 1 : 0);
  const [shift, setShift] = useState(read);
  useEffect(() => {
    const timer = setInterval(() => setShift(read()), 60_000);
    return () => clearInterval(timer);
  }, []);
  return shift;
}
