import type { Outfit } from '@/lib/types';

// A card in the grouped outfit list stands for every record with the same items. Under "All"
// deleting a card deletes the whole outfit; under a tag chip it deletes only the records with
// that tag (onlyMatching), so the outfit keeps its other tags, for example its wear history.
export function recordIdsForCards(
  outfits: Outfit[],
  cardIds: Set<string>,
  onlyMatching: boolean,
): string[] {
  const byId = new Map(outfits.map((o) => [o.id, o]));
  const ids = new Set<string>();
  for (const id of Array.from(cardIds)) {
    const members = byId.get(id)?.group?.members;
    if (!members) {
      ids.add(id);
      continue;
    }
    for (const m of members) {
      if (!onlyMatching || m.matches_filter) ids.add(m.id);
    }
  }
  return Array.from(ids);
}
