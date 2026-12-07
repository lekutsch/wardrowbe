import {
  BarChart3,
  Bell,
  Brain,
  CalendarDays,
  HeartHandshake,
  History,
  Home,
  Layers,
  LayoutGrid,
  ScanFace,
  ScanSearch,
  Settings,
  Shirt,
  Sparkles,
  Users,
  type LucideIcon,
} from 'lucide-react';
import { isAiRoute } from '@/lib/ai-routes';

/**
 * Family and sharing are switched off, not removed (Michael, 2026-12-06): no menu entries, no
 * feed, no family step in onboarding, no family ratings, and their pages lead to the dashboard.
 * The data and the server side stay, so setting this to true brings everything back.
 */
export const FAMILY_ENABLED = false;

const FAMILY_ROUTES = ['/dashboard/family', '/invite'];

/**
 * No scheduled suggestions (Michael, 2026-12-07): people make their outfits themselves. The
 * notifications page only set up schedules and the channels that delivered their outfits, so it
 * is switched off with them (the server no longer makes scheduled outfits). Data stays; true
 * brings the page back.
 */
export const SCHEDULED_SUGGESTIONS_ENABLED = false;

const SCHEDULE_ROUTES = ['/dashboard/notifications'];

/**
 * The history page is switched off (Michael, 2026-12-07): the calendar tab shows the same days
 * (worn and planned), fills, swaps and empties them, and rates worn outfits. The page stays in
 * the code; true brings it back.
 */
export const HISTORY_ENABLED = false;

const HISTORY_ROUTES = ['/dashboard/history'];

function isUnder(pathname: string, routes: string[]): boolean {
  return routes.some((route) => pathname === route || pathname.startsWith(route + '/'));
}

export function isFamilyRoute(pathname: string): boolean {
  return isUnder(pathname, FAMILY_ROUTES);
}

/** A page the app does not offer right now: AI pages with the AI UI off, family pages,
 * the schedules and notifications page, the history page. */
export function isHiddenRoute(pathname: string, aiUiEnabled: boolean | undefined): boolean {
  if (!FAMILY_ENABLED && isFamilyRoute(pathname)) return true;
  if (!SCHEDULED_SUGGESTIONS_ENABLED && isUnder(pathname, SCHEDULE_ROUTES)) return true;
  if (!HISTORY_ENABLED && isUnder(pathname, HISTORY_ROUTES)) return true;
  return !aiUiEnabled && isAiRoute(pathname);
}

export interface NavEntry {
  /** Key in messages/<locale>/nav.json */
  label: string;
  href: string;
  icon: LucideIcon;
}

/** The side menu (desktop sidebar and the phone's slide-in menu), in order. */
const MAIN: NavEntry[] = [
  // Same order as the bottom bar first (Michael, 2026-12-07), then the rest as before.
  { label: 'dashboard', href: '/dashboard', icon: Home },
  { label: 'calendar', href: '/dashboard/calendar', icon: CalendarDays },
  { label: 'suggestOutfit', href: '/dashboard/suggest', icon: Sparkles },
  { label: 'tryOn', href: '/dashboard/try-on', icon: ScanFace },
  { label: 'outfits', href: '/dashboard/outfits', icon: LayoutGrid },
  { label: 'wardrobe', href: '/dashboard/wardrobe', icon: Shirt },
  { label: 'scan', href: '/dashboard/scan', icon: ScanSearch },
  { label: 'pairings', href: '/dashboard/pairings', icon: Layers },
  { label: 'history', href: '/dashboard/history', icon: History },
  { label: 'familyFeed', href: '/dashboard/family/feed', icon: HeartHandshake },
  { label: 'analytics', href: '/dashboard/analytics', icon: BarChart3 },
  { label: 'aiLearning', href: '/dashboard/learning', icon: Brain },
];

const SECONDARY: NavEntry[] = [
  { label: 'family', href: '/dashboard/family', icon: Users },
  { label: 'notifications', href: '/dashboard/notifications', icon: Bell },
  { label: 'settings', href: '/dashboard/settings', icon: Settings },
];

/** The phone's bottom bar: six at most, so the labels still fit on a 320px screen. Settings
 * is in the top bar, right of the language globe (and in the menu). */
const BOTTOM: NavEntry[] = [
  { label: 'dashboard', href: '/dashboard', icon: Home },
  { label: 'calendar', href: '/dashboard/calendar', icon: CalendarDays },
  { label: 'suggest', href: '/dashboard/suggest', icon: Sparkles },
  { label: 'tryOn', href: '/dashboard/try-on', icon: ScanFace },
  { label: 'outfits', href: '/dashboard/outfits', icon: LayoutGrid },
  { label: 'wardrobe', href: '/dashboard/wardrobe', icon: Shirt },
];

function visible(entries: NavEntry[], aiUiEnabled: boolean | undefined): NavEntry[] {
  return entries.filter((entry) => !isHiddenRoute(entry.href, aiUiEnabled));
}

export function mainNavigation(aiUiEnabled: boolean | undefined): NavEntry[] {
  return visible(MAIN, aiUiEnabled);
}

export function secondaryNavigation(aiUiEnabled: boolean | undefined): NavEntry[] {
  return visible(SECONDARY, aiUiEnabled);
}

export function bottomNavigation(aiUiEnabled: boolean | undefined): NavEntry[] {
  return visible(BOTTOM, aiUiEnabled);
}

/** Whether a menu entry is the page being shown. The dashboard only matches itself. */
export function isActiveHref(pathname: string, href: string): boolean {
  if (href === '/dashboard') return pathname === '/dashboard';
  return pathname === href || pathname.startsWith(href + '/');
}
