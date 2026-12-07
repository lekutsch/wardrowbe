/**
 * Links that start from a day (calendar, dashboard day cards, history) and lead to the usual
 * ways of making an outfit: the AI suggestion page and the studio. The link carries
 *
 * - `day`: the day to fill,
 * - `back`: the page the person came from, so they return there once the day is filled,
 * - `swap=1`: the person chose "Swap" for a day that already holds an outfit, so the new one
 *   replaces it without asking Cancel / Replace a second time.
 */

export interface DayLinkOptions {
  back?: string | null;
  swap?: boolean;
}

function withDayParams(path: string, day: string, { back, swap }: DayLinkOptions = {}) {
  const params = new URLSearchParams({ day });
  const safeBack = safeBackPath(back);
  if (safeBack) params.set('back', safeBack);
  if (swap) params.set('swap', '1');
  return `${path}?${params.toString()}`;
}

export function suggestHrefForDay(day: string, options?: DayLinkOptions) {
  return withDayParams('/dashboard/suggest', day, options);
}

/** The studio: a new look, saved to the Lookbook and planned for this day. */
export function studioHrefForDay(day: string, options?: DayLinkOptions) {
  return withDayParams('/dashboard/outfits/new', day, options);
}

/** Only a page inside the app counts, never another site. */
export function safeBackPath(back: string | null | undefined): string | null {
  if (!back) return null;
  if (!/^\/dashboard(?:[/?#]|$)/.test(back) || back.includes('\\')) return null;
  return back.split('#')[0];
}

/**
 * Where to go once a day was filled from a day link: back to the page it started from, opened on
 * the day that was filled (the person may have picked another day in the day sheet). A month
 * shown there moves with the day.
 */
export function dayReturnHref(back: string | null | undefined, day: string): string | null {
  const page = safeBackPath(back);
  if (!page) return null;
  const [path, query = ''] = page.split('?');
  const params = new URLSearchParams(query);
  params.set('day', day);
  if (params.has('month')) params.set('month', day.slice(0, 7));
  return `${path}?${params.toString()}`;
}

/** A day read from a page's URL, or null. */
export function dayParam(value: string | null | undefined): string | null {
  return value && /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : null;
}
