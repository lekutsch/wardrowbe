// How a complimented piece looks in the wardrobe grid (Michael, 2026-12-07): the foil around
// its card climbs with the compliments. 1+ bronze, 3+ silver, 5+ gold, 10+ legendary (diamond).
export type ComplimentTier = 'bronze' | 'silver' | 'gold' | 'legendary';

export const COMPLIMENT_TIERS: ReadonlyArray<{ tier: ComplimentTier; from: number }> = [
  { tier: 'legendary', from: 10 },
  { tier: 'gold', from: 5 },
  { tier: 'silver', from: 3 },
  { tier: 'bronze', from: 1 },
];

export function complimentTier(count: number | null | undefined): ComplimentTier | null {
  const n = count ?? 0;
  return COMPLIMENT_TIERS.find((t) => n >= t.from)?.tier ?? null;
}
