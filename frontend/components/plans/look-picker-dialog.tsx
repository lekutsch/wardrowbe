'use client';

import { useState } from 'react';
import Link from 'next/link';
import { Loader2, Search, Sparkles } from 'lucide-react';
import { useTranslations } from 'next-intl';

import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { OutfitThumbs } from '@/components/outfit-thumbs';
import { useOutfits } from '@/lib/hooks/use-outfits';
import { useOccasionLabel } from '@/lib/hooks/use-translated-constants';
import { MAX_PAGE_SIZE } from '@/lib/pagination';
import type { Outfit } from '@/lib/types';

/** Pick a look from the Lookbook, for a day. Offers a new suggestion for that day too. */
export function LookPickerDialog({
  open,
  onOpenChange,
  onPick,
  busy = false,
  suggestHref,
  body,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onPick: (outfit: Outfit) => void;
  busy?: boolean;
  /** Link to a new suggestion for the day, when that day is within the forecast. */
  suggestHref?: string | null;
  /** What happens with the pick, when it is not "planned for this day". */
  body?: string;
}) {
  const t = useTranslations('plans');
  const occasionLabel = useOccasionLabel();
  const [search, setSearch] = useState('');
  const { data, isLoading } = useOutfits(
    { is_lookbook: true, group: 'outfit', search: search.trim() || undefined },
    1,
    MAX_PAGE_SIZE
  );
  const looks = data?.outfits ?? [];

  return (
    <Dialog open={open} onOpenChange={(o) => !busy && onOpenChange(o)}>
      <DialogContent className="max-h-dialog grid-cols-1 overflow-y-auto sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t('picker.title')}</DialogTitle>
          <DialogDescription>{body ?? t('picker.body')}</DialogDescription>
        </DialogHeader>
        {suggestHref && (
          <Button variant="outline" asChild>
            <Link href={suggestHref}>
              <Sparkles className="mr-2 h-4 w-4" aria-hidden="true" />
              {t('picker.suggest')}
            </Link>
          </Button>
        )}
        <div className="relative">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={t('picker.search')}
            className="pl-9"
          />
        </div>
        {isLoading ? (
          <div className="flex justify-center py-6">
            <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
          </div>
        ) : looks.length === 0 ? (
          <p className="py-4 text-center text-sm text-muted-foreground">{t('picker.empty')}</p>
        ) : (
          <ul className="space-y-2">
            {looks.map((look) => (
              <li key={look.id}>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => onPick(look)}
                  className="flex w-full items-center gap-3 rounded-lg border p-2 text-left transition-colors hover:bg-accent disabled:opacity-50"
                >
                  <OutfitThumbs outfit={look} size={10} />
                  <span className="min-w-0 truncate text-sm font-medium">
                    {look.name || occasionLabel(look.occasion)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </DialogContent>
    </Dialog>
  );
}
