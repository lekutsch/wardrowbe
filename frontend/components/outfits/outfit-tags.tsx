'use client';

import { OutfitTagBadge } from '@/components/outfits/outfit-tag-badge';
import type { Outfit, OutfitTag } from '@/lib/types';

/** The tag of a single record, for a card without group info; the same words as the
 * Outfits list, never "Scheduled" or "On demand" (Michael, 2026-12-06). */
export function recordTag(outfit: Outfit): OutfitTag {
  if (outfit.replaces_outfit_id) return 'replacement';
  const fb = outfit.feedback;
  if (fb?.worn_at && fb.actually_worn !== false) return 'worn';
  if (!outfit.scheduled_for) return 'lookbook';
  if (outfit.source === 'pairing') return 'pairing';
  if (outfit.source === 'external') return 'external';
  if (outfit.source === 'manual') return 'studio';
  return 'ai';
}

// A grouped card (one look, several records) shows the tags of all its records, the same
// labels as the Outfits list; a single record shows its own tag.
export function OutfitTags({ outfit }: { outfit: Outfit }) {
  const tags = outfit.group?.tags ?? [recordTag(outfit)];
  return (
    <span className="inline-flex flex-wrap gap-1">
      {tags.map((tag) => (
        <OutfitTagBadge key={tag} tag={tag} />
      ))}
    </span>
  );
}
