'use client';

import Link from 'next/link';
import { Target } from 'lucide-react';
import { useTranslations } from 'next-intl';

import { useGapReport } from '@/lib/hooks/use-gap-report';
import { useOccasionLabel } from '@/lib/hooks/use-translated-constants';

/** On the wardrobe page: the next piece to get, shown only while an occasion needs one. */
export function NextPieceBanner() {
  const t = useTranslations('gapReport');
  const occasionLabel = useOccasionLabel();
  const { data } = useGapReport();
  // Only once there's something to build on; an empty wardrobe has its own empty state.
  const gap = data && data.ready_items > 0 ? data.occasions.find((o) => o.next_piece) : undefined;
  if (!gap || !gap.next_piece) return null;

  const piece = t(`slots.${gap.next_piece}`);
  return (
    <Link
      href="/dashboard/analytics#gap-report"
      data-testid="next-piece-banner"
      className="flex items-start gap-2 rounded-lg border border-primary/20 bg-primary/5 px-3 py-2 text-sm transition-colors hover:bg-primary/10"
    >
      <Target className="mt-0.5 h-4 w-4 shrink-0 text-primary" aria-hidden="true" />
      <span>
        {t(`banner.${gap.status === 'missing' ? 'missing' : 'thin'}`, {
          occasion: occasionLabel(gap.occasion),
          outfits: gap.outfits,
        })}{' '}
        <span className="font-medium">
          {gap.next_piece_adds > 0
            ? t('nextPiece', { piece, count: gap.next_piece_adds })
            : t('nextPieceStart', { piece })}
        </span>
      </span>
    </Link>
  );
}
