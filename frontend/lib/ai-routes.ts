const AI_ROUTES = ['/dashboard/suggest', '/dashboard/try-on', '/dashboard/scan', '/dashboard/pairings', '/dashboard/learning', '/dashboard/ask'];

export function isAiRoute(pathname: string): boolean {
  return AI_ROUTES.some((route) => pathname === route || pathname.startsWith(route + '/'));
}
