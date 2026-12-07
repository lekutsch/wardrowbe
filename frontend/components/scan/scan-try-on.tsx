'use client';

import { useState } from 'react';
import Link from 'next/link';
import { Loader2, RefreshCw, ScanFace } from 'lucide-react';
import { toast } from 'sonner';
import { useTranslations } from 'next-intl';

import { Button } from '@/components/ui/button';
import { CompareSlider } from '@/components/tryon/compare-slider';
import { TryOnPieces } from '@/components/tryon/try-on-pieces';
import { TryOnDetailsDialog } from '@/components/tryon/tryon-details-dialog';
import { useDescribeError } from '@/lib/errors';
import type { Scan } from '@/lib/hooks/use-scan';
import {
  type TryOn,
  isRunning,
  useScanTryOns,
  useStartTryOn,
  useTryOnConfig,
} from '@/lib/hooks/use-tryon';
import type { TryOnPiece } from '@/lib/tryon-pieces';

/** The wardrobe pieces of the first outfit the scan suggests: what the piece is worn with. */
function firstOutfitPieces(scan: Scan): TryOnPiece[] {
  return (scan.outfits[0]?.items ?? []).map((p) => ({
    id: p.id,
    type: p.type,
    name: p.name,
    thumbnail_url: p.image_url,
  }));
}

/**
 * "Try on" for a scanned piece: state shared by the button (next to "I bought it") and the
 * picture shown under the scan's card.
 */
export function useScanTryOn(scan: Scan) {
  const t = useTranslations('scan.tryOn');
  const describeError = useDescribeError();
  const { data: config } = useTryOnConfig();
  const ready = scan.status === 'completed' && !!scan.tags?.type;
  const enabled = !!config?.enabled && ready;
  const { data } = useScanTryOns(scan.id, enabled);
  const start = useStartTryOn();
  const [pieces, setPieces] = useState<TryOnPiece[]>(() => firstOutfitPieces(scan));
  const [includeExtras, setIncludeExtras] = useState(false);

  const run = async () => {
    try {
      await start.mutateAsync({
        scanId: scan.id,
        itemIds: pieces.map((p) => p.id),
        includeExtras,
      });
    } catch (err) {
      toast.error(describeError(err, t('error')));
    }
  };

  return {
    enabled,
    hasPhoto: !!config?.profile_photo_url,
    tryOns: data?.items ?? [],
    starting: start.isPending,
    pieces,
    setPieces,
    includeExtras,
    setIncludeExtras,
    run,
  };
}

export type ScanTryOnState = ReturnType<typeof useScanTryOn>;

export function ScanTryOnButton({ state }: { state: ScanTryOnState }) {
  const t = useTranslations('scan.tryOn');
  if (!state.enabled) return null;
  if (!state.hasPhoto) {
    return (
      <Button variant="outline" asChild>
        <Link href="/dashboard/try-on">
          <ScanFace className="mr-2 h-4 w-4" aria-hidden="true" />
          {t('button')}
        </Link>
      </Button>
    );
  }
  const busy = state.starting || state.tryOns.some(isRunning);
  return (
    <Button variant="outline" onClick={state.run} disabled={busy} data-testid="scan-try-on">
      {busy ? (
        <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />
      ) : (
        <ScanFace className="mr-2 h-4 w-4" aria-hidden="true" />
      )}
      {t('button')}
    </Button>
  );
}

function Picture({ tryOn }: { tryOn: TryOn }) {
  const t = useTranslations('tryon');
  if (tryOn.status === 'completed' && tryOn.person_image_url && tryOn.result_image_url) {
    return (
      <CompareSlider
        beforeSrc={tryOn.person_image_url}
        afterSrc={tryOn.result_image_url}
        beforeLabel={t('details.original')}
        afterLabel={t('details.result')}
        sliderLabel={t('details.slider')}
        className="mx-auto max-w-sm"
      />
    );
  }
  return (
    <div className="mx-auto max-w-sm space-y-2">
      <div className="relative overflow-hidden rounded-xl bg-muted">
        {tryOn.person_image_url && (
          // eslint-disable-next-line @next/next/no-img-element -- signed private URL
          <img
            src={tryOn.person_image_url}
            alt={t('details.original')}
            className="mx-auto max-h-[60dvh] w-auto max-w-full object-contain opacity-60"
          />
        )}
        {isRunning(tryOn) && (
          <Loader2
            className="absolute left-1/2 top-1/2 h-8 w-8 -translate-x-1/2 -translate-y-1/2 animate-spin"
            aria-hidden="true"
          />
        )}
      </div>
      <p className="text-center text-sm text-muted-foreground">
        {isRunning(tryOn) ? t('details.working') : t('details.failed')}
      </p>
    </div>
  );
}

/** The try-on picture under the scan's card, with the pieces it's worn with and "Try again". */
export function ScanTryOnPanel({ state }: { state: ScanTryOnState }) {
  const t = useTranslations('scan.tryOn');
  const [openId, setOpenId] = useState<string | null>(null);
  if (!state.enabled || (state.tryOns.length === 0 && !state.starting)) return null;

  const [latest, ...earlier] = state.tryOns;
  const busy = state.starting || state.tryOns.some(isRunning);
  const open = state.tryOns.find((x) => x.id === openId) ?? null;

  return (
    <section className="space-y-4 border-t p-4" data-testid="scan-try-on-panel">
      <h3 className="text-sm font-medium">{t('title')}</h3>
      {latest ? (
        <Picture tryOn={latest} />
      ) : (
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
          {t('starting')}
        </div>
      )}

      <div className="space-y-2">
        <p className="text-sm text-muted-foreground">
          {state.pieces.length > 0 ? t('wornWith') : t('justThis')}
        </p>
        <TryOnPieces
          pieces={state.pieces}
          includeExtras={state.includeExtras}
          onIncludeExtrasChange={state.setIncludeExtras}
          onRemove={(piece) => state.setPieces(state.pieces.filter((p) => p.id !== piece.id))}
        />
        <Button variant="outline" size="sm" onClick={state.run} disabled={busy}>
          <RefreshCw className="mr-1.5 h-4 w-4" aria-hidden="true" />
          {t('again')}
        </Button>
      </div>

      {earlier.length > 0 && (
        <div className="space-y-2">
          <p className="text-xs text-muted-foreground">{t('earlier')}</p>
          <div className="flex flex-wrap gap-2">
            {earlier.map((x) => (
              <button
                key={x.id}
                type="button"
                onClick={() => setOpenId(x.id)}
                className="h-20 w-16 overflow-hidden rounded-md border bg-muted"
                aria-label={t('open')}
              >
                {(x.result_image_url ?? x.person_image_url) && (
                  // eslint-disable-next-line @next/next/no-img-element -- signed private URL
                  <img
                    src={x.result_image_url ?? x.person_image_url ?? ''}
                    alt=""
                    className="h-full w-full object-cover"
                  />
                )}
              </button>
            ))}
          </div>
        </div>
      )}
      {open && <TryOnDetailsDialog tryOn={open} onOpenChange={() => setOpenId(null)} />}
    </section>
  );
}
