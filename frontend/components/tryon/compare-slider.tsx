'use client';

import { useCallback, useRef, useState } from 'react';
import { ChevronsLeftRight } from 'lucide-react';
import { cn } from '@/lib/utils';

interface CompareSliderProps {
  beforeSrc: string;
  afterSrc: string;
  beforeLabel: string;
  afterLabel: string;
  sliderLabel: string;
  className?: string;
  /** Tallest the frame may get, as a CSS length; the width follows the photo's shape. */
  maxHeight?: string;
}

// By default 80% of the visible screen.
const MAX_HEIGHT = '80dvh';

/** Before/after comparison: drag (or use the arrow keys) to reveal the original on the left. */
export function CompareSlider({
  beforeSrc,
  afterSrc,
  beforeLabel,
  afterLabel,
  sliderLabel,
  className,
  maxHeight = MAX_HEIGHT,
}: CompareSliderProps) {
  const [position, setPosition] = useState(50);
  const [aspect, setAspect] = useState<number | null>(null);
  const ratio = aspect ?? 3 / 4;
  const containerRef = useRef<HTMLDivElement>(null);
  const dragging = useRef(false);

  const moveTo = useCallback((clientX: number) => {
    const box = containerRef.current?.getBoundingClientRect();
    if (!box || box.width === 0) return;
    const percent = ((clientX - box.left) / box.width) * 100;
    setPosition(Math.min(100, Math.max(0, percent)));
  }, []);

  return (
    // The wrapper is a plain block with the parent's full width. Placed straight into a grid (as
    // in a dialog), the frame's percentage width and aspect ratio were resolved after the grid
    // row was sized, so the photo spilled over the details and the delete button below it.
    <div className="w-full min-w-0">
      <div
        ref={containerRef}
        data-testid="compare-slider"
        className={cn(
          // pan-y: a vertical swipe on the photo scrolls the page or dialog; only a sideways drag
          // moves the slider. The frame is capped at 80% of the screen height (width follows the
          // photo's shape), so there is always room above and below it to scroll.
          'relative mx-auto cursor-ew-resize touch-pan-y select-none overflow-hidden rounded-xl bg-muted',
          className
        )}
        style={{
          aspectRatio: String(ratio),
          width: `min(100%, calc(${maxHeight} * ${ratio}))`,
        }}
        onPointerDown={(e) => {
          dragging.current = true;
          // A finger may be starting a scroll, so touch waits for a move or a tap; the browser
          // cancels the pointer when it turns into a vertical scroll.
          if (e.pointerType === 'touch') return;
          e.currentTarget.setPointerCapture?.(e.pointerId);
          moveTo(e.clientX);
        }}
        onPointerMove={(e) => {
          if (dragging.current) moveTo(e.clientX);
        }}
        onPointerUp={(e) => {
          if (dragging.current && e.pointerType === 'touch') moveTo(e.clientX);
          dragging.current = false;
        }}
        onPointerCancel={() => {
          dragging.current = false;
        }}
      >
        {/* eslint-disable-next-line @next/next/no-img-element -- signed private URLs, not optimisable */}
        <img
          src={afterSrc}
          alt={afterLabel}
          draggable={false}
          className="absolute inset-0 h-full w-full object-cover"
        />
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={beforeSrc}
          alt={beforeLabel}
          draggable={false}
          onLoad={(e) => {
            const img = e.currentTarget;
            if (img.naturalWidth && img.naturalHeight)
              setAspect(img.naturalWidth / img.naturalHeight);
          }}
          className="absolute inset-0 h-full w-full object-cover"
          style={{ clipPath: `inset(0 ${100 - position}% 0 0)` }}
        />

        <span className="pointer-events-none absolute left-3 top-3 rounded-full bg-black/60 px-2.5 py-1 text-xs font-medium text-white">
          {beforeLabel}
        </span>
        <span className="pointer-events-none absolute right-3 top-3 rounded-full bg-black/60 px-2.5 py-1 text-xs font-medium text-white">
          {afterLabel}
        </span>

        <div
          className="pointer-events-none absolute inset-y-0 w-0.5 -translate-x-1/2 bg-white shadow"
          style={{ left: `${position}%` }}
        >
          <div className="absolute left-1/2 top-1/2 flex h-10 w-10 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full bg-white text-foreground shadow-lg">
            <ChevronsLeftRight className="h-5 w-5 text-neutral-800" aria-hidden="true" />
          </div>
        </div>

        <input
          type="range"
          min={0}
          max={100}
          step={1}
          value={Math.round(position)}
          aria-label={sliderLabel}
          onChange={(e) => setPosition(Number(e.target.value))}
          // Keyboard only: as a full-size touch target the range input grabbed every swipe on
          // iOS, so the frame's own pointer handlers do the dragging.
          className="peer pointer-events-none absolute inset-0 h-full w-full opacity-0"
        />
      </div>
    </div>
  );
}
