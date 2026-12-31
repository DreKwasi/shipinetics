# The Shipinetics website

This folder holds the landing page. Astro builds it into static files, and Cloudflare Workers serves them. There is no Worker code.

The version comes from `plugin.json` in the repository root, so build inside a full clone.

## Run it

You need Node 22.12 or later.

```bash
npm ci
npm run dev
```

## Deploy it

1. Sign in: `npx wrangler@4 login`.
2. Deploy: `SITE_URL=https://example.com npm run deploy`. Use the real address of the site.

`SITE_URL` adds the canonical link and the share image. Without it, the site works, but links to it show no image.

To deploy from GitHub instead, connect the repository in Cloudflare Workers Builds. Set the root directory to `site`, the build command to `npm run build` and the deploy command to `npx wrangler@4 deploy`. Add `SITE_URL` as a build variable. Then each release that changes `plugin.json` also updates the page.

## Change it

- `PRODUCT.md` says who the page is for and what it must not claim. `DESIGN.md` has the visual rules.
- The guard replies on the page are shortened from `scripts/py/hooks.py`. When you change a reply there, change it in `src/pages/index.astro` too.
- `public/_headers` sets the Content-Security-Policy. It allows only files from the site itself. Add the host of a new script or image there.
