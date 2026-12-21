import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { seedSettings } from './helpers.mjs';

const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

async function runAxe(page, label) {
  const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  const summary = results.violations.map((v) => ({
    id: v.id,
    impact: v.impact,
    help: v.help,
    nodes: v.nodes.slice(0, 4).map((n) => ({ target: n.target, summary: n.failureSummary })),
  }));
  expect(summary, `axe: ${label}`).toEqual([]);
}

test.use({ timezoneId: 'Europe/Moscow' });

test.describe('Доступность (автоматически: axe-core + структура)', () => {
  test('дисклеймер и шаги мастера', async ({ page }) => {
    await page.goto('./');
    await expect(page.locator('#view-disclaimer')).toBeVisible();
    await runAxe(page, 'дисклеймер');

    await page.locator('#disclaimer-accept').click();
    await expect(page.locator('#view-wizard')).toBeVisible();
    await runAxe(page, 'мастер: курс');

    await page.locator('input[name="wizard-course"][value="2"]').check();
    await page.getByRole('button', { name: 'Далее', exact: true }).click();
    await runAxe(page, 'мастер: специальность');

    await page.getByRole('button', { name: 'Назад', exact: true }).click();
    await page.getByRole('button', { name: 'Пропустить', exact: true }).click();
    await expect(page.locator('input[name="wizard-group"]').first()).toBeVisible();
    await runAxe(page, 'мастер: группа');
  });

  test('основной экран, вся неделя, диалог и настройки; тёмная тема', async ({ page }) => {
    await page.clock.setFixedTime(new Date('2026-12-21T06:22:30Z'));
    await seedSettings(page);
    await page.goto('./');
    await expect(page.locator('#live-block')).toContainText('История');
    await runAxe(page, 'экран «Сейчас»');

    const structure = await page.evaluate(() => ({
      lang: document.documentElement.lang,
      h1: document.querySelectorAll('h1').length,
      landmarks: {
        main: document.querySelectorAll('main').length,
        nav: document.querySelectorAll('nav').length,
      },
      inlineHandlers: document.querySelectorAll('[onclick],[onchange],[onkeydown]').length,
      positiveTabindex: [...document.querySelectorAll('[tabindex]')].filter(
        (el) => Number(el.getAttribute('tabindex')) > 0,
      ).length,
      unlabeledImages: [...document.querySelectorAll('img')].filter(
        (img) => !img.hasAttribute('alt') || !img.getAttribute('alt').trim(),
      ).length,
      emptyButtons: [...document.querySelectorAll('button')].filter(
        (b) => !(b.textContent || '').trim() && !b.getAttribute('aria-label'),
      ).length,
      csp: Boolean(document.querySelector('meta[http-equiv="Content-Security-Policy"]')),
    }));
    expect(structure).toEqual({
      lang: 'ru',
      h1: 1,
      landmarks: { main: 1, nav: 1 },
      inlineHandlers: 0,
      positiveTabindex: 0,
      unlabeledImages: 0,
      emptyButtons: 0,
      csp: true,
    });

    // «Проверить обновление» — отдельная видимая кнопка, не внутри свёрнутого блока.
    await expect(page.locator('#status-details')).not.toHaveAttribute('open', '');
    await expect(page.locator('#check-update')).toBeVisible();
    await expect(page.locator('#status-details #check-update')).toHaveCount(0);

    await page.locator('#status-details summary').click();
    await expect(page.locator('#status-details')).toHaveAttribute('open', '');
    await runAxe(page, 'состояние данных');
    await page.locator('#status-details summary').click();

    await page.locator('#mode-toggle').click();
    await expect(page.locator('#week-section')).toBeVisible();
    await runAxe(page, 'режим «Вся неделя»');

    await page.getByRole('button', { name: /Пара 1 / }).first().click();
    await expect(page.locator('#lesson-dialog')).toBeVisible();
    await runAxe(page, 'диалог занятия');
    await page.keyboard.press('Escape');

    await page.locator('#nav-settings').click();
    await expect(page.locator('#view-settings')).toBeVisible();
    await runAxe(page, 'настройки');

    await page.locator('input[name="theme"][value="dark"]').check();
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
    await runAxe(page, 'настройки, тёмная тема');

    await page.locator('#settings-back').click();
    await expect(page.locator('#view-app')).toBeVisible();
    await runAxe(page, 'вся неделя, тёмная тема');

    await page.locator('#mode-toggle').click();
    await expect(page.locator('#live-section')).toBeVisible();
    await runAxe(page, 'экран «Сейчас», тёмная тема');
  });
});
