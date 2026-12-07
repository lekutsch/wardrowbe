import { ITEM_ROLE } from '@/lib/generated/garment-vocabulary';

/**
 * The front end's copy of backend tryon_service.tryable_items, so every try-on form shows the
 * same pieces as skipped that the server will skip. Keep the role lists in step with
 * ROLE_LAYER_ORDER / EXTRA_LAYER_ORDER there.
 */
const CLOTHING_ROLES = new Set([
  'bottom',
  'full_body',
  'suit',
  'base_top',
  'mid_layer',
  'outer_layer',
]);
const EXTRA_ROLES = new Set(['legwear', 'socks', 'neckwear', 'footwear', 'accessory']);
export const MAX_GARMENTS = 10;
/** Pieces that can be picked by hand on the Try-On tab (backend MAX_PICKED_ITEMS). */
export const MAX_PICKED_ITEMS = 20;

export interface TryOnPiece {
  id: string;
  type: string;
  name?: string | null;
  thumbnail_url?: string | null;
  /** A piece the user doesn't own yet (Ask AI inspo picture): no photo, drawn from its name. */
  isNew?: boolean;
}

export function isExtraPiece(type: string): boolean {
  return EXTRA_ROLES.has(ITEM_ROLE[type] ?? '');
}

/** Splits picked pieces into the ones that will be dressed and the ones that will be skipped. */
export function splitTryable<T extends TryOnPiece>(
  pieces: T[],
  includeExtras: boolean
): { wearable: T[]; skipped: T[] } {
  const dressable = (p: T) => {
    const role = ITEM_ROLE[p.type] ?? '';
    return CLOTHING_ROLES.has(role) || (includeExtras && EXTRA_ROLES.has(role));
  };
  let wearable = pieces.filter(dressable);
  const skipped = pieces.filter((p) => !dressable(p));
  if (wearable.length > MAX_GARMENTS) {
    // Clothing first, then extras in their order, as on the server.
    const keep = new Set(
      [
        ...wearable.filter((p) => !isExtraPiece(p.type)),
        ...wearable.filter((p) => isExtraPiece(p.type)),
      ]
        .slice(0, MAX_GARMENTS)
        .map((p) => p.id)
    );
    skipped.push(...wearable.filter((p) => !keep.has(p.id)));
    wearable = wearable.filter((p) => keep.has(p.id));
  }
  return { wearable, skipped };
}
