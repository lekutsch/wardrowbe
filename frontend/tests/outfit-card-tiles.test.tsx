import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { OutfitCard } from '@/components/outfits/outfit-card'
import type { Outfit } from '@/lib/hooks/use-outfits'

vi.mock('@/lib/hooks/use-user', () => ({
  useUserToday: () => () => '2026-12-05',
}))

function outfitWith(count: number) {
  return {
    id: 'o1',
    occasion: 'casual',
    source: 'manual',
    scheduled_for: null,
    name: 'Look',
    items: Array.from({ length: count }, (_, i) => ({
      id: `i${i}`,
      type: 'top',
      name: `Item ${i}`,
      thumbnail_url: null,
      image_url: null,
    })),
  } as unknown as Outfit
}

// The card shows one row of four tiles, so an outfit with more than four items
// must not start a second row that holds only the "+N" tile.
describe('outfit card tiles', () => {
  it('shows up to four items without a "+N" tile', () => {
    const { container } = render(<OutfitCard outfit={outfitWith(4)} />)
    expect(container.querySelectorAll('.grid-cols-4 > div')).toHaveLength(4)
    expect(screen.queryByText(/^\+\d+$/)).toBeNull()
  })

  it('shows three items and "+N" in the fourth tile for bigger outfits', () => {
    const { container } = render(<OutfitCard outfit={outfitWith(6)} />)
    const tiles = container.querySelectorAll('.grid-cols-4 > div')
    expect(tiles).toHaveLength(4)
    expect(screen.getByText('+3')).toBeInTheDocument()
  })
})
