import { defineConfig } from 'astro/config';

// SITE_URL is the public address, for example https://example.com. The build adds the canonical link
// and the share image only when it is set, because both need a full address.
export default defineConfig({
  site: process.env.SITE_URL || undefined,
  devToolbar: { enabled: false },
  // The Content-Security-Policy in public/_headers allows scripts from files only.
  vite: { build: { assetsInlineLimit: 0 } },
});
