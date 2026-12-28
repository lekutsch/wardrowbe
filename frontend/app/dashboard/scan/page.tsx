'use client';

import { type ReactNode, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import {
  Camera,
  Check,
  AlertCircle,
  Copy,
  Link2,
  Minus,
  Palette,
  Plus,
  ShieldAlert,
  Loader2,
  ShoppingBag,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { toast } from 'sonner';
import { useFormatter, useTranslations } from 'next-intl';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { ScanTryOnButton, ScanTryOnPanel, useScanTryOn } from '@/components/scan/scan-try-on';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { ApiError } from '@/lib/api';
import { useDescribeError } from '@/lib/errors';
import {
  type Scan,
  type ScanPiece,
  type ScanReason,
  type ScanVerdict,
  isScanRunning,
  useBoughtScan,
  useDeleteScan,
  useScans,
  useStartScan,
} from '@/lib/hooks/use-scan';
import {
  useColorLabel,
  useFormalityLabel,
  useOccasionLabel,
  useStyleLabel,
  useTypeLabel,
} from '@/lib/hooks/use-translated-constants';
import { cn } from '@/lib/utils';

const ACCEPT = 'image/jpeg,image/png,image/webp,image/heic,image/heif';

const VERDICT_STYLE: Record<ScanVerdict, string> = {
  good_fit:
    'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-200',
  second_look:
    'border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200',
  skip:
    'border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-900 dark:bg-rose-950 dark:text-rose-200',
  already_own:
    'border-sky-200 bg-sky-50 text-sky-800 dark:border-sky-900 dark:bg-sky-950 dark:text-sky-200',
  add_more:
    'border-border bg-muted text-foreground',
};

const VERDICT_ICON = {
  good_fit: Check,
  second_look: AlertCircle,
  skip: Minus,
  already_own: Copy,
  add_more: ShoppingBag,
} as const;

function Thumb({ piece, label }: { piece: ScanPiece; label: string }) {
  return (
    <div className="h-14 w-14 shrink-0 overflow-hidden rounded-md border bg-muted">
      {piece.image_url && (
        // eslint-disable-next-line @next/next/no-img-element -- signed private URL
        <img src={piece.image_url} alt={label} className="h-full w-full object-cover" />
      )}
    </div>
  );
}

// Shop errors that a screenshot gets around: the page then offers the photo tab.
const LINK_BLOCKED_CODES = new Set(['SCAN_LINK_BLOCKED', 'SCAN_LINK_NO_PHOTO']);

function Reasons({ reasons }: { reasons: ScanReason[] }) {
  const t = useTranslations('scan.reasons');
  const colorLabel = useColorLabel();
  const styleLabel = useStyleLabel();
  const tSeason = useTranslations('settings.colorSeason');
  const text = (r: ScanReason) =>
    r.kind.startsWith('about_me') && r.note
      ? r.note
      : t(r.kind, {
          color: r.color ? colorLabel(r.color) : '',
          style: r.style ? styleLabel(r.style) : '',
          count: r.count ?? 0,
          season: r.season && tSeason.has(`types.${r.season}`) ? tSeason(`types.${r.season}`) : '',
        });
  const pros = reasons.filter((r) => r.tone === 'pro');
  const cons = reasons.filter((r) => r.tone === 'con');
  const info = reasons.filter((r) => r.tone === 'info');
  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2" data-testid="scan-reasons">
      {[
        { list: pros, title: t('pro'), Icon: Plus, tone: 'text-emerald-700 dark:text-emerald-300' },
        { list: cons, title: t('con'), Icon: Minus, tone: 'text-rose-700 dark:text-rose-300' },
        // Colour type: named, never weighed (Michael, 2026-12-07).
        { list: info, title: t('colorType'), Icon: Palette, tone: 'text-muted-foreground' },
      ]
        .filter((group) => group.list.length > 0)
        .map(({ list, title, Icon, tone }) => (
          <section key={title} className="space-y-1.5">
            <h3 className="text-sm font-medium">{title}</h3>
            <ul className="space-y-1 text-sm text-muted-foreground">
              {list.map((r, i) => (
                <li key={`${r.kind}-${i}`} className="flex items-start gap-1.5">
                  <Icon className={cn('mt-0.5 h-3.5 w-3.5 shrink-0', tone)} aria-hidden="true" />
                  <span>{text(r)}</span>
                </li>
              ))}
            </ul>
          </section>
        ))}
    </div>
  );
}

function ScanResult({ scan, tryOnButton }: { scan: Scan; tryOnButton?: ReactNode }) {
  const t = useTranslations('scan');
  const typeLabel = useTypeLabel();
  const colorLabel = useColorLabel();
  const formalityLabel = useFormalityLabel();
  const occasionLabel = useOccasionLabel();
  const describeError = useDescribeError();
  const bought = useBoughtScan();
  const pieceName = (p: ScanPiece) => p.name || typeLabel(p.type);

  if (isScanRunning(scan)) {
    return (
      <div className="flex items-center gap-2 text-sm text-muted-foreground" data-testid="scan-running">
        <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
        {t('running')}
      </div>
    );
  }
  if (scan.status === 'failed' || !scan.verdict) {
    return (
      <p className="text-sm text-muted-foreground">
        {t('failed')} {scan.error && <span className="break-words text-xs">({scan.error})</span>}
      </p>
    );
  }

  const Icon = VERDICT_ICON[scan.verdict];
  const tags = scan.tags ?? {};
  const facts = [
    tags.type && typeLabel(tags.type),
    tags.primary_color && colorLabel(tags.primary_color),
    tags.formality && formalityLabel(tags.formality),
  ].filter(Boolean);

  return (
    <div className="space-y-4" data-testid="scan-result">
      <div className={cn('flex items-start gap-3 rounded-lg border p-3', VERDICT_STYLE[scan.verdict])}>
        <Icon className="mt-0.5 h-5 w-5 shrink-0" aria-hidden="true" />
        <div>
          <p className="font-semibold" data-testid="scan-verdict">
            {t(`verdict.${scan.verdict}.title`)}
          </p>
          <p className="text-sm opacity-90">
            {t(`verdict.${scan.verdict}.body`, { count: scan.outfit_count })}
          </p>
        </div>
      </div>

      {facts.length > 0 && (
        <p className="text-sm text-muted-foreground">
          {t('detected', { what: facts.join(' · ') })}
        </p>
      )}

      {scan.reasons && scan.reasons.length > 0 && <Reasons reasons={scan.reasons} />}

      {scan.matches.length > 0 && (
        <section className="space-y-2">
          <h3 className="text-sm font-medium">{t('matches.title')}</h3>
          <ul className="space-y-2">
            {scan.matches.map((m) => (
              <li key={m.id} className="flex items-center gap-3">
                <Thumb piece={m} label={pieceName(m)} />
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium capitalize">{pieceName(m)}</p>
                  {m.label && (
                    <Badge variant="secondary" className="font-normal">
                      {t(`matches.${m.label}`)}
                    </Badge>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      {scan.verdict !== 'add_more' && (
        <section className="space-y-2">
          <h3 className="text-sm font-medium">
            {t('outfits.title', { count: scan.outfit_count })}
          </h3>
          {scan.without_shoes && (
            <p className="text-xs text-muted-foreground">{t('outfits.withoutShoes')}</p>
          )}
          {scan.outfits.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t('outfits.none')}</p>
          ) : (
            <ul className="space-y-2">
              {scan.outfits.map((o, i) => (
                <li key={i} className="flex items-center gap-2">
                  <div className="flex h-14 w-14 shrink-0 items-center justify-center rounded-md border border-dashed text-xs text-muted-foreground">
                    {t('outfits.this')}
                  </div>
                  <span className="text-muted-foreground">+</span>
                  {o.items.map((p) => (
                    <Thumb key={p.id} piece={p} label={pieceName(p)} />
                  ))}
                  <span className="ml-1 hidden text-xs text-muted-foreground sm:inline">
                    {occasionLabel(o.occasion)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {scan.gaps.length > 0 && (
        <section className="space-y-1.5">
          <h3 className="text-sm font-medium">{t('gaps.title')}</h3>
          <ul className="list-inside list-disc space-y-1 text-sm text-muted-foreground">
            {scan.gaps.map((g, i) => (
              <li key={i}>
                {g.kind === 'occasion'
                  ? t('gaps.occasion', { occasion: occasionLabel(g.occasion || ''), count: g.adds ?? 0 })
                  : g.kind === 'type'
                    ? t('gaps.type', { type: typeLabel(g.type || ''), count: g.owned ?? 0 })
                    : t('gaps.color', { color: colorLabel(g.color || '') })}
              </li>
            ))}
          </ul>
        </section>
      )}

      <p className="text-xs text-muted-foreground">
        {scan.verdict !== 'add_more' &&
          !scan.reasons?.some((r) => r.kind.startsWith('color_type')) && (
            <>
              <Link href="/dashboard/settings" className="underline">
                {t('reasons.noColorType')}
              </Link>{' '}
            </>
          )}
        {t('yourCall')}
      </p>

      <div className="flex flex-wrap gap-2">
        {scan.item_id ? (
          <Button variant="outline" asChild>
            <Link href="/dashboard/wardrobe">
              <Check className="mr-2 h-4 w-4" aria-hidden="true" />
              {t('inWardrobe')}
            </Link>
          </Button>
        ) : (
          <Button
            onClick={async () => {
              try {
                await bought.mutateAsync(scan.id);
                toast.success(t('boughtToast'));
              } catch (err) {
                toast.error(describeError(err, t('error')));
              }
            }}
            disabled={bought.isPending}
          >
            <ShoppingBag className="mr-2 h-4 w-4" aria-hidden="true" />
            {t('bought')}
          </Button>
        )}
        {tryOnButton}
      </div>
    </div>
  );
}

function ScanCard({ scan, onDelete }: { scan: Scan; onDelete: () => void }) {
  const t = useTranslations('scan');
  const format = useFormatter();
  const tryOn = useScanTryOn(scan);
  return (
    <Card data-testid="scan-card" id={`scan-${scan.id}`} className="scroll-mt-20">
      <CardContent className="grid grid-cols-1 gap-4 p-4 sm:grid-cols-[180px_minmax(0,1fr)]">
        <div className="space-y-2">
          <div className="mx-auto aspect-square w-40 overflow-hidden rounded-lg bg-muted sm:w-full">
            {scan.image_url && (
              // eslint-disable-next-line @next/next/no-img-element -- signed private URL
              <img src={scan.image_url} alt={scan.title || t('photoAlt')} className="h-full w-full object-cover" />
            )}
          </div>
          <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
            <span>
              {format.dateTime(new Date(scan.created_at), { dateStyle: 'medium', timeStyle: 'short' })}
            </span>
            <Button
              variant="ghost"
              size="icon"
              className="h-7 w-7"
              aria-label={t('delete')}
              onClick={onDelete}
            >
              <Trash2 className="h-3.5 w-3.5" />
            </Button>
          </div>
          {scan.title && <p className="line-clamp-2 text-sm font-medium">{scan.title}</p>}
        </div>
        <ScanResult
          scan={scan}
          tryOnButton={scan.verdict ? <ScanTryOnButton state={tryOn} /> : null}
        />
      </CardContent>
      <ScanTryOnPanel state={tryOn} />
    </Card>
  );
}

export default function ScanPage() {
  const t = useTranslations('scan');
  const describeError = useDescribeError();
  const { data, isLoading } = useScans();
  const start = useStartScan();
  const remove = useDeleteScan();
  const [mode, setMode] = useState<'photo' | 'link'>('photo');
  const [photo, setPhoto] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [url, setUrl] = useState('');
  const [blocked, setBlocked] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!photo) {
      setPreview(null);
      return;
    }
    const objectUrl = URL.createObjectURL(photo);
    setPreview(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [photo]);

  const ready = mode === 'photo' ? !!photo : url.trim().length > 0;
  const scans = data?.items ?? [];

  // "Try again" on the Try-On tab comes back here as #scan-<id>; the list loads after the page.
  const loaded = !!data;
  useEffect(() => {
    if (!loaded || !window.location.hash.startsWith('#scan-')) return;
    document.getElementById(window.location.hash.slice(1))?.scrollIntoView({ behavior: 'smooth' });
  }, [loaded]);

  const submit = async () => {
    try {
      await start.mutateAsync(mode === 'photo' ? { photo } : { url: url.trim() });
      setPhoto(null);
      setUrl('');
      setBlocked(false);
    } catch (err) {
      if (mode === 'link' && err instanceof ApiError && LINK_BLOCKED_CODES.has(err.code ?? '')) {
        setBlocked(true);
        return;
      }
      toast.error(describeError(err, t('error')));
    }
  };

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">{t('title')}</h1>
        <p className="text-sm text-muted-foreground">{t('subtitle')}</p>
      </div>

      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-base">{t('new')}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <Tabs value={mode} onValueChange={(v) => setMode(v as 'photo' | 'link')}>
            <TabsList className="grid w-full grid-cols-2">
              <TabsTrigger value="photo">
                <Camera className="mr-1.5 h-4 w-4" aria-hidden="true" />
                {t('photoTab')}
              </TabsTrigger>
              <TabsTrigger value="link">
                <Link2 className="mr-1.5 h-4 w-4" aria-hidden="true" />
                {t('linkTab')}
              </TabsTrigger>
            </TabsList>
          </Tabs>
          {mode === 'photo' ? (
            <div className="space-y-2">
              <button
                type="button"
                onClick={() => input.current?.click()}
                className="flex h-44 w-full items-center justify-center overflow-hidden rounded-lg border-2 border-dashed bg-muted/40 text-sm text-muted-foreground hover:bg-muted"
              >
                {preview ? (
                  // eslint-disable-next-line @next/next/no-img-element -- local preview
                  <img src={preview} alt="" className="h-full w-full object-contain" />
                ) : (
                  <span className="flex flex-col items-center gap-2">
                    <Camera className="h-6 w-6" aria-hidden="true" />
                    {t('takePhoto')}
                  </span>
                )}
              </button>
              <input
                ref={input}
                type="file"
                accept={ACCEPT}
                className="hidden"
                data-testid="scan-photo-input"
                onChange={(e) => {
                  setPhoto(e.target.files?.[0] ?? null);
                  e.target.value = '';
                }}
              />
              <p className="text-xs text-muted-foreground">{t('photoTip')}</p>
            </div>
          ) : (
            <div className="space-y-2">
              <Input
                type="url"
                inputMode="url"
                placeholder="https://"
                value={url}
                onChange={(e) => {
                  setUrl(e.target.value);
                  setBlocked(false);
                }}
                aria-label={t('linkLabel')}
              />
              {blocked ? (
                <div
                  className="space-y-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-100"
                  role="alert"
                  data-testid="scan-link-blocked"
                >
                  <p className="flex items-start gap-2 font-medium">
                    <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                    {t('blocked.title')}
                  </p>
                  <p className="opacity-90">{t('blocked.body')}</p>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      setBlocked(false);
                      setMode('photo');
                    }}
                  >
                    <Camera className="mr-1.5 h-4 w-4" aria-hidden="true" />
                    {t('blocked.usePhoto')}
                  </Button>
                </div>
              ) : (
                <p className="text-xs text-muted-foreground">{t('linkTip')}</p>
              )}
            </div>
          )}
          <Button className="w-full" disabled={!ready || start.isPending} onClick={submit}>
            {start.isPending ? (
              <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />
            ) : (
              <Sparkles className="mr-2 h-4 w-4" aria-hidden="true" />
            )}
            {t('scan')}
          </Button>
        </CardContent>
      </Card>

      {isLoading ? (
        <Skeleton className="h-48 w-full" />
      ) : scans.length === 0 ? (
        <p className="text-center text-sm text-muted-foreground">{t('empty')}</p>
      ) : (
        <div className="space-y-4">
          {scans.map((scan) => (
            <ScanCard
              key={scan.id}
              scan={scan}
              onDelete={async () => {
                try {
                  await remove.mutateAsync(scan.id);
                } catch (err) {
                  toast.error(describeError(err, t('error')));
                }
              }}
            />
          ))}
        </div>
      )}
    </div>
  );
}
