'use client';

import { useState } from 'react';
import { ChevronLeft, Shirt, Shapes } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';

import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { useDescribeError } from '@/lib/errors';
import { useComplimentDay, useUndoCompliment } from '@/lib/hooks/use-plans';
import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { OutfitItem } from '@/lib/types';

/**
 * "Someone complimented me" for today's outfit, on the dashboard only (Michael, 2026-12-07).
 * Tapping asks: the entire outfit (every piece +1) or an individual piece (pick it, only it
 * gets +1). Every tap is a new compliment, so the pieces' counters keep rising; the last one can
 * be taken back from the toast. Counted per piece ("x times complimented" on the item); the
 * entire outfit also counts for the outfit, which lands in the Lookbook as "Kompliment N".
 */
export function ComplimentButton({
  day,
  pieces,
  count,
}: {
  day: string;
  pieces: OutfitItem[];
  /** How many compliments the day got so far. */
  count: number;
}) {
  const t = useTranslations('plans');
  const typeLabel = useTypeLabel();
  const describeError = useDescribeError();
  const compliment = useComplimentDay();
  const undo = useUndoCompliment();
  const [open, setOpen] = useState(false);
  const [picking, setPicking] = useState(false);

  const close = (next: boolean) => {
    setOpen(next);
    if (!next) setPicking(false);
  };

  const send = (piece?: OutfitItem) =>
    compliment.mutate(
      { day, itemId: piece?.id },
      {
        onSuccess: () => {
          close(false);
          toast.success(
            piece
              ? t('compliment.countedPiece', { name: piece.name || typeLabel(piece.type) })
              : t('compliment.counted'),
            {
              action: {
                label: t('compliment.undo'),
                onClick: () =>
                  undo.mutate(day, {
                    onError: (err) => toast.error(describeError(err, t('compliment.error'))),
                  }),
              },
            }
          );
        },
        onError: (err) => toast.error(describeError(err, t('compliment.error'))),
      }
    );

  return (
    <>
      <Button
        size="sm"
        variant={count > 0 ? 'default' : 'outline'}
        onClick={() => setOpen(true)}
        data-testid="compliment-button"
      >
        <span className="mr-1.5" aria-hidden="true">
          ❤️‍🔥
        </span>
        {t('compliment.button')}
        {count > 0 && (
          <span className="ml-1.5 opacity-80" data-testid="compliment-count">
            · {t('compliment.today', { count })}
          </span>
        )}
      </Button>
      <Dialog open={open} onOpenChange={close}>
        <DialogContent className="max-h-dialog overflow-y-auto sm:max-w-md">
          <DialogHeader>
            <DialogTitle>{picking ? t('compliment.pickTitle') : t('compliment.title')}</DialogTitle>
            {!picking && <DialogDescription>{t('compliment.body')}</DialogDescription>}
          </DialogHeader>
          {picking ? (
            <div className="space-y-2" data-testid="compliment-pieces">
              {pieces.map((piece) => (
                <button
                  key={piece.id}
                  type="button"
                  disabled={compliment.isPending}
                  onClick={() => send(piece)}
                  className="flex w-full items-center gap-3 rounded-md border p-2 text-left hover:bg-muted disabled:opacity-50"
                >
                  <span className="h-12 w-12 shrink-0 overflow-hidden rounded-md bg-muted">
                    {piece.thumbnail_url || piece.image_url ? (
                      // eslint-disable-next-line @next/next/no-img-element -- signed private URL
                      <img
                        src={piece.thumbnail_url || piece.image_url || ''}
                        alt=""
                        className="h-full w-full object-cover"
                      />
                    ) : (
                      <Shirt className="m-3 h-6 w-6 text-muted-foreground" aria-hidden="true" />
                    )}
                  </span>
                  <span className="min-w-0 break-words font-medium">
                    {piece.name || typeLabel(piece.type)}
                  </span>
                </button>
              ))}
              <Button variant="ghost" size="sm" onClick={() => setPicking(false)}>
                <ChevronLeft className="mr-1 h-4 w-4" aria-hidden="true" />
                {t('compliment.back')}
              </Button>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-2">
              <Button
                variant="outline"
                className="h-auto justify-start whitespace-normal py-3 text-left"
                disabled={compliment.isPending}
                onClick={() => send()}
              >
                <Shapes className="mr-3 h-5 w-5 shrink-0" aria-hidden="true" />
                <span>
                  <span className="block font-medium">{t('compliment.wholeOutfit')}</span>
                  <span className="block text-xs text-muted-foreground">
                    {t('compliment.wholeOutfitHint')}
                  </span>
                </span>
              </Button>
              <Button
                variant="outline"
                className="h-auto justify-start whitespace-normal py-3 text-left"
                disabled={compliment.isPending}
                onClick={() => setPicking(true)}
              >
                <Shirt className="mr-3 h-5 w-5 shrink-0" aria-hidden="true" />
                <span>
                  <span className="block font-medium">{t('compliment.piece')}</span>
                  <span className="block text-xs text-muted-foreground">
                    {t('compliment.pieceHint')}
                  </span>
                </span>
              </Button>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </>
  );
}
