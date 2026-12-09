import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { OutfitCard } from '@/components/outfits/outfit-card'
import type { Outfit } from '@/lib/hooks/use-outfits'

vi.mock('@/lib/hooks/use-user', () => ({
  useUserToday: () => () => '2026-12-09',
}))

function lookComplimented(count: number) {
  return {
    id: 'o1',
    occasion: 'casual',
    source: 'manual',
    scheduled_for: null,
    name: 'Kompliment 1',
    items: [{ id: 'i1', type: 'top', name: 'Top', thumbnail_url: null, image_url: null }],
    group: {
      representative_id: 'o1',
      tags: ['lookbook'],
      members: [],
      wear_count: 0,
      last_worn: null,
      compliment_count: count,
    },
  } as unknown as Outfit
}

// An outfit complimented as a whole gets the same foil tiers as a piece (Michael, 2026-12-09).
describe('outfit card compliments', () => {
  it.each([
    [1, 'bronze'],
    [3, 'silver'],
    [5, 'gold'],
    [10, 'legendary'],
  ])('%i compliments show the %s foil and the count', (count, tier) => {
    render(<OutfitCard outfit={lookComplimented(count)} />)
    const card = screen.getByTestId('outfit-card-complimented')
    expect(card).toHaveAttribute('data-tier', tier)
    expect(screen.getByTestId('outfit-compliment-count')).toHaveTextContent(String(count))
  })

  it('shows no foil without compliments or on a day card', () => {
    const { rerender } = render(<OutfitCard outfit={lookComplimented(0)} />)
    expect(screen.queryByTestId('outfit-card-complimented')).toBeNull()
    rerender(<OutfitCard outfit={lookComplimented(4)} day="2026-12-09" dayMark="worn" />)
    expect(screen.queryByTestId('outfit-card-complimented')).toBeNull()
  })
})
