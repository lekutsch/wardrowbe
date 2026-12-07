import { describe, expect, it } from 'vitest';

import { buildCalendarEntries, buildWornDays, dayMark } from '@/lib/outfits/calendar-indicators';
import type { Outfit } from '@/lib/hooks/use-outfits';

function outfit(
  scheduled_for: string | null,
  worn: boolean,
  extra: Partial<Outfit> = {},
): Outfit {
  return {
    id: `${scheduled_for}-${worn}`,
    occasion: 'casual',
    scheduled_for,
    source: 'scheduled',
    feedback: worn ? { worn_at: scheduled_for, actually_worn: true } : null,
    ...extra,
  } as unknown as Outfit;
}

// The calendar shows one dot per day: worn or planned, nothing about where an outfit came
// from (Michael, 2026-12-06).
describe('calendar day marks', () => {
  it('marks worn days only, not suggestions that were not worn', () => {
    const worn = buildWornDays([outfit('2026-12-03', true), outfit('2026-12-04', false)]);
    expect(Array.from(worn)).toEqual(['2026-12-03']);
  });

  it('an answered "not worn" is not worn', () => {
    const notWorn = outfit('2026-12-03', false, {
      feedback: { worn_at: '2026-12-03', actually_worn: false },
    } as Partial<Outfit>);
    expect(buildWornDays([notWorn]).size).toBe(0);
  });

  it('counts a grouped day card by its records', () => {
    const card = {
      id: 'wear',
      scheduled_for: '2026-12-05',
      group: {
        members: [
          { id: 'ai', scheduled_for: '2026-12-05', tags: ['ai'] },
          { id: 'wear', scheduled_for: '2026-12-05', tags: ['worn'] },
        ],
      },
    } as unknown as Outfit;
    expect(buildWornDays([card]).has('2026-12-05')).toBe(true);
  });

  it('skips lookbook looks without a day', () => {
    expect(buildWornDays([outfit(null, true)]).size).toBe(0);
  });

  it('one mark per day: worn wins, else planned, else none', () => {
    const worn = new Set(['2026-12-03']);
    const planned = new Set(['2026-12-03', '2026-12-08']);
    expect(dayMark('2026-12-03', worn, planned)).toBe('worn');
    expect(dayMark('2026-12-08', worn, planned)).toBe('planned');
    expect(dayMark('2026-12-09', worn, planned)).toBeNull();
    expect(dayMark('2026-12-08', worn)).toBeNull();
  });
});

// The list next to the calendar shows only what was worn or is planned in that month
// (Michael, 2026-12-07).
describe('calendar month list', () => {
  const dec = { year: 2026, month: 12 };

  it('keeps worn outfits and plans of the month, drops suggestions and other months', () => {
    const look = outfit(null, false, { id: 'look' });
    const entries = buildCalendarEntries(
      [
        outfit('2026-12-06', true),
        outfit('2026-12-07', false),
        outfit('2026-11-30', true),
      ],
      [
        { day: '2026-12-10', outfit: look },
        { day: '2027-01-02', outfit: look },
      ],
      dec,
    );
    expect(entries.map((e) => [e.day, e.mark])).toEqual([
      ['2026-12-06', 'worn'],
      ['2026-12-10', 'planned'],
    ]);
  });

  it('a worn day does not list a plan for the same day', () => {
    const entries = buildCalendarEntries(
      [outfit('2026-12-06', true)],
      [{ day: '2026-12-06', outfit: outfit(null, false, { id: 'look' }) }],
      dec,
    );
    expect(entries.map((e) => e.mark)).toEqual(['worn']);
  });
});
