import { describe, expect, it } from 'vitest'
import { complimentTier } from '@/lib/compliment-tier'

describe('compliment foil tiers', () => {
  it.each([
    [0, null],
    [undefined, null],
    [1, 'bronze'],
    [2, 'bronze'],
    [3, 'silver'],
    [4, 'silver'],
    [5, 'gold'],
    [9, 'gold'],
    [10, 'legendary'],
    [250, 'legendary'],
  ])('%s compliments -> %s', (count, tier) => {
    expect(complimentTier(count)).toBe(tier)
  })
})
