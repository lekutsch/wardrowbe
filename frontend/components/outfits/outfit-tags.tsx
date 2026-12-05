'use client';

import { SourceBadge } from '@/components/shared/source-badge';
import { OutfitTagBadge } from '@/components/outfits/outfit-tag-badge';
import type { Outfit } from '@/lib/types';

// A grouped card (one look, several records) shows the tags of all its records, the same
// labels as the Outfits list; a single record keeps its source badge.
export function OutfitTags({ outfit }: { outfit: Outfit }) {
  if (!outfit.group) return <SourceBadge source={outfit.source} />;
  return (
    <span className="inline-flex flex-wrap gap-1">
      {outfit.group.tags.map((tag) => (
        <OutfitTagBadge key={tag} tag={tag} />
      ))}
    </span>
  );
}
