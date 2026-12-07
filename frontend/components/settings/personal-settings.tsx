'use client';

import { useTranslations } from 'next-intl';
import { Badge } from '@/components/ui/badge';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  COLOR_SEASON_FAMILIES,
  COLOR_SEASONS,
  findColorSeason,
  type ColorSeasonFamily,
} from '@/lib/color-seasons';
import { useClothingColors } from '@/lib/hooks/use-translated-constants';

// Mirrors backend ABOUT_ME_MAX (app/utils/personal_context.py).
export const ABOUT_ME_MAX = 1000;

const NONE = 'none';

function ColorSwatches({ label, colors }: { label: string; colors: readonly string[] }) {
  const clothingColors = useClothingColors();
  return (
    <div className="space-y-1">
      <p className="text-xs font-medium text-muted-foreground">{label}</p>
      <div className="flex flex-wrap gap-1">
        {colors.map((value) => {
          const info = clothingColors.find((c) => c.value === value);
          return (
            <Badge key={value} variant="secondary" className="gap-1">
              <span
                className="h-2.5 w-2.5 rounded-full border border-muted-foreground/20"
                style={{ backgroundColor: info?.hex }}
                aria-hidden="true"
              />
              {info?.name ?? value}
            </Badge>
          );
        })}
      </div>
    </div>
  );
}

/** Colour type (Farbtyp) as type (season) and subtype (Michael, 2026-12-07). One value is
 * stored: the subtype, or the season itself for "general". Information for the AI only. */
export function ColorTypePicker({
  value,
  onChange,
}: {
  value: string | null | undefined;
  onChange: (value: string | null) => void;
}) {
  const t = useTranslations('settings.colorSeason');
  const season = findColorSeason(value);
  const family = season?.family;
  const subtypes = family ? COLOR_SEASONS.filter((s) => s.family === family) : [];

  return (
    <div className="space-y-4" data-testid="color-type-picker">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor="color-type">{t('typeLabel')}</Label>
          <Select
            value={family ?? NONE}
            onValueChange={(v) => onChange(v === NONE ? null : v)}
          >
            <SelectTrigger id="color-type" data-testid="color-type-select">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={NONE}>{t('none')}</SelectItem>
              {COLOR_SEASON_FAMILIES.map((f: ColorSeasonFamily) => (
                <SelectItem key={f} value={f}>
                  {t(`families.${f}`)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="space-y-2">
          <Label htmlFor="color-subtype">{t('subtypeLabel')}</Label>
          <Select
            value={season?.value ?? NONE}
            onValueChange={(v) => onChange(v)}
            disabled={!family}
          >
            <SelectTrigger id="color-subtype" data-testid="color-subtype-select">
              <SelectValue placeholder={t('pickTypeFirst')} />
            </SelectTrigger>
            <SelectContent>
              {!family && <SelectItem value={NONE}>{t('pickTypeFirst')}</SelectItem>}
              {subtypes.map((s) => (
                <SelectItem key={s.value} value={s.value}>
                  {s.value === s.family ? t('general') : t(`types.${s.value}`)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>
      {season && (
        <div className="space-y-3">
          <ColorSwatches label={t('flattering')} colors={season.flattering} />
          <ColorSwatches label={t('lessFlattering')} colors={season.unflattering} />
        </div>
      )}
      <p className="text-xs text-muted-foreground">{t('hint')}</p>
    </div>
  );
}

/** "What you should know about me": free text that goes into every AI prompt. */
export function AboutMeField({
  value,
  onChange,
}: {
  value: string | null | undefined;
  onChange: (value: string | null) => void;
}) {
  const t = useTranslations('settings.aboutMe');
  const text = value ?? '';
  return (
    <div className="space-y-2">
      <Label htmlFor="about-me" className="sr-only">
        {t('title')}
      </Label>
      <Textarea
        id="about-me"
        data-testid="about-me"
        value={text}
        maxLength={ABOUT_ME_MAX}
        rows={4}
        placeholder={t('placeholder')}
        onChange={(e) => onChange(e.target.value)}
      />
      <p className="text-right text-xs tabular-nums text-muted-foreground">
        {t('counter', { count: text.length, max: ABOUT_ME_MAX })}
      </p>
    </div>
  );
}
