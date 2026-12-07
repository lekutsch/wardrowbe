'use client';

import { useState } from 'react';
import { useTranslations } from 'next-intl';

import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { ItemPicker } from '@/components/shared/item-picker';
import type { Item } from '@/lib/types';

/** Pick pieces from the wardrobe, then confirm. Used to fill in or change what was worn on a day. */
export function PiecesDialog({
  open,
  onOpenChange,
  title,
  description,
  confirmLabel,
  busy,
  onConfirm,
  initial,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: string;
  confirmLabel: string;
  busy: boolean;
  onConfirm: (itemIds: string[]) => void;
  /** Pieces already picked, e.g. what the day holds when its pieces are changed. */
  initial?: string[];
}) {
  const t = useTranslations('wearCheck');
  const [selected, setSelected] = useState<Set<string>>(() => new Set(initial ?? []));
  const toggle = (item: Item) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(item.id)) next.delete(item.id);
      else next.add(item.id);
      return next;
    });

  return (
    <Dialog open={open} onOpenChange={(o) => !busy && onOpenChange(o)}>
      <DialogContent className="max-h-dialog grid-cols-1 overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <ItemPicker selectedIds={selected} onToggle={toggle} heightClass="h-[300px]" />
        <DialogFooter className="items-center gap-2 sm:justify-between">
          <span className="text-sm text-muted-foreground">
            {t('selected', { count: selected.size })}
          </span>
          <Button disabled={busy || selected.size === 0} onClick={() => onConfirm(Array.from(selected))}>
            {confirmLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
