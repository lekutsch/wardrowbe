import { describe, expect, it } from 'vitest';

import { buildWornDays, dayMark } from '@/lib/outfits/calendar-indicators';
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
