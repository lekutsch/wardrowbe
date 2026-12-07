'use client';

import { Sparkles, X } from 'lucide-react';
import { useTranslations } from 'next-intl';

import { Switch } from '@/components/ui/switch';
import { splitTryable, type TryOnPiece } from '@/lib/tryon-pieces';
import { cn } from '@/lib/utils';

interface TryOnPiecesProps {
  pieces: TryOnPiece[];
  includeExtras: boolean;
  onIncludeExtrasChange: (next: boolean) => void;
  /** Lets the person take a picked piece out again (Try-On tab); outfits are fixed. */
  onRemove?: (piece: TryOnPiece) => void;
}

/**
 * The one place every try-on of wardrobe pieces shows what will be dressed, with the
 * "Include shoes and accessories" switch. Used for a whole outfit ("See it on me") and for pieces
 * picked on the Try-On tab, so both behave the same; the server applies the same rule.
 */
export function TryOnPieces({
  pieces,
  includeExtras,
  onIncludeExtrasChange,
  onRemove,
}: TryOnPiecesProps) {
  const t = useTranslations('tryon');
  const { wearable, skipped } = splitTryable(pieces, includeExtras);
  const skippedIds = new Set(skipped.map((p) => p.id));
  const onlyExtras = pieces.length > 0 && wearable.length === 0;

  return (
    <div className="space-y-3">
      {pieces.length > 0 && (
        <div className="flex flex-wrap gap-2" data-testid="try-on-pieces">
          {pieces.map((piece) => {
            const isSkipped = skippedIds.has(piece.id);
            return (
              <div
                key={piece.id}
                className="relative h-16 w-16 overflow-hidden rounded-md border bg-muted"
                title={piece.name ?? piece.type}
                data-skipped={isSkipped ? 'true' : undefined}
              >
                {piece.thumbnail_url && (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={piece.thumbnail_url}
                    alt={piece.name ?? piece.type}
                    className={cn(
                      'h-full w-full object-cover',
                      isSkipped && 'opacity-40 grayscale'
                    )}
                  />
                )}
                {piece.isNew && !piece.thumbnail_url && (
                  <span className="flex h-full w-full flex-col items-center justify-center gap-0.5 bg-primary/10 text-primary">
                    <Sparkles className="h-4 w-4" aria-hidden="true" />
                    <span className="text-[10px] font-medium leading-3">{t('pieces.newTag')}</span>
                  </span>
                )}
                {isSkipped && (
                  <span className="absolute inset-x-0 bottom-0 bg-background/80 text-center text-[10px] leading-4">
                    {t('pieces.skippedTag')}
                  </span>
                )}
                {onRemove && (
                  <button
                    type="button"
                    onClick={() => onRemove(piece)}
                    className="absolute right-0.5 top-0.5 rounded-full bg-background/80 p-0.5"
                    aria-label={t('pieces.remove', {
                      name: piece.name ?? piece.type,
                    })}
                  >
                    <X className="h-3 w-3" aria-hidden="true" />
                  </button>
                )}
              </div>
            );
          })}
        </div>
      )}
      <label className="flex items-start gap-3 text-sm">
        <Switch
          checked={includeExtras}
          onCheckedChange={onIncludeExtrasChange}
          className="mt-0.5"
          data-testid="include-extras"
        />
        <span className="space-y-1">
          <span className="block">{t('outfit.includeExtras')}</span>
          <span className="block text-xs text-muted-foreground">
            {includeExtras ? t('outfit.includeExtrasHint') : t('outfit.skippedNote')}
          </span>
        </span>
      </label>
      {onlyExtras && (
        <p className="text-sm text-destructive" data-testid="only-extras">
          {t('pieces.onlyExtras')}
        </p>
      )}
    </div>
  );
}
