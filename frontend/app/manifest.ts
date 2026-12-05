import type { MetadataRoute } from 'next';

// Web app manifest: the name and icon used when the app is installed to a
// phone's home screen, opening full screen without the browser bar.
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: 'Kleidy Minogue',
    short_name: 'Kleidy Minogue',
    description: 'AI-powered wardrobe management and outfit recommendations',
    start_url: '/dashboard',
    display: 'standalone',
    background_color: '#510118',
    theme_color: '#ffffff',
    icons: [
      { src: '/icon-192.png?v=2', sizes: '192x192', type: 'image/png' },
      { src: '/icon-512.png?v=2', sizes: '512x512', type: 'image/png' },
    ],
  };
}
