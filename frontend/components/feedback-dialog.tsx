'use client';

import { useEffect, useState } from 'react';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Textarea } from '@/components/ui/textarea';
import { toast } from 'sonner';
import { useSubmitFeedback, type FeedbackSummary, type Outfit } from '@/lib/hooks/use-outfits';
import { useTranslations } from 'next-intl';
import { StarRatingInput } from '@/components/shared/star-rating';

export type FeedbackTarget = Pick<Outfit, 'id' | 'items'> & {
  feedback: Pick<FeedbackSummary, 'rating' | 'comment'> | null;
  scheduled_for?: string | null;
};

interface FeedbackDialogProps {
  outfit: FeedbackTarget;
  open: boolean;
  onClose: () => void;
}

/**
 * Rate an outfit: stars and a comment. It does not ask whether the outfit was worn: what was
 * worn on a day is set on that day (calendar), and a planned day counts as worn by itself once
 * it is over (Michael, 2026-12-06).
 */
export function FeedbackDialog({ outfit, open, onClose }: FeedbackDialogProps) {
  const t = useTranslations('suggest.feedback');
  const tc = useTranslations('common');
  const [rating, setRating] = useState(0);
  const [comment, setComment] = useState('');
  const submitFeedback = useSubmitFeedback();

  useEffect(() => {
    if (open) {
      setRating(outfit.feedback?.rating ?? 0);
      setComment(outfit.feedback?.comment ?? '');
    }
  }, [open, outfit.id, outfit.feedback]);

  const handleSubmit = async () => {
    try {
      await submitFeedback.mutateAsync({
        outfitId: outfit.id,
        feedback: {
          rating: rating > 0 ? rating : undefined,
          comment: comment.trim() || undefined,
        },
      });
      toast.success(t('submitted'));
      onClose();
    } catch {
      toast.error(t('submitError'));
    }
  };

  return (
    <Dialog open={open} onOpenChange={(isOpen) => !isOpen && onClose()}>
      <DialogContent className="max-w-md grid-cols-1">
        <DialogHeader>
          <DialogTitle>{t('rateThisOutfit')}</DialogTitle>
          <DialogDescription>{t('howDidItWork')}</DialogDescription>
        </DialogHeader>
        <div className="space-y-4 py-4">
          <div>
            <label className="text-sm font-medium mb-2 block">{t('overallRating')}</label>
            <StarRatingInput value={rating} onChange={setRating} />
          </div>
          <div>
            <label className="text-sm font-medium mb-2 block">{t('commentsOptional')}</label>
            <Textarea
              placeholder={t('commentsPlaceholder')}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
            />
          </div>
        </div>
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose}>
            {tc('cancel')}
          </Button>
          <Button
            onClick={handleSubmit}
            disabled={submitFeedback.isPending || (rating === 0 && !comment.trim())}
          >
            {submitFeedback.isPending ? t('submitting') : tc('submit')}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
