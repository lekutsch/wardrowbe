'use client';

import { useState } from 'react';
import { useFormatter, useTranslations } from 'next-intl';
import type { Share } from '@/lib/hooks/use-week-insights';
import { useColorLabel, useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { CLOTHING_COLORS } from '@/lib/types';
import { cn } from '@/lib/utils';

// Categorical slots in fixed order (light / dark steps of the validated chart palette); the
// rest of the week folds into "other", which is grey.
const SLOT_CLASSES = [
  'bg-[#257de0] dark:bg-[#338ced]',
  'bg-[#f47230] dark:bg-[#e76624]',
  'bg-[#00b894] dark:bg-[#00a888]',
  'bg-[#f2a600] dark:bg-[#d28e05]',
  'bg-[#ee7fac] dark:bg-[#e24d8b]',
  'bg-[#6a4ce2] dark:bg-[#9887ef]',
] as const;
const SLOT_STROKES = [
  'stroke-[#257de0] dark:stroke-[#338ced]',
  'stroke-[#f47230] dark:stroke-[#e76624]',
  'stroke-[#00b894] dark:stroke-[#00a888]',
  'stroke-[#f2a600] dark:stroke-[#d28e05]',
  'stroke-[#ee7fac] dark:stroke-[#e24d8b]',
  'stroke-[#6a4ce2] dark:stroke-[#9887ef]',
] as const;
const OTHER_CLASS = 'bg-muted-foreground/50';
const OTHER_STROKE = 'stroke-muted-foreground/50';

function slotClass(key: string, index: number) {
  return key === 'other' ? OTHER_CLASS : SLOT_CLASSES[index % SLOT_CLASSES.length];
}

function slotStroke(key: string, index: number) {
  return key === 'other' ? OTHER_STROKE : SLOT_STROKES[index % SLOT_STROKES.length];
}

function usePercent() {
  const format = useFormatter();
  return (value: number) =>
    format.number(value / 100, { style: 'percent', maximumFractionDigits: 0 });
}

/** Share of clothing types worn or planned this week, as a donut with a legend. */
export function TypeDonut({ shares }: { shares: Share[] }) {
  const t = useTranslations('dashboard.insights');
  const typeLabel = useTypeLabel();
  const percent = usePercent();
  const [active, setActive] = useState<string | null>(null);
  const label = (key: string) => (key === 'other' ? t('other') : typeLabel(key));
  const total = shares.reduce((sum, s) => sum + s.count, 0);

  const size = 120;
  const stroke = 18;
  const r = (size - stroke) / 2;
  const circumference = 2 * Math.PI * r;
  const gap = shares.length > 1 ? 2 : 0; // a 2px surface gap between segments
  let offset = 0;
  const focus = shares.find((s) => s.key === active);

  return (
    <div className="flex flex-col items-center gap-4 sm:flex-row sm:items-center" data-testid="type-donut">
      <div className="relative shrink-0" style={{ width: size, height: size }}>
        <svg viewBox={`0 0 ${size} ${size}`} className="-rotate-90" role="img" aria-label={t('typesTitle')}>
          {shares.map((s, i) => {
            const length = (s.count / total) * circumference;
            const dash = Math.max(length - gap, 0.5);
            const el = (
              <circle
                key={s.key}
                cx={size / 2}
                cy={size / 2}
                r={r}
                fill="none"
                strokeWidth={active === s.key ? stroke + 4 : stroke}
                strokeDasharray={`${dash} ${circumference - dash}`}
                strokeDashoffset={-offset}
                className={cn(
                  slotStroke(s.key, i),
                  'cursor-pointer transition-[stroke-width]',
                  active && active !== s.key && 'opacity-40'
                )}
                onMouseEnter={() => setActive(s.key)}
                onMouseLeave={() => setActive(null)}
                onClick={() => setActive(active === s.key ? null : s.key)}
              >
                <title>{`${label(s.key)}: ${percent(s.percent)} (${s.count})`}</title>
              </circle>
            );
            offset += length;
            return el;
          })}
        </svg>
        <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center text-center">
          <span className="text-lg font-semibold tabular-nums">
            {focus ? percent(focus.percent) : total}
          </span>
          <span className="max-w-[70px] truncate text-[11px] text-muted-foreground">
            {focus ? label(focus.key) : t('piecesWorn')}
          </span>
        </div>
      </div>
      <ul className="grid w-full grid-cols-2 gap-x-4 gap-y-1.5 text-xs sm:grid-cols-1">
        {shares.map((s, i) => (
          <li
            key={s.key}
            className={cn('flex min-w-0 items-center gap-2', active && active !== s.key && 'opacity-50')}
            onMouseEnter={() => setActive(s.key)}
            onMouseLeave={() => setActive(null)}
          >
            <span className={cn('h-2.5 w-2.5 shrink-0 rounded-sm', slotClass(s.key, i))} aria-hidden="true" />
            <span className="min-w-0 flex-1 truncate">{label(s.key)}</span>
            <span className="tabular-nums text-muted-foreground">{percent(s.percent)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

const HEX = new Map<string, string>(CLOTHING_COLORS.map((c) => [c.value, c.hex]));

/** Text that stays readable on a box of this colour. */
function inkFor(hex: string) {
  const n = parseInt(hex.slice(1), 16);
  const [r, g, b] = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((v) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  const luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  return luminance > 0.35 ? '#111111' : '#ffffff';
}

interface Box {
  share: Share;
  x: number;
  y: number;
  w: number;
  h: number;
}

/** Squarified treemap layout in a 0..100 x 0..100 box. */
export function squarify(shares: Share[], width = 100, height = 100): Box[] {
  const total = shares.reduce((sum, s) => sum + s.count, 0);
  if (!total) return [];
  const items = shares.map((share) => ({ share, area: (share.count / total) * width * height }));
  const boxes: Box[] = [];
  let x = 0;
  let y = 0;
  let w = width;
  let h = height;
  let row: typeof items = [];

  const worst = (r: typeof items, side: number) => {
    const sum = r.reduce((s, i) => s + i.area, 0);
    const max = Math.max(...r.map((i) => i.area));
    const min = Math.min(...r.map((i) => i.area));
    return Math.max((side * side * max) / (sum * sum), (sum * sum) / (side * side * min));
  };
  const place = (r: typeof items) => {
    const sum = r.reduce((s, i) => s + i.area, 0);
    if (w >= h) {
      const rowW = sum / h;
      let cy = y;
      for (const i of r) {
        const bh = i.area / rowW;
        boxes.push({ share: i.share, x, y: cy, w: rowW, h: bh });
        cy += bh;
      }
      x += rowW;
      w -= rowW;
    } else {
      const rowH = sum / w;
      let cx = x;
      for (const i of r) {
        const bw = i.area / rowH;
        boxes.push({ share: i.share, x: cx, y, w: bw, h: rowH });
        cx += bw;
      }
      y += rowH;
      h -= rowH;
    }
  };

  for (const item of items) {
    const side = Math.min(w, h);
    if (row.length === 0 || worst([...row, item], side) <= worst(row, side)) {
      row.push(item);
    } else {
      place(row);
      row = [item];
    }
  }
  if (row.length) place(row);
  return boxes;
}

/** The week's colours as boxes in the real garment colours, sized by how often they were worn. */
export function ColorTreemap({ shares }: { shares: Share[] }) {
  const t = useTranslations('dashboard.insights');
  const colorLabel = useColorLabel();
  const percent = usePercent();
  const boxes = squarify(shares);

  return (
    <div
      className="relative h-40 w-full overflow-hidden rounded-lg"
      role="img"
      aria-label={t('colorsTitle')}
      data-testid="color-treemap"
    >
      {boxes.map(({ share, x, y, w, h }) => {
        const hex = HEX.get(share.key) ?? '#9ca3af';
        const label = `${colorLabel(share.key)} ${percent(share.percent)}`;
        return (
          <div
            key={share.key}
            title={`${colorLabel(share.key)}: ${percent(share.percent)} (${share.count})`}
            className="absolute border-2 border-card"
            style={{
              left: `${x}%`,
              top: `${y}%`,
              width: `${w}%`,
              height: `${h}%`,
              backgroundColor: hex,
              color: inkFor(hex),
              borderRadius: 6,
              // A hairline so white and cream boxes stay visible on a light card.
              boxShadow: 'inset 0 0 0 1px rgba(0, 0, 0, 0.08)',
            }}
          >
            {w * h > 180 && (
              <span className="absolute left-1.5 top-1 max-w-[calc(100%-0.75rem)] truncate text-[11px] font-medium leading-tight">
                {label}
              </span>
            )}
          </div>
        );
      })}
    </div>
  );
}
