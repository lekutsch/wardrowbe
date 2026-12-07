import type { Outfit } from '@/lib/hooks/use-outfits';

/** What a calendar day shows: one dot, worn (filled) or planned (ring), or nothing. */
export type DayMark = 'worn' | 'planned';

type DayRecord = {
  scheduled_for: string | null;
  tags?: string[];
  worn_at?: string | null;
  feedback?: { worn_at: string | null; actually_worn: boolean | null } | null;
};

function isWorn(record: DayRecord): boolean {
  if (record.tags) return record.tags.includes('worn');
  const fb = record.feedback;
  return !!fb?.worn_at && fb.actually_worn !== false;
}

/**
 * Days with something worn. Suggestions that were not worn, pairings and lookbook looks put
 * no mark on a day: the calendar only answers "what did I wear / what do I wear" (Michael,
 * 2026-12-06). A grouped card stands for several records of the day; any worn one counts.
 */
export function buildWornDays(outfits: Outfit[]): Set<string> {
  const days = new Set<string>();
  const records = outfits.flatMap(
    (outfit): DayRecord[] => (outfit.group?.members as DayRecord[] | undefined) ?? [outfit],
  );
  for (const record of records) {
    if (record.scheduled_for && isWorn(record)) days.add(record.scheduled_for);
  }
  return days;
}

/** A worn day shows worn; otherwise a planned day shows planned. */
export function dayMark(
  day: string,
  wornDays: Set<string>,
  plannedDays?: Set<string>,
): DayMark | null {
  if (wornDays.has(day)) return 'worn';
  if (plannedDays?.has(day)) return 'planned';
  return null;
}

/** One card in the calendar's list: a look on a day, worn or planned. */
export interface CalendarDayEntry {
  day: string;
  mark: DayMark;
  outfit: Outfit;
}

/**
 * The list next to the calendar holds only what the dots show (Michael, 2026-12-07): the
 * outfits worn on a day of the month and the plans for days that are not worn. Suggestions,
 * pairings and other records of a day stay out. Ordered by day.
 */
export function buildCalendarEntries(
  outfits: Outfit[],
  plans: { day: string; outfit: Outfit }[],
  month: { year: number; month: number },
): CalendarDayEntry[] {
  const prefix = `${month.year}-${String(month.month).padStart(2, '0')}-`;
  const entries: CalendarDayEntry[] = [];
  const wornDays = new Set<string>();
  for (const outfit of outfits) {
    const day = outfit.scheduled_for;
    if (!day || !day.startsWith(prefix) || !buildWornDays([outfit]).has(day)) continue;
    wornDays.add(day);
    entries.push({ day, mark: 'worn', outfit });
  }
  for (const plan of plans) {
    if (!plan.day.startsWith(prefix) || wornDays.has(plan.day)) continue;
    entries.push({ day: plan.day, mark: 'planned', outfit: plan.outfit });
  }
  return entries.sort((a, b) => a.day.localeCompare(b.day));
}
