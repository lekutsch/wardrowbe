'use client';

import { Shirt } from 'lucide-react';

import { useTypeLabel } from '@/lib/hooks/use-translated-constants';
import type { Outfit } from '@/lib/types';
import { cn } from '@/lib/utils';

/** Small photo stack of an outfit's pieces. */
export function OutfitThumbs({ outfit, size = 12 }: { outfit: Outfit; size?: 10 | 12 }) {
  const typeLabel = useTypeLabel();
  const box = size === 10 ? 'h-10 w-10' : 'h-12 w-12';
  return (
    <div className="flex shrink-0 -space-x-3">
      {outfit.items.slice(0, 4).map((item) => (
        <div
          key={item.id}
          className={cn(box, 'overflow-hidden rounded-md border-2 border-background bg-muted')}
        >
          {item.thumbnail_url || item.image_url ? (
            // eslint-disable-next-line @next/next/no-img-element -- signed private URL
            <img
              src={item.thumbnail_url || item.image_url || ''}
              alt={item.name || typeLabel(item.type)}
              className="h-full w-full object-cover"
            />
          ) : (
            <Shirt className="m-3 h-5 w-5 text-muted-foreground" aria-hidden="true" />
          )}
        </div>
      ))}
    </div>
  );
}
