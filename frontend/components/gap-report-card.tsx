'use client';

import { useState } from 'react';
import { Minus, Plus, Settings2, Target } from 'lucide-react';
import { toast } from 'sonner';
import { useTranslations } from 'next-intl';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Skeleton } from '@/components/ui/skeleton';
import { useDescribeError } from '@/lib/errors';
import {
  type GapReport,
  type GapStatus,
  type OccasionGap,
  type OccasionSetting,
  useGapReport,
  useSetGapOccasions,
} from '@/lib/hooks/use-gap-report';
import {
  useColorLabel,
  useOccasionLabel,
  useOccasions,
  useTypeLabel,
} from '@/lib/hooks/use-translated-constants';
import { cn } from '@/lib/utils';

const STATUS_STYLE: Record<GapStatus, string> = {
  missing: 'border-red-200 bg-red-50 text-red-700 dark:border-red-900 dark:bg-red-950 dark:text-red-300',
  thin: 'border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-300',
  covered:
    'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-300',
};

export function GapStatusBadge({ status }: { status: GapStatus }) {
  const t = useTranslations('gapReport.status');
  return (
    <Badge variant="outline" className={cn('shrink-0 font-medium', STATUS_STYLE[status])}>
      {t(status)}
    </Badge>
  );
}

function OccasionRow({ gap }: { gap: OccasionGap }) {
  const t = useTranslations('gapReport');
  const occasionLabel = useOccasionLabel();
  return (
    <li className="space-y-1.5 rounded-lg border p-3" data-testid="gap-occasion">
      <div className="flex items-center justify-between gap-2">
        <p className="font-medium">{occasionLabel(gap.occasion)}</p>
        <GapStatusBadge status={gap.status} />
      </div>
      <p className="text-sm text-muted-foreground">
        {t('outfits', { count: gap.outfits })} · {t('daysPerWeek', { count: gap.days_per_week })}
      </p>
      <p className="text-xs text-muted-foreground">
        {t('counts', {
          top: gap.counts.top,
          bottom: gap.counts.bottom,
          onePiece: gap.counts.one_piece,
          shoes: gap.counts.shoes,
        })}
      </p>
      {gap.next_piece && (
        <p className="flex items-start gap-1.5 text-sm">
          <Target className="mt-0.5 h-4 w-4 shrink-0 text-primary" aria-hidden="true" />
          <span>
            {gap.next_piece_adds > 0
              ? t('nextPiece', {
                  piece: t(`slots.${gap.next_piece}`),
                  count: gap.next_piece_adds,
                })
              : t('nextPieceStart', { piece: t(`slots.${gap.next_piece}`) })}
          </span>
        </p>
      )}
    </li>
  );
}

function OccasionsDialog({
  report,
  open,
  onOpenChange,
}: {
  report: GapReport;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations('gapReport');
  const occasionLabel = useOccasionLabel();
  const featured = useOccasions();
  const describeError = useDescribeError();
  const save = useSetGapOccasions();
  const [days, setDays] = useState<Record<string, number>>(() =>
    Object.fromEntries(report.occasions.map((o) => [o.occasion, o.days_per_week]))
  );

  const options = [
    ...featured.map((o) => o.value as string),
    ...report.occasions.map((o) => o.occasion).filter((o) => !featured.some((f) => f.value === o)),
  ];
  const total = Object.values(days).reduce((sum, d) => sum + d, 0);

  const change = (occasion: string, delta: number) =>
    setDays((prev) => {
      const next = Math.min(7, Math.max(0, (prev[occasion] ?? 0) + delta));
      const copy = { ...prev };
      if (next === 0) delete copy[occasion];
      else copy[occasion] = next;
      return copy;
    });

  const handleSave = async () => {
    const occasions: OccasionSetting[] = options
      .filter((o) => days[o])
      .map((occasion) => ({ occasion, days_per_week: days[occasion] }));
    try {
      await save.mutateAsync(occasions);
      toast.success(t('setup.saved'));
      onOpenChange(false);
    } catch (err) {
      toast.error(describeError(err, t('setup.error')));
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-dialog overflow-y-auto sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t('setup.title')}</DialogTitle>
          <DialogDescription>{t('setup.body')}</DialogDescription>
        </DialogHeader>
        <ul className="space-y-2">
          {options.map((occasion) => {
            const value = days[occasion] ?? 0;
            const label = occasionLabel(occasion);
            return (
              <li key={occasion} className="flex items-center justify-between gap-3">
                <span className={cn('text-sm', value === 0 && 'text-muted-foreground')}>{label}</span>
                <div className="flex items-center gap-2">
                  <Button
                    variant="outline"
                    size="icon"
                    className="h-8 w-8"
                    disabled={value === 0}
                    aria-label={t('setup.fewer', { occasion: label })}
                    onClick={() => change(occasion, -1)}
                  >
                    <Minus className="h-3.5 w-3.5" />
                  </Button>
                  <span className="w-16 text-center text-sm tabular-nums" aria-live="polite">
                    {t('setup.days', { count: value })}
                  </span>
                  <Button
                    variant="outline"
                    size="icon"
                    className="h-8 w-8"
                    disabled={value === 7}
                    aria-label={t('setup.more', { occasion: label })}
                    onClick={() => change(occasion, 1)}
                  >
                    <Plus className="h-3.5 w-3.5" />
                  </Button>
                </div>
              </li>
            );
          })}
        </ul>
        <p className="text-xs text-muted-foreground">
          {total === 0 ? t('setup.none') : t('setup.total', { count: total })}
        </p>
        <DialogFooter>
          <Button onClick={handleSave} disabled={save.isPending}>
            {t('setup.save')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function GapReportCard() {
  const t = useTranslations('gapReport');
  const typeLabel = useTypeLabel();
  const colorLabel = useColorLabel();
  const { data: report, isLoading } = useGapReport();
  const [setupOpen, setSetupOpen] = useState(false);

  return (
    <Card data-testid="gap-report">
      <CardHeader className="flex flex-row items-start justify-between gap-3 space-y-0">
        <div className="space-y-1.5">
          <CardTitle>{t('title')}</CardTitle>
          <CardDescription>{t('description')}</CardDescription>
        </div>
        {report && (
          <Button variant="outline" size="sm" onClick={() => setSetupOpen(true)}>
            <Settings2 className="mr-1.5 h-4 w-4" aria-hidden="true" />
            {t('setup.open')}
          </Button>
        )}
      </CardHeader>
      <CardContent className="space-y-4">
        {isLoading || !report ? (
          <Skeleton className="h-28 w-full" />
        ) : (
          <>
            {!report.configured && (
              <p className="text-xs text-muted-foreground">{t('defaultHint')}</p>
            )}
            <ul className="grid grid-cols-1 gap-3 md:grid-cols-2">
              {report.occasions.map((gap) => (
                <OccasionRow key={gap.occasion} gap={gap} />
              ))}
            </ul>
            {report.missing_types.length > 0 && (
              <div className="space-y-1.5">
                <p className="text-sm font-medium">{t('missingTypes')}</p>
                <div className="flex flex-wrap gap-1.5">
                  {report.missing_types.map((m) => (
                    <Badge key={m.type} variant="secondary" className="font-normal">
                      {typeLabel(m.type)} · {m.count}
                    </Badge>
                  ))}
                </div>
              </div>
            )}
            {report.favorite_colors.length > 0 && (
              <div className="space-y-1.5">
                <p className="text-sm font-medium">{t('favoriteColors')}</p>
                <div className="flex flex-wrap gap-1.5">
                  {report.favorite_colors.map((c) => (
                    <Badge key={c.color} variant="secondary" className="font-normal">
                      {colorLabel(c.color)} · {c.count}
                    </Badge>
                  ))}
                </div>
              </div>
            )}
            <p className="text-xs text-muted-foreground">{t('footnote')}</p>
          </>
        )}
      </CardContent>
      {report && setupOpen && (
        <OccasionsDialog report={report} open={setupOpen} onOpenChange={setSetupOpen} />
      )}
    </Card>
  );
}
