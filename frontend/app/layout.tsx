import type { Metadata, Viewport } from 'next';
import { Inter } from 'next/font/google';
import { NextIntlClientProvider } from 'next-intl';
import { getLocale, getMessages } from 'next-intl/server';
import './globals.css';
import { Providers } from './providers';
import { LOCALE_METADATA, type SupportedLocale } from '@/lib/i18n/locales';

export const dynamic = 'force-dynamic';

const inter = Inter({ subsets: ['latin', 'latin-ext'], variable: '--font-inter', display: 'swap' });

export const metadata: Metadata = {
  title: 'Kleidy Minogue',
  description: 'AI-powered wardrobe management and outfit recommendations',
  applicationName: 'Kleidy Minogue',
  // Lets "Add to Home Screen" on iPhone open it full screen like an app.
  appleWebApp: {
    capable: true,
    title: 'Kleidy Minogue',
    // iOS 26 sizes an installed web app wrongly with the opaque "default" status bar: the page
    // thinks the screen is taller than it is, so the bottom nav and the end of every page and
    // dialog sit off screen (WebKit bug 316008). With black-translucent the page fills the whole
    // screen and the layout keeps itself clear of the status bar and home indicator through the
    // safe-area insets. iOS reads this when the app is added to the Home Screen, so an existing
    // icon has to be removed and added again to pick it up.
    statusBarStyle: 'black-translucent',
  },
  icons: {
    icon: [
      { url: '/favicon.ico?v=2', sizes: 'any' },
      { url: '/icon-16.png?v=2', sizes: '16x16', type: 'image/png' },
      { url: '/icon-32.png?v=2', sizes: '32x32', type: 'image/png' },
      { url: '/icon-192.png?v=2', sizes: '192x192', type: 'image/png' },
      { url: '/icon-512.png?v=2', sizes: '512x512', type: 'image/png' },
    ],
    apple: [
      { url: '/apple-touch-icon.png?v=2', sizes: '180x180', type: 'image/png' },
    ],
  },
};

export const viewport: Viewport = {
  width: 'device-width',
  initialScale: 1,
  maximumScale: 1,
  userScalable: false,
  // Lets env(safe-area-inset-*) report the notch, Dynamic Island and home indicator.
  viewportFit: 'cover',
  themeColor: [
    { media: '(prefers-color-scheme: light)', color: '#ffffff' },
    { media: '(prefers-color-scheme: dark)', color: '#0a0a0a' },
  ],
};

export default async function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  const locale = await getLocale();
  const messages = await getMessages();

  return (
    <html lang={locale} dir={LOCALE_METADATA[locale as SupportedLocale]?.dir ?? 'ltr'} suppressHydrationWarning>
      <body className={`${inter.variable} font-sans`}>
        <NextIntlClientProvider messages={messages} locale={locale}>
          {/* Backdrop for the iOS status bar, whose text is always white in an installed app. */}
          <div aria-hidden="true" className="status-bar-backdrop" />
          <Providers>{children}</Providers>
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
