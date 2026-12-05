'use client';

import { useState } from 'react';
import Link from 'next/link';
import { Loader2, ScanFace } from 'lucide-react';
import { useTranslations } from 'next-intl';

import { Button } from '@/components/ui/button';
import { TryOnDetailsDialog, TryOnStatusBadge } from '@/components/tryon/tryon-details-dialog';
import { isRunning, useTryOnConfig, useTryOns } from '@/lib/hooks/use-tryon';

/** "See it on me" for an outfit, with its most recent try-on right next to it. */
export function OutfitTryOn({ outfitId }: { outfitId: string }) {
  const t = useTranslations('tryon');
  const { data: config } = useTryOnConfig();
  const { data } = useTryOns(config?.enabled ? outfitId : undefined);
  const [open, setOpen] = useState(false);

  if (!config?.enabled) return null;
  // Newest first, across every record of this outfit (see useTryOns).
  const latest = data?.items[0] ?? null;

  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button variant="outline" asChild>
        <Link href={`/dashboard/try-on?outfit=${outfitId}`}>
          <ScanFace className="mr-2 h-4 w-4" aria-hidden="true" />
          {t('seeItOnMe')}
        </Link>
      </Button>
      {latest && (
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="relative h-20 w-16 overflow-hidden rounded-md border bg-muted"
          aria-label={t('details.title')}
        >
          {(latest.result_image_url ?? latest.person_image_url) && (
            // eslint-disable-next-line @next/next/no-img-element -- signed private URL
            <img
              src={latest.result_image_url ?? latest.person_image_url ?? ''}
              alt=""
              className="h-full w-full object-cover"
            />
          )}
          {isRunning(latest) && (
            <Loader2 className="absolute left-1/2 top-1/2 h-5 w-5 -translate-x-1/2 -translate-y-1/2 animate-spin" aria-hidden="true" />
          )}
          {latest.status === 'failed' && (
            <span className="absolute inset-x-0 bottom-0 scale-75">
              <TryOnStatusBadge status="failed" />
            </span>
          )}
        </button>
      )}
      {open && latest && (
        <TryOnDetailsDialog tryOn={latest} onOpenChange={(next) => setOpen(next)} />
      )}
    </div>
  );
}
