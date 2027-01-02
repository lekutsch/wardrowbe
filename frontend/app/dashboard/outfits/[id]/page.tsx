'use client';

import { useState } from 'react';
import Link from 'next/link';
import Image from 'next/image';
import { useParams, useRouter } from 'next/navigation';
import { useLocale, useTranslations } from 'next-intl';
import {
  BookmarkPlus,
  Bookmark,
  CalendarPlus,
  ChevronLeft,
  Loader2,
  Pencil,
  Star,
  Trash2,
} from 'lucide-react';
import { toast } from 'sonner';

import { Alert, AlertDescription } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { OutfitTryOn } from '@/components/tryon/outfit-try-on';
import { Card, CardContent } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { LineageCard } from '@/components/shared/lineage-card';
import { CloneToLookbookDialog } from '@/components/shared/clone-to-lookbook-dialog';
import { OutfitTagBadge, useOutfitTagLabel } from '@/components/outfits/outfit-tag-badge';
import {
  OutfitSummaryStatus,
  useOutfitSummaryRefresh,
} from '@/components/outfits/outfit-summary-refresh';
import {
  useBulkDeleteOutfits,
  useDeleteOutfit,
  useOutfit,
  useOutfitGroup,
  useOutfits,
  useRemoveOutfitTag,
  type OutfitTag,
} from '@/lib/hooks/use-outfits';
import { PlanDaySheet, usePlanDayLabel } from '@/components/plans/plan-day-sheet';
import { useUserToday } from '@/lib/hooks/use-user';
import { useOutfitTitle } from '@/lib/hooks/use-outfit-title';
import { useOccasionLabel, useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { useDescribeError } from '@/lib/errors';
import { complimentTier as complimentTierOf } from '@/lib/compliment-tier';
import { formatDate, formatRelativeDate } from '@/lib/utils';

export default function OutfitDetailPage() {
  const typeLabel = useTypeLabel();
  const t = useTranslations('outfits');
  const tc = useTranslations('common');
  const describeError = useDescribeError();
  const occasionLabel = useOccasionLabel();
  const getTitle = useOutfitTitle();
  const locale = useLocale();
  const router = useRouter();
  const params = useParams<{ id: string }>();
  const outfitId = params?.id;

  const { data: outfit, isLoading } = useOutfit(outfitId);
  const deleteMutation = useDeleteOutfit();
  const deleteGroupMutation = useBulkDeleteOutfits();
  const { data: group } = useOutfitGroup(outfitId);
  const removeTagMutation = useRemoveOutfitTag();
  const tagLabel = useOutfitTagLabel();
  const getUserToday = useUserToday();
  const tp = useTranslations('plans');
  const planDayLabel = usePlanDayLabel();
  const [planOpen, setPlanOpen] = useState(false);

  const [cloneDialogOpen, setCloneDialogOpen] = useState(false);
  const summary = useOutfitSummaryRefresh(outfitId, !!outfit?.summary_stale);

  const isTemplate =
    outfit !== undefined && outfit !== null && outfit.scheduled_for === null;
  const isWorn = !!outfit?.feedback?.worn_at;

  const { data: wearInstancesData } = useOutfits(
    isTemplate && outfitId ? { cloned_from_outfit_id: outfitId } : {},
    1,
    10
  );

  if (isLoading || !outfit) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-64" />
        <Skeleton className="h-64" />
      </div>
    );
  }

  // Opened from its card, the outfit is every record with the same items, so deleting it
  // deletes all of them. Opened from one day (for example the calendar), only that day goes.
  const groupIds = group?.members.map((m) => m.id) ?? [];
  const deletesGroup = groupIds.length > 1 && group?.representative_id === outfit.id;
  // Plans follow a record with the same items; they go only when no such record is left.
  const plannedDays = group?.planned_days ?? [];
  const plannedLabel = plannedDays.map(planDayLabel).join(', ');
  const dropsPlans = plannedDays.length > 0 && (deletesGroup || groupIds.length <= 1);
  const withPlanWarning = (message: string) =>
    dropsPlans ? `${tp('deleteWarning', { days: plannedLabel })}\n\n${message}` : message;

  // The days this look was worn: dated copies made from this lookbook entry, plus every other
  // worn record with the same items (an AI suggestion worn before it was saved, a logged day).
  // The card's "Worn" tag counts the same records, so the two never disagree.
  const wearEntries: { id: string; date: string | null; rating: number | null }[] = [];
  if (isTemplate && wearInstancesData) {
    const seen = new Set<string>();
    for (const wear of wearInstancesData.outfits) {
      seen.add(wear.id);
      wearEntries.push({
        id: wear.id,
        date: wear.scheduled_for,
        rating: wear.feedback?.rating ?? null,
      });
    }
    for (const member of group?.members ?? []) {
      if (member.id === outfit.id || seen.has(member.id) || !member.tags.includes('worn')) continue;
      seen.add(member.id);
      wearEntries.push({
        id: member.id,
        date: member.worn_at ?? member.scheduled_for,
        rating: null,
      });
    }
    wearEntries.sort((a, b) => (b.date ?? '').localeCompare(a.date ?? ''));
  }
  const wearTotal = wearInstancesData
    ? wearInstancesData.total + wearEntries.length - wearInstancesData.outfits.length
    : 0;

  const handleRemoveTag = async (tag: OutfitTag) => {
    if (!group) return;
    const wornCount = group.members.filter((m) => m.tags.includes('worn')).length;
    const message =
      tag === 'worn'
        ? t('tags.removeWornConfirm', { tag: tagLabel(tag), count: wornCount })
        : tag === 'planned'
          ? t('tags.removePlannedConfirm', {
              tag: tagLabel(tag),
              count: group.planned_days?.length ?? 0,
            })
          : t('tags.removeConfirm', { tag: tagLabel(tag) });
    if (!confirm(message)) return;
    try {
      const remaining = await removeTagMutation.mutateAsync({ outfitId: outfit.id, tag });
      toast.success(t('tags.removed'));
      if (!remaining.members.some((m) => m.id === outfit.id)) {
        router.replace(`/dashboard/outfits/${remaining.representative_id}`);
      }
    } catch (error) {
      toast.error(describeError(error, t('tags.removeError')));
    }
  };

  const handleDelete = async () => {
    if (deletesGroup) {
      if (!confirm(withPlanWarning(t('detail.deleteGroupConfirm', { count: groupIds.length }))))
        return;
      try {
        const result = await deleteGroupMutation.mutateAsync({ outfit_ids: groupIds });
        if (result.failed > 0) throw new Error('partial delete');
        toast.success(t('detail.deleted'));
        router.push('/dashboard/outfits');
      } catch (error) {
        toast.error(describeError(error, t('detail.deleteError')));
      }
      return;
    }
    if (!confirm(withPlanWarning(t('detail.deleteConfirm')))) return;
    try {
      await deleteMutation.mutateAsync(outfit.id);
      toast.success(t('detail.deleted'));
      router.push('/dashboard/outfits');
    } catch (error) {
      toast.error(describeError(error, t('detail.deleteError')));
    }
  };

  const title = getTitle(outfit);

  return (
    <div className="space-y-6 max-w-4xl mx-auto">
      <div className="flex items-center justify-between gap-4">
        <Button variant="ghost" size="sm" asChild>
          <Link href="/dashboard/outfits">
            <ChevronLeft className="h-4 w-4 mr-1" />
            {t('detail.backToOutfits')}
          </Link>
        </Button>
      </div>

      <div>
        <h1 className="text-2xl font-bold tracking-tight capitalize">{title}</h1>
        <div className="flex flex-wrap items-center gap-2 mt-2">
          <Badge variant="outline" className="capitalize">
            {occasionLabel(outfit.occasion)}
          </Badge>
          <span className="text-sm text-muted-foreground">
            {outfit.scheduled_for
              ? formatRelativeDate(outfit.scheduled_for, locale, getUserToday())
              : t('detail.lookbookTemplate')}
          </span>
          {plannedDays.length > 0 && (
            <Badge
              variant="outline"
              data-testid="planned-days"
              className="border-dashed border-green-300 bg-green-50 text-green-700"
            >
              <Bookmark className="h-3 w-3 mr-1" aria-hidden="true" />
              {tp('plannedFor', { days: plannedLabel })}
            </Badge>
          )}
        </div>

        {/* AI reasoning */}
        {((outfit.name && outfit.reasoning) ||
          (outfit.highlights && outfit.highlights.length > 0)) && (
          <div
            className={`mt-2 space-y-1.5 text-xs flex-1 transition-opacity ${
              summary.refreshing ? 'opacity-50' : ''
            }`}
          >
            {outfit.name && outfit.reasoning && outfit.reasoning !== outfit.name && (
              <p className="font-medium text-foreground break-words">{outfit.reasoning}</p>
            )}
            {outfit.highlights && outfit.highlights.length > 0 && (
              <ul className="space-y-0.5">
                {outfit.highlights.slice(0, 3).map((highlight, index) => (
                  <li key={index} className="flex items-start gap-1.5 text-muted-foreground">
                    <span className="text-primary">•</span>
                    <span>{highlight}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        {/* Styling tip */}
        {outfit.style_notes && (
          <div
            className={`mt-2 p-2 bg-muted rounded border text-xs transition-opacity ${
              summary.refreshing ? 'opacity-50' : ''
            }`}
          >
            <p className="text-muted-foreground">
              <span className="font-medium text-foreground">{t('detail.stylingTip')}</span>{' '}
              {outfit.style_notes}
            </p>
          </div>
        )}

        {(outfit.summary_stale || summary.refreshing) && (
          <OutfitSummaryStatus
            refreshing={summary.refreshing}
            error={summary.error}
            hasText={
              !!outfit.reasoning || !!outfit.style_notes || (outfit.highlights?.length ?? 0) > 0
            }
            onRetry={summary.retry}
          />
        )}

      </div>

      {group && group.tags.length > 0 && (
        <Card>
          <CardContent className="p-4">
            <h2 className="text-sm font-semibold text-muted-foreground mb-3 uppercase tracking-wide">
              {t('tags.title')}
            </h2>
            <div className="flex flex-wrap gap-2">
              {group.tags.map((tag) => (
                <OutfitTagBadge
                  key={tag}
                  tag={tag}
                  size="md"
                  onRemove={group.tags.length > 1 ? () => handleRemoveTag(tag) : undefined}
                  removeLabel={t('tags.remove', { tag: tagLabel(tag) })}
                  disabled={removeTagMutation.isPending}
                />
              ))}
              {complimentTierOf(group.compliment_count) && (
                <span
                  className={`foil-badge tier-${complimentTierOf(group.compliment_count)} inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-bold`}
                  data-testid="outfit-detail-compliments"
                >
                  <span aria-hidden="true">❤️‍🔥</span>
                  {t('cards.complimentCount', { count: group.compliment_count ?? 0 })}
                </span>
              )}
            </div>
          </CardContent>
        </Card>
      )}

      <LineageCard outfit={outfit} />

      <Card>
        <CardContent className="p-4">
          <h2 className="text-sm font-semibold text-muted-foreground mb-3 uppercase tracking-wide">
            {t('detail.items', { count: outfit.items.length })}
          </h2>
          <div className="grid grid-cols-3 sm:grid-cols-4 md:grid-cols-5 gap-3">
            {outfit.items.map((item) => (
              <Link
                key={item.id}
                href={`/dashboard/wardrobe?item=${item.id}`}
                className="group"
              >
                <div className="relative aspect-square rounded-lg overflow-hidden border bg-muted">
                  {item.thumbnail_url || item.image_url ? (
                    <Image
                      src={(item.thumbnail_url || item.image_url)!}
                      alt={item.name || typeLabel(item.type)}
                      fill
                      className="object-cover transition-transform group-hover:scale-105"
                      sizes="(max-width: 640px) 33vw, 20vw"
                    />
                  ) : (
                    <div className="w-full h-full flex items-center justify-center">
                      <span className="text-xs text-muted-foreground">
                        {typeLabel(item.type)}
                      </span>
                    </div>
                  )}
                </div>
                <p className="text-xs text-muted-foreground mt-1 truncate">
                  {item.name || typeLabel(item.type)}
                </p>
              </Link>
            ))}
          </div>
        </CardContent>
      </Card>

      <div className="flex flex-wrap gap-2">
        {outfit.items.length > 0 && (
          <Button onClick={() => setPlanOpen(true)}>
            <CalendarPlus className="h-4 w-4 mr-2" />
            {tp('wearOrPlan')}
          </Button>
        )}
        {planOpen && (
          <PlanDaySheet
            open
            onOpenChange={setPlanOpen}
            outfit={outfit}
            initialDay={outfit.scheduled_for ?? undefined}
          />
        )}
        {!isTemplate && (
          <Button variant="outline" onClick={() => setCloneDialogOpen(true)}>
            <BookmarkPlus className="h-4 w-4 mr-2" />
            {t('detail.saveToLookbook')}
          </Button>
        )}
        {!isWorn && (
          <Button variant="outline" asChild>
            <Link href={`/dashboard/outfits/new?edit=${outfit.id}`}>
              <Pencil className="h-4 w-4 mr-2" />
              {tc('edit')}
            </Link>
          </Button>
        )}
        <OutfitTryOn outfitId={outfit.id} />
        <Button
          variant="outline"
          className="text-destructive hover:text-destructive"
          onClick={handleDelete}
          disabled={deleteMutation.isPending || deleteGroupMutation.isPending}
        >
          <Trash2 className="h-4 w-4 mr-2" />
          {tc('delete')}
        </Button>
      </div>

      {isTemplate && wearInstancesData && wearTotal > 0 && (
        <Card>
          <CardContent className="p-4">
            <h2 className="text-sm font-semibold text-muted-foreground mb-3 uppercase tracking-wide">
              {t('detail.wornCount', { count: wearTotal })}
            </h2>
            <div className="space-y-2">
              {wearEntries.map((wear) => (
                <Link
                  key={wear.id}
                  href={`/dashboard/outfits/${wear.id}`}
                  className="flex items-center justify-between rounded-lg border px-3 py-2 hover:bg-muted/50"
                >
                  <span className="text-sm">
                    {wear.date
                      ? formatDate(wear.date, locale, {
                          month: 'short',
                          day: 'numeric',
                          year: 'numeric',
                        })
                      : t('detail.undated')}
                  </span>
                  {wear.rating && (
                    <div className="flex items-center gap-1 text-xs text-muted-foreground">
                      <Star className="h-3 w-3 fill-yellow-400 text-yellow-400" />
                      {wear.rating}
                    </div>
                  )}
                </Link>
              ))}
            </div>
            {wearInstancesData.has_more && (
              <Button variant="link" size="sm" asChild className="mt-2 px-0">
                <Link href={`/dashboard/outfits?filter=worn&cloned_from=${outfit.id}`}>
                  {t('detail.seeAll')}
                </Link>
              </Button>
            )}
          </CardContent>
        </Card>
      )}

      {isTemplate && wearInstancesData && wearTotal === 0 && (
        <Alert className="border-muted">
          <AlertDescription className="text-sm text-muted-foreground">
            {t('detail.notWornYet')}
          </AlertDescription>
        </Alert>
      )}

      {!isTemplate && (
        <CloneToLookbookDialog
          open={cloneDialogOpen}
          sourceOutfitId={outfit.id}
          sourceOccasion={outfit.occasion}
          sourceHeadline={outfit.reasoning}
          onClose={() => setCloneDialogOpen(false)}
          onSuccess={(newId) => router.push(`/dashboard/outfits/${newId}`)}
        />
      )}
    </div>
  );
}
