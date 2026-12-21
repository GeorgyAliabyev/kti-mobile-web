import { test, expect } from '@playwright/test';
import { seedSettings } from './helpers.mjs';

test.use({ timezoneId: 'Europe/Moscow' });

test.describe('Интерфейс: неделя, диалог, клавиатура, темы, адаптивность', () => {
  test('режим «Вся неделя»: дни, список пар, диалог с деталями, Escape и возврат фокуса', async ({ page }) => {
    await page.clock.setFixedTime(new Date('2026-12-21T06:22:30Z'));
    await seedSettings(page, { mode: 'week' });
    await page.goto('./');

    await expect(page.locator('#week-section')).toBeVisible();
    await expect(page.locator('#live-section')).toBeHidden();
    await expect(page.locator('#week-title')).toHaveText('Расписание на 21.12.2026–26.12.2026');
    const days = page.locator('#week-days section.day');
    await expect(days).toHaveCount(6);
    await expect(days.nth(0).locator('h3')).toHaveText('Понедельник, 21 декабря');
    await expect(days.nth(5).locator('h3')).toHaveText('Суббота, 26 декабря');

    // Кнопка занятия — одна кнопка с aria-haspopup=dialog и именем «Пара, предмет, время».
    const lessonBtn = page.getByRole('button', { name: 'Пара 1 История 08:40–10:05', exact: true }).first();
    await expect(lessonBtn).toHaveAttribute('aria-haspopup', 'dialog');
    await expect(lessonBtn).toContainText('История');
    await expect(lessonBtn).toContainText('08:40–10:05');
    await expect(lessonBtn).not.toContainText('Кабинет');
    await expect(lessonBtn).not.toContainText('Шапкина А.А.');
    const visibleOrder = await lessonBtn.locator('span').allTextContents();
    expect(visibleOrder.slice(0, 3)).toEqual(['Пара 1', 'История', '08:40–10:05']);

    // Открытие с клавиатуры (Enter), фокус — на заголовке диалога.
    await lessonBtn.focus();
    await page.keyboard.press('Enter');
    const dialog = page.locator('#lesson-dialog');
    await expect(dialog).toBeVisible();
    await expect(page.locator('#lesson-dialog-title')).toHaveText('История');
    await expect(page.locator('#lesson-dialog-title')).toBeFocused();
    const body = page.locator('#lesson-dialog-body');
    await expect(body).toContainText('Т-23');
    await expect(body).toContainText('Понедельник, 21.12.2026');
    await expect(body).toContainText('08:40–10:05');
    await expect(body).toContainText('Кабинет');
    await expect(body).toContainText('129');
    await expect(body).toContainText('Этаж по номеру кабинета: 1');
    await expect(body).toContainText('Шапкина А.А.');

    // Escape закрывает диалог и возвращает фокус на кнопку-инициатор.
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await expect(lessonBtn).toBeFocused();

    // Повторное открытие и закрытие кнопкой «Закрыть» — фокус тоже возвращается.
    await page.keyboard.press('Space');
    await expect(dialog).toBeVisible();
    await page.locator('#lesson-dialog-close').click();
    await expect(dialog).toBeHidden();
    await expect(lessonBtn).toBeFocused();
  });

  test('темы оформления: тёмная, светлая, как в системе; выбор переживает перезагрузку', async ({ page }) => {
    await seedSettings(page, { group: 'Т-23', theme: 'system' });
    await page.emulateMedia({ colorScheme: 'dark' });
    await page.goto('./');
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');

    await page.locator('#nav-settings').click();
    await expect(page.locator('#view-settings')).toBeVisible();
    await page.locator('input[name="theme"][value="light"]').check();
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
    await page.locator('input[name="theme"][value="dark"]').check();
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');

    await page.reload();
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
    await page.locator('#nav-settings').click();
    await expect(page.locator('input[name="theme"][value="dark"]')).toBeChecked();

    await page.locator('input[name="theme"][value="system"]').check();
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
    await page.emulateMedia({ colorScheme: 'light' });
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  });

  test('клавиатура: skip-link, видимый фокус, навигация по разделам', async ({ page }) => {
    await page.clock.setFixedTime(new Date('2026-12-21T06:22:30Z'));
    await seedSettings(page);
    await page.goto('./');
    await expect(page.locator('#live-block')).toContainText('История');

    await page.keyboard.press('Tab');
    const skip = page.locator('a.skip-link');
    await expect(skip).toBeFocused();
    const outline = await skip.evaluate((el) => {
      const s = getComputedStyle(el);
      return { style: s.outlineStyle, width: parseFloat(s.outlineWidth) };
    });
    expect(outline.style).not.toBe('none');
    expect(outline.width).toBeGreaterThanOrEqual(2);

    await page.keyboard.press('Enter');
    await expect(page.locator('#main')).toBeFocused();

    await page.locator('#nav-settings').focus();
    await page.keyboard.press('Enter');
    await expect(page.locator('#view-settings')).toBeVisible();
    await expect(page.locator('#settings-title')).toBeFocused();

    await page.locator('#settings-back').focus();
    await page.keyboard.press('Enter');
    await expect(page.locator('#view-app')).toBeVisible();
    await expect(page.locator('#app-view-title')).toBeFocused();
  });

  test('адаптивность 320–430 px: нет горизонтальной прокрутки ни в одном разделе', async ({ browser, baseURL }) => {
    for (const [width, height] of [
      [320, 568],
      [375, 667],
      [430, 932],
    ]) {
      const context = await browser.newContext({
        viewport: { width, height },
        locale: 'ru-RU',
        timezoneId: 'Europe/Moscow',
        baseURL,
      });
      const page = await context.newPage();
      const measure = async (label) => {
        const m = await page.evaluate(() => ({
          sw: document.documentElement.scrollWidth,
          iw: window.innerWidth,
        }));
        expect(m.sw, `${label} ${width}px`).toBeLessThanOrEqual(m.iw + 1);
      };

      await page.goto('./');
      await expect(page.locator('#view-disclaimer')).toBeVisible();
      await measure('дисклеймер');

      await page.evaluate(() => {
        localStorage.setItem(
          'kti.settings.v1',
          JSON.stringify({
            group: 'Т-23',
            theme: 'system',
            disclaimerAccepted: true,
            wizardDone: true,
            mode: 'week',
          }),
        );
      });
      await page.reload();
      await expect(page.locator('#week-section')).toBeVisible();
      await measure('неделя');

      await page.getByRole('button', { name: /Пара 1 / }).first().click();
      await expect(page.locator('#lesson-dialog')).toBeVisible();
      await measure('диалог');
      await page.keyboard.press('Escape');

      await page.locator('#nav-settings').click();
      await expect(page.locator('#view-settings')).toBeVisible();
      await measure('настройки');

      await context.close();
    }
  });
});
