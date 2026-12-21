import { test, expect } from '@playwright/test';
import { acceptAndPassWizard } from './helpers.mjs';

const SUBPATH = 'http://127.0.0.1:8092/kti-mobile-web/';

test.describe('Подпапка GitHub Pages /kti-mobile-web/', () => {
  test('приложение, манифест, иконки и service worker работают из подпапки', async ({ page, context }) => {
    const failed = [];
    const badResponses = [];
    page.on('requestfailed', (req) => failed.push(`${req.url()} :: ${req.failure()?.errorText}`));
    page.on('response', (res) => {
      if (res.url().startsWith('http://127.0.0.1:8092/') && res.status() >= 400) {
        badResponses.push(`${res.status()} ${res.url()}`);
      }
    });

    await page.clock.setFixedTime(new Date('2026-12-21T06:22:30Z'));
    await page.goto(SUBPATH);
    await expect(page.locator('#view-disclaimer')).toBeVisible();
    await acceptAndPassWizard(page, { group: 'Т-23' });
    await expect(page.locator('#live-block')).toContainText('История');

    // Все публичные ресурсы открываются по относительным адресам в подпапке.
    const assets = await page.evaluate(() => {
      const href = (sel) => document.querySelector(sel)?.getAttribute('href') || '';
      return {
        manifest: href('link[rel="manifest"]'),
        icon: href('link[rel="icon"]'),
        touch: href('link[rel="apple-touch-icon"]'),
        styles: href('link[rel="stylesheet"]'),
        script: document.querySelector('script[type="module"]')?.getAttribute('src') || '',
      };
    });
    for (const rel of Object.values(assets)) {
      expect(rel.startsWith('./')).toBe(true);
      const url = new URL(rel, SUBPATH).href;
      const res = await context.request.get(url);
      expect(res.status(), url).toBe(200);
    }
    const manifest = await (await context.request.get(new URL(assets.manifest, SUBPATH).href)).json();
    expect(manifest.start_url).toBe('./');
    expect(manifest.scope).toBe('./');
    expect(manifest.display).toBe('standalone');
    for (const icon of manifest.icons) {
      expect(icon.src.startsWith('./')).toBe(true);
      const res = await context.request.get(new URL(icon.src, SUBPATH).href);
      expect(res.status()).toBe(200);
      expect(icon.sizes).toMatch(/^(192x192|512x512)$/);
    }

    const swState = await page.evaluate(async () => {
      await navigator.serviceWorker.ready;
      if (!navigator.serviceWorker.controller) {
        await new Promise((resolve) => {
          navigator.serviceWorker.addEventListener('controllerchange', resolve, { once: true });
        });
      }
      const reg = await navigator.serviceWorker.getRegistration();
      const keys = await caches.keys();
      return { scope: reg.scope, keys };
    });
    expect(swState.scope).toBe(SUBPATH);
    expect(swState.keys.some((k) => k.startsWith('kti-shell-'))).toBe(true);
    expect(failed, failed.join('\n')).toEqual([]);
    expect(badResponses, badResponses.join('\n')).toEqual([]);
  });
});
