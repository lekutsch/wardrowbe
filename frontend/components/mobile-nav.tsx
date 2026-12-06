'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { cn } from '@/lib/utils';
import { useAiUiEnabled } from '@/lib/hooks/use-features';
import { bottomNavigation, isActiveHref } from '@/lib/navigation';
import { useTranslations } from 'next-intl';

export function MobileNav() {
  const pathname = usePathname();
  const t = useTranslations('nav');
  const aiUiEnabled = useAiUiEnabled();

  const navigation = bottomNavigation(aiUiEnabled).map((e) => ({ ...e, name: t(e.label) }));

  return (
    <nav className="fixed bottom-0 left-0 right-0 z-50 border-t bg-background pb-safe lg:hidden">
      <div className="flex h-16 items-center justify-around px-1">
        {navigation.map((item) => {
          const isActive = isActiveHref(pathname, item.href);
          return (
            <Link
              key={item.name}
              href={item.href}
              className={cn(
                'flex min-w-0 flex-1 flex-col items-center gap-1 px-0.5 py-1.5 text-[11px] leading-tight min-[400px]:text-xs',
                isActive
                  ? 'text-primary'
                  : 'text-muted-foreground hover:text-foreground'
              )}
            >
              <item.icon className="h-5 w-5" aria-hidden="true" />
              {/* Six tabs share a 320px screen at worst: long labels (Kleiderschrank,
                  Einstellungen) hyphenate onto a second line instead of running into
                  their neighbours. */}
              <span className="max-w-full text-center break-words hyphens-auto line-clamp-2">
                {item.name}
              </span>
            </Link>
          );
        })}
      </div>
    </nav>
  );
}
