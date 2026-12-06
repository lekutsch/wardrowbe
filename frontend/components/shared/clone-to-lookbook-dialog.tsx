'use client';

import { useEffect, useState } from 'react';
import { toast } from 'sonner';

import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { useCloneToLookbook } from '@/lib/hooks/use-studio';
import { useOccasionLabel } from '@/lib/hooks/use-translated-constants';
import { useDescribeError } from '@/lib/errors';
import { formatDate } from '@/lib/utils';
import { useLocale, useTranslations } from 'next-intl';

const NAME_MAX_LENGTH = 100;

interface CloneToLookbookDialogProps {
  open: boolean;
  sourceOutfitId: string;
  sourceOccasion: string;
  // The AI's headline for the look; the suggested name is "<occasion> · <headline>".
  sourceHeadline?: string | null;
  onClose: () => void;
  onSuccess?: (newOutfitId: string) => void;
}

export function CloneToLookbookDialog({
  open,
  sourceOutfitId,
  sourceOccasion,
  sourceHeadline,
  onClose,
  onSuccess,
}: CloneToLookbookDialogProps) {
  const locale = useLocale();
  const t = useTranslations('outfits.cloneToLookbook');
  const tc = useTranslations('common');
  const describeError = useDescribeError();
  const occasionLabel = useOccasionLabel();
  const [name, setName] = useState('');

  useEffect(() => {
    if (!open) return;
    const occasion = occasionLabel(sourceOccasion);
    const headline = sourceHeadline?.trim();
    setName(
      headline
        ? t('defaultNameWithHeadline', { occasion, headline }).slice(0, NAME_MAX_LENGTH).trim()
        : t('defaultName', {
            occasion,
            date: formatDate(new Date(), locale, { month: 'short', day: 'numeric' }),
          })
    );
  }, [open, sourceOccasion, sourceHeadline, occasionLabel, locale, t]);
  const clone = useCloneToLookbook(sourceOutfitId);

  const handleConfirm = async () => {
    const trimmed = name.trim();
    if (!trimmed) {
      toast.error(t('errorEmpty'));
      return;
    }
    try {
      const result = await clone.mutateAsync({ name: trimmed });
      toast.success(t('saved'));
      onSuccess?.(result.id);
      onClose();
    } catch (error) {
      toast.error(describeError(error, t('saveError')));
    }
  };

  return (
    <Dialog open={open} onOpenChange={(isOpen) => !isOpen && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>{t('title')}</DialogTitle>
          <DialogDescription>
            {t('description')}
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-2 py-2">
          <Label htmlFor="lookbook-name">{t('name')}</Label>
          <Input
            id="lookbook-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={NAME_MAX_LENGTH}
            placeholder={t('namePlaceholder')}
            autoFocus
          />
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose} disabled={clone.isPending}>
            {tc('cancel')}
          </Button>
          <Button
            onClick={handleConfirm}
            disabled={clone.isPending || !name.trim()}
          >
            {clone.isPending ? tc('saving') : tc('save')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
