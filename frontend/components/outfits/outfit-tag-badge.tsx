'use client';

import {
  Bookmark,
  BookmarkCheck,
  Bot,
  Layers,
  Library,
  RefreshCw,
  Shirt,
  Sparkles,
  X,
} from 'lucide-react';
import { useTranslations } from 'next-intl';

import { cn } from '@/lib/utils';
import type { OutfitTag } from '@/lib/types';

const TAG_STYLE: Record<OutfitTag, { icon: typeof Sparkles; className: string }> = {
  lookbook: { icon: Library, className: 'bg-purple-100 text-purple-700 border-purple-200' },
  worn: { icon: BookmarkCheck, className: 'bg-emerald-100 text-emerald-700 border-emerald-200' },
  // The worn bookmark without its check: planned, not worn yet.
  planned: { icon: Bookmark, className: 'border-dashed bg-green-50 text-green-700 border-green-300' },
  ai: { icon: Sparkles, className: 'bg-blue-100 text-blue-700 border-blue-200' },
  studio: { icon: Shirt, className: 'bg-fuchsia-100 text-fuchsia-700 border-fuchsia-200' },
  pairing: { icon: Layers, className: 'bg-amber-100 text-amber-700 border-amber-200' },
  external: { icon: Bot, className: 'bg-teal-100 text-teal-700 border-teal-200' },
  replacement: { icon: RefreshCw, className: 'bg-orange-100 text-orange-700 border-orange-200' },
};

export function useOutfitTagLabel() {
  const t = useTranslations('outfits.cards');
  return (tag: OutfitTag) => t(tag);
}

interface OutfitTagBadgeProps {
  tag: OutfitTag;
  size?: 'sm' | 'md';
  onRemove?: () => void;
  removeLabel?: string;
  disabled?: boolean;
}

export function OutfitTagBadge({ tag, size = 'sm', onRemove, removeLabel, disabled }: OutfitTagBadgeProps) {
  const label = useOutfitTagLabel()(tag);
  const { icon: Icon, className } = TAG_STYLE[tag] ?? TAG_STYLE.studio;

  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-full border font-medium',
        size === 'sm' ? 'px-2 py-0.5 text-[10px]' : 'px-3 py-1 text-sm',
        className,
      )}
    >
      <Icon className={size === 'sm' ? 'h-3 w-3' : 'h-3.5 w-3.5'} />
      <span>{label}</span>
      {onRemove && (
        <button
          type="button"
          onClick={onRemove}
          disabled={disabled}
          aria-label={removeLabel}
          title={removeLabel}
          className="-mr-1 ml-0.5 inline-flex h-5 w-5 items-center justify-center rounded-full hover:bg-black/10 disabled:opacity-50"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      )}
    </span>
  );
}
