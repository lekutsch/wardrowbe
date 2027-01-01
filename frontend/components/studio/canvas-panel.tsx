'use client';

import Image from 'next/image';
import { Plus, X } from 'lucide-react';

import { useRoleLabel, useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { ITEM_ROLE } from '@/lib/studio/canonical-order';
import { cn } from '@/lib/utils';
import type { StudioItem } from '@/lib/studio/editor-state';
import { useTranslations } from 'next-intl';

interface CanvasPanelProps {
  items: StudioItem[];
  onRemove: (itemId: string) => void;
  /** Opens the wardrobe to pick pieces. */
  onAdd: () => void;
}

export function CanvasPanel({ items, onRemove, onAdd }: CanvasPanelProps) {
  const typeLabel = useTypeLabel();
  const t = useTranslations('outfits.canvas');
  const roleName = useRoleLabel();
  const roleLabel = (type: string) => {
    const role = ITEM_ROLE[type];
    return role ? roleName(role) : typeLabel(type);
  };
  if (items.length === 0) {
    return (
      <button
        type="button"
        onClick={onAdd}
        className="w-full min-h-[240px] rounded-lg border-2 border-dashed border-muted-foreground/30 bg-muted/20 flex flex-col items-center justify-center gap-3 p-6 text-sm text-muted-foreground transition-colors hover:border-primary/50 hover:bg-muted/40 focus:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <Plus className="h-8 w-8" aria-hidden />
        {t('empty')}
      </button>
    );
  }

  return (
    // A tap anywhere on the canvas opens the wardrobe; the "add" button's click bubbles up here.
    <div className="cursor-pointer rounded-lg border bg-muted/10 p-4" onClick={onAdd}>
      <div className="flex flex-wrap gap-3">
        {items.map((item) => (
          <div key={item.id} className="relative w-24 shrink-0">
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onRemove(item.id);
              }}
              className={cn(
                'absolute -top-2 -right-2 z-10 rounded-full bg-destructive text-destructive-foreground',
                'p-1 shadow-md hover:bg-destructive/90 focus:outline-none focus:ring-2 focus:ring-destructive/50'
              )}
              aria-label={t('removeItem', { name: item.name || typeLabel(item.type) })}
            >
              <X className="h-3 w-3" />
            </button>
            <div className="aspect-square rounded-lg overflow-hidden border-2 border-primary/50 bg-background">
              {item.thumbnail_url || item.image_url ? (
                <Image
                  src={(item.thumbnail_url || item.image_url)!}
                  alt={item.name || typeLabel(item.type)}
                  width={96}
                  height={96}
                  className="object-cover w-full h-full"
                />
              ) : (
                <div className="w-full h-full flex items-center justify-center">
                  <span className="text-xs text-muted-foreground">
                    {typeLabel(item.type)}
                  </span>
                </div>
              )}
            </div>
            <p className="text-[10px] text-center text-muted-foreground mt-1 truncate capitalize">
              {roleLabel(item.type)}
            </p>
          </div>
        ))}
        <button
          type="button"
          className="flex h-24 w-24 shrink-0 flex-col items-center justify-center gap-1 rounded-lg border-2 border-dashed border-muted-foreground/30 p-1 text-center text-xs text-muted-foreground hover:border-primary/50 focus:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <Plus className="h-5 w-5" aria-hidden />
          {t('add')}
        </button>
      </div>
    </div>
  );
}
