'use client';

import { Suspense, useEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { Camera, ImagePlus, Loader2, ScanFace, Shirt, Sparkles, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { useFormatter, useTranslations } from 'next-intl';

import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { ItemPicker } from '@/components/shared/item-picker';
import { TryOnDetailsDialog, TryOnStatusBadge } from '@/components/tryon/tryon-details-dialog';
import { TryOnPieces } from '@/components/tryon/try-on-pieces';
import { useDescribeError } from '@/lib/errors';
import { useOutfit } from '@/lib/hooks/use-outfits';
import {
  isRunning,
  useDeleteTryOnPhoto,
  useStartTryOn,
  useTryOnConfig,
  useTryOns,
  type TryOn,
  type TryOnCategory,
} from '@/lib/hooks/use-tryon';
import { MAX_PICKED_ITEMS, splitTryable, type TryOnPiece } from '@/lib/tryon-pieces';
import type { Item } from '@/lib/types';
import { cn } from '@/lib/utils';

const CATEGORIES: TryOnCategory[] = ['upper_body', 'lower_body', 'full_body'];
const ACCEPT = 'image/jpeg,image/png,image/webp,image/heic,image/heif';

function usePreview(file: File | null): string | null {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!file) {
      setUrl(null);
      return;
    }
    const next = URL.createObjectURL(file);
    setUrl(next);
    return () => URL.revokeObjectURL(next);
  }, [file]);
  return url;
}

function TryOnPageContent() {
  const t = useTranslations('tryon');
  const format = useFormatter();
  const describeError = useDescribeError();
  const router = useRouter();
  const searchParams = useSearchParams();
  const outfitId = searchParams.get('outfit') ?? undefined;

  const { data: config, isLoading: configLoading } = useTryOnConfig();
  const { data: tryOns, isLoading: listLoading } = useTryOns();
  const { data: outfit, isError: outfitMissing } = useOutfit(outfitId);
  const startTryOn = useStartTryOn();
  const deletePhoto = useDeleteTryOnPhoto();

  const [personFile, setPersonFile] = useState<File | null>(null);
  const [saveAsProfile, setSaveAsProfile] = useState(true);
  const [category, setCategory] = useState<TryOnCategory>('upper_body');
  const [garmentSource, setGarmentSource] = useState<'wardrobe' | 'upload'>('wardrobe');
  // Pieces picked from the wardrobe: one is a single garment, several are dressed together.
  const [pickedPieces, setPickedPieces] = useState<TryOnPiece[]>([]);
  const [garmentFile, setGarmentFile] = useState<File | null>(null);
  const [garmentLabel, setGarmentLabel] = useState('');
  const [includeExtras, setIncludeExtras] = useState(false);
  const [openId, setOpenId] = useState<string | null>(null);

  const personInput = useRef<HTMLInputElement>(null);
  const garmentInput = useRef<HTMLInputElement>(null);
  const personPreview = usePreview(personFile);
  const garmentPreview = usePreview(garmentFile);

  const savedPhoto = config?.profile_photo_url ?? null;
  const personSrc = personPreview ?? savedPhoto;
  const selectedIds = useMemo(() => new Set(pickedPieces.map((p) => p.id)), [pickedPieces]);
  const outfitPieces: TryOnPiece[] = useMemo(() => outfit?.items ?? [], [outfit?.items]);
  // Same switch, same rule for an outfit and for picked pieces (see TryOnPieces).
  const activePieces = outfitId ? outfitPieces : garmentSource === 'wardrobe' ? pickedPieces : [];
  const nothingToWear =
    activePieces.length > 0 && splitTryable(activePieces, includeExtras).wearable.length === 0;

  const togglePiece = (item: Item) =>
    setPickedPieces((current) => {
      if (current.some((p) => p.id === item.id)) return current.filter((p) => p.id !== item.id);
      if (current.length >= MAX_PICKED_ITEMS) {
        toast.error(t('pieces.max', { max: MAX_PICKED_ITEMS }));
        return current;
      }
      return [
        ...current,
        {
          id: item.id,
          type: item.type,
          name: item.name,
          thumbnail_url: item.thumbnail_url,
        },
      ];
    });
  const openTryOn = tryOns?.items.find((item) => item.id === openId) ?? null;
  const atLimit = !!config && config.used_today >= config.daily_limit;

  // The saved photo's category is the best first guess for the next try-on.
  useEffect(() => {
    if (config?.profile_photo_category) setCategory(config.profile_photo_category);
  }, [config?.profile_photo_category]);

  const handleStart = async () => {
    if (!personSrc) {
      toast.error(t('person.missing'));
      return;
    }
    if (!outfitId && (garmentSource === 'wardrobe' ? !pickedPieces.length : !garmentFile)) {
      toast.error(t('garment.missing'));
      return;
    }
    if (nothingToWear) {
      toast.error(t('pieces.onlyExtras'));
      return;
    }
    try {
      const created = await startTryOn.mutateAsync({
        personPhoto: personFile,
        saveAsProfilePhoto: !!personFile && saveAsProfile,
        ...(outfitId
          ? { outfitId, includeExtras }
          : garmentSource === 'wardrobe'
            ? { itemIds: pickedPieces.map((p) => p.id), includeExtras }
            : {
                garmentPhoto: garmentFile,
                garmentLabel: garmentLabel.trim() || undefined,
                category,
              }),
      });
      if (personFile && saveAsProfile) toast.success(t('person.savedToast'));
      toast.success(t('started'));
      setPersonFile(null);
      setOpenId(created.id);
    } catch (error) {
      toast.error(describeError(error, t('startError')));
    }
  };

  // A retry starts from the same choice: the same outfit or pieces and the same switch setting.
  const handleRetry = (failed: TryOn) => {
    setOpenId(null);
    setIncludeExtras(failed.include_extras);
    if (failed.outfit_id) {
      router.push(`/dashboard/try-on?outfit=${failed.outfit_id}`);
    } else if (failed.scan_id) {
      // The scanned piece lives on its scan, so it is tried again from there.
      router.push(`/dashboard/scan#scan-${failed.scan_id}`);
      return;
    } else {
      const pieces = [...failed.garments, ...failed.skipped].flatMap((g) =>
        g.item_id
          ? [
              {
                id: g.item_id,
                type: g.type ?? '',
                name: g.name,
                thumbnail_url: g.image_url,
              },
            ]
          : []
      );
      if (pieces.length) {
        if (outfitId) router.push('/dashboard/try-on');
        setGarmentSource('wardrobe');
        setPickedPieces(pieces);
      }
    }
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  if (configLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-64" />
        <Skeleton className="h-72 w-full" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">{t('title')}</h1>
        <p className="text-muted-foreground">{t('subtitle')}</p>
        {config?.enabled && (
          <p className="mt-1 text-xs text-muted-foreground">
            {t('usage', { used: config.used_today, limit: config.daily_limit })}
          </p>
        )}
      </div>

      {!config?.enabled ? (
        <Card>
          <CardContent className="flex items-start gap-3 py-6">
            <ScanFace
              className="mt-0.5 h-6 w-6 shrink-0 text-muted-foreground"
              aria-hidden="true"
            />
            <div>
              <p className="font-medium">{t('disabled.title')}</p>
              <p className="text-sm text-muted-foreground">{t('disabled.body')}</p>
            </div>
          </CardContent>
        </Card>
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {/* Person */}
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">{t('person.title')}</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="flex gap-4">
                <button
                  type="button"
                  onClick={() => personInput.current?.click()}
                  className="relative flex aspect-[3/4] w-32 shrink-0 items-center justify-center overflow-hidden rounded-lg border-2 border-dashed bg-muted/50 sm:w-40"
                >
                  {personSrc ? (
                    // eslint-disable-next-line @next/next/no-img-element -- local preview or signed URL
                    <img
                      src={personSrc}
                      alt={t('person.title')}
                      className="h-full w-full object-cover"
                    />
                  ) : (
                    <Camera className="h-8 w-8 text-muted-foreground" aria-hidden="true" />
                  )}
                </button>
                <div className="flex min-w-0 flex-col gap-2">
                  <Button variant="outline" size="sm" onClick={() => personInput.current?.click()}>
                    <ImagePlus className="mr-2 h-4 w-4" aria-hidden="true" />
                    {personSrc ? t('person.change') : t('person.upload')}
                  </Button>
                  {personFile && savedPhoto && (
                    <Button variant="ghost" size="sm" onClick={() => setPersonFile(null)}>
                      {t('person.useSaved')}
                    </Button>
                  )}
                  {!personFile && savedPhoto && (
                    <>
                      <p className="text-xs text-muted-foreground">{t('person.saved')}</p>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="justify-start px-2 text-muted-foreground"
                        disabled={deletePhoto.isPending}
                        onClick={async () => {
                          try {
                            await deletePhoto.mutateAsync();
                            toast.success(t('person.removedSaved'));
                          } catch (error) {
                            toast.error(describeError(error));
                          }
                        }}
                      >
                        <Trash2 className="mr-2 h-4 w-4" aria-hidden="true" />
                        {t('person.removeSaved')}
                      </Button>
                    </>
                  )}
                  {personFile && (
                    <label className="flex items-start gap-2 text-sm">
                      <Checkbox
                        checked={saveAsProfile}
                        onCheckedChange={(checked) => setSaveAsProfile(checked === true)}
                        className="mt-0.5"
                      />
                      <span>{t('person.saveAsProfile')}</span>
                    </label>
                  )}
                </div>
              </div>
              <input
                ref={personInput}
                type="file"
                accept={ACCEPT}
                className="hidden"
                data-testid="person-photo-input"
                onChange={(e) => {
                  setPersonFile(e.target.files?.[0] ?? null);
                  e.target.value = '';
                }}
              />
              <p className="text-xs text-muted-foreground">{t('person.tips')}</p>
              <p className="text-xs text-muted-foreground">{t('person.privacy')}</p>
            </CardContent>
          </Card>

          {/* Garment or outfit */}
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">
                {outfitId ? t('outfit.title') : t('garment.title')}
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              {outfitId ? (
                outfitMissing ? (
                  <p className="text-sm text-muted-foreground">{t('outfit.notFound')}</p>
                ) : (
                  <>
                    <p className="text-sm text-muted-foreground">{t('outfit.explain')}</p>
                    <TryOnPieces
                      pieces={outfitPieces}
                      includeExtras={includeExtras}
                      onIncludeExtrasChange={setIncludeExtras}
                    />
                    <Button variant="link" size="sm" className="px-0" asChild>
                      <Link href="/dashboard/try-on">{t('outfit.singleInstead')}</Link>
                    </Button>
                  </>
                )
              ) : (
                <>
                  <Tabs
                    value={garmentSource}
                    onValueChange={(v) => setGarmentSource(v as 'wardrobe' | 'upload')}
                  >
                    <TabsList className="grid w-full grid-cols-2">
                      <TabsTrigger value="wardrobe">
                        <Shirt className="mr-1.5 h-4 w-4" aria-hidden="true" />
                        {t('garment.fromWardrobe')}
                      </TabsTrigger>
                      <TabsTrigger value="upload">
                        <ImagePlus className="mr-1.5 h-4 w-4" aria-hidden="true" />
                        {t('garment.upload')}
                      </TabsTrigger>
                    </TabsList>
                  </Tabs>
                  {garmentSource === 'wardrobe' ? (
                    <div className="space-y-3">
                      <p className="text-xs text-muted-foreground">{t('pieces.pickHint')}</p>
                      <ItemPicker
                        selectedIds={selectedIds}
                        onToggle={togglePiece}
                        heightClass="h-[260px]"
                      />
                      <TryOnPieces
                        pieces={pickedPieces}
                        includeExtras={includeExtras}
                        onIncludeExtrasChange={setIncludeExtras}
                        onRemove={(piece) =>
                          setPickedPieces((current) => current.filter((p) => p.id !== piece.id))
                        }
                      />
                    </div>
                  ) : (
                    <div className="space-y-3">
                      <Tabs value={category} onValueChange={(v) => setCategory(v as TryOnCategory)}>
                        <TabsList className="grid w-full grid-cols-3">
                          {CATEGORIES.map((c) => (
                            <TabsTrigger key={c} value={c} className="text-xs sm:text-sm">
                              {t(`categories.${c}`)}
                            </TabsTrigger>
                          ))}
                        </TabsList>
                      </Tabs>
                      <button
                        type="button"
                        onClick={() => garmentInput.current?.click()}
                        className="flex h-32 w-full items-center justify-center overflow-hidden rounded-lg border-2 border-dashed bg-muted/50"
                      >
                        {garmentPreview ? (
                          // eslint-disable-next-line @next/next/no-img-element
                          <img src={garmentPreview} alt="" className="h-full object-contain" />
                        ) : (
                          <span className="flex items-center gap-2 text-sm text-muted-foreground">
                            <ImagePlus className="h-5 w-5" aria-hidden="true" />
                            {t('garment.uploadButton')}
                          </span>
                        )}
                      </button>
                      <input
                        ref={garmentInput}
                        type="file"
                        accept={ACCEPT}
                        className="hidden"
                        data-testid="garment-photo-input"
                        onChange={(e) => {
                          setGarmentFile(e.target.files?.[0] ?? null);
                          e.target.value = '';
                        }}
                      />
                      <Label htmlFor="garment-label" className="sr-only">
                        {t('garment.labelPlaceholder')}
                      </Label>
                      <Input
                        id="garment-label"
                        maxLength={100}
                        value={garmentLabel}
                        placeholder={t('garment.labelPlaceholder')}
                        onChange={(e) => setGarmentLabel(e.target.value)}
                      />
                    </div>
                  )}
                  <p className="text-xs text-muted-foreground">{t('garment.tips')}</p>
                </>
              )}
            </CardContent>
          </Card>

          <div className="flex flex-col items-start gap-1 lg:col-span-2">
            <Button
              size="lg"
              onClick={handleStart}
              disabled={
                startTryOn.isPending ||
                atLimit ||
                nothingToWear ||
                (outfitId !== undefined && outfitMissing)
              }
            >
              {startTryOn.isPending ? (
                <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />
              ) : (
                <Sparkles className="mr-2 h-4 w-4" aria-hidden="true" />
              )}
              {startTryOn.isPending
                ? t('starting')
                : outfitId || pickedPieces.length > 1
                  ? t('seeItOnMe')
                  : t('generate')}
            </Button>
            <p className="text-xs text-muted-foreground">{t('takesAWhile')}</p>
          </div>
        </div>
      )}

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">{t('history.title')}</h2>
        {listLoading ? (
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="aspect-[3/4] w-full" />
            ))}
          </div>
        ) : !tryOns?.items.length ? (
          <p className="text-sm text-muted-foreground">{t('history.empty')}</p>
        ) : (
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
            {tryOns.items.map((item) => {
              const thumb = item.result_image_url ?? item.person_image_url;
              const label =
                item.garments.length > 1
                  ? t('history.outfitLabel', { count: item.garments.length })
                  : item.garments[0]?.item_id
                    ? item.garments[0].label
                    : item.garments[0]?.name || t('history.customGarment');
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setOpenId(item.id)}
                  className="group overflow-hidden rounded-lg border bg-card text-left transition hover:shadow-md"
                >
                  <div className="relative aspect-[3/4] bg-muted">
                    {thumb && (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img
                        src={thumb}
                        alt={label}
                        className={cn(
                          'h-full w-full object-cover',
                          isRunning(item) && 'opacity-50'
                        )}
                      />
                    )}
                    {isRunning(item) && (
                      <Loader2
                        className="absolute left-1/2 top-1/2 h-6 w-6 -translate-x-1/2 -translate-y-1/2 animate-spin text-foreground"
                        aria-hidden="true"
                      />
                    )}
                    <div className="absolute left-2 top-2">
                      <TryOnStatusBadge status={item.status} />
                    </div>
                  </div>
                  <div className="space-y-0.5 p-2">
                    <p className="truncate text-sm font-medium capitalize">{label}</p>
                    <p className="text-xs text-muted-foreground">
                      {format.dateTime(new Date(item.created_at), {
                        dateStyle: 'medium',
                      })}
                    </p>
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </section>

      <TryOnDetailsDialog
        tryOn={openTryOn}
        onOpenChange={(open) => !open && setOpenId(null)}
        onRetry={handleRetry}
      />
    </div>
  );
}

export default function TryOnPage() {
  return (
    <Suspense fallback={null}>
      <TryOnPageContent />
    </Suspense>
  );
}
