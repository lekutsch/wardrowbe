// @vitest-environment node
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { COLOR_SEASONS } from '@/lib/color-seasons';
import { CLOTHING_COLORS } from '@/lib/types';

const backend = JSON.parse(
  readFileSync(resolve(__dirname, '..', '..', 'backend', 'app', 'data', 'color_seasons.json'), 'utf8'),
) as { seasons: Array<{ value: string; family: string; flattering: string[]; unflattering: string[] }> };

describe('colour types', () => {
  it('mirror the backend list in order', () => {
    expect(
      COLOR_SEASONS.map((s) => ({
        value: s.value,
        family: s.family,
        flattering: [...s.flattering],
        unflattering: [...s.unflattering],
      })),
    ).toEqual(
      backend.seasons.map(({ value, family, flattering, unflattering }) => ({
        value,
        family,
        flattering,
        unflattering,
      })),
    );
  });

  it('only use colours the wardrobe knows', () => {
    const known = new Set<string>(CLOTHING_COLORS.map((c) => c.value));
    for (const s of COLOR_SEASONS) {
      for (const c of [...s.flattering, ...s.unflattering]) expect(known.has(c), `${s.value}: ${c}`).toBe(true);
    }
  });
});
