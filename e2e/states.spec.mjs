import { test, expect } from '@playwright/test';
import {
  acceptAndPassWizard,
  seedSettings,
  routeSchedule,
  routeDoc,
  makeDoc,
  makeWeek,
  makeEntry,
  MONDAY_0922_MSK,
} from './helpers.mjs';

test.use({ timezoneId: 'Europe/Moscow' });

async function waitForServiceWorkerControl(page) {
  await page.evaluate(async () => {
    await navigator.serviceWorker.ready;
    if (!navigator.serviceWorker.controller) {
      await new Promise((resolve) => {
        navigator.serviceWorker.addEventListener('controllerchange', resolve, { once: true });
      });
    }
  });
}

test.describe('Ошибки, сохранённые данные и обновление', () => {
  test.use({ serviceWorkers: 'block' });
  test('ошибка сервера: осмысленное сообщение, «Повторить» и восстановление', async ({ page }) => {
    await page.clock.setFixedTime(MONDAY_0922_MSK);
    await seedSettings(page);
    await routeSchedule(page, (route) =>
      route.fulfill({ status: 503, contentType: 'text/plain', body: 'Service Unavailable' }),
    );
    await page.goto('./');

    await expect(page.locator('#app-empty')).toBeVisible();
    await expect(page.locator('#app-empty')).toContainText('Сервер расписания временно недоступен');
    await expect(page.locator('#app-empty')).toContainText('Сохранённых данных нет');
    const retry = page.locator('#empty-retry');
    await expect(retry).toBeVisible();
    await expect(retry).toHaveText('Повторить');

    await page.unroute('**/schedule.json');
    await retry.click();
    await expect(page.locator('#app-main')).toBeVisible();
    await expect(page.locator('#group-select')).toHaveValue('Т-23');
    await expect(page.locator('#update-message')).toContainText('Проверка выполнена');
    await expect(page.locator('#live-block')).toContainText('История');
  });

  test('повреждённый JSON и несовместимая версия: кэш не затирается, ошибка понятна', async ({ page }) => {
    await page.clock.setFixedTime(MONDAY_0922_MSK);
    await seedSettings(page);
    await page.goto('./');
    await expect(page.locator('#live-block')).toContainText('История');

    // Повреждённый JSON при ручной проверке — сохранённое расписание остаётся.
    await routeSchedule(page, (route) =>
      route.fulfill({ status: 200, contentType: 'application/json', body: '{broken' }),
    );
    // Кнопка «Проверить обновление» видна сразу, без раскрытия «Состояния данных».
    await expect(page.locator('#status-details')).not.toHaveAttribute('open', '');
    await expect(page.locator('#check-update')).toBeVisible();
    await page.locator('#check-update').click();
    await expect(page.locator('#update-message')).toContainText('повреждён или не прошёл проверку');
    await expect(page.locator('#update-message')).toContainText('Показано сохранённое расписание');
    await expect(page.locator('#app-main')).toBeVisible();
    await expect(page.locator('#live-block')).toContainText('История');

    // Несовместимая версия схемы — старая версия приложения не ломается.
    const futureWeek = makeWeek('2026-12-21', '2026-12-26', [makeEntry()]);
    const futureDoc = { ...makeDoc(futureWeek), schemaVersion: 2 };
    await page.unroute('**/schedule.json');
    await routeDoc(page, futureDoc);
    await page.locator('#check-update').click();
    await expect(page.locator('#update-message')).toContainText('несовместимого формата');
    await expect(page.locator('#live-block')).toContainText('История');
  });

  test('более ранняя версия на сервере не откатывает сохранённые данные', async ({ page }) => {
    await page.clock.setFixedTime(MONDAY_0922_MSK);
    await seedSettings(page);
    await page.goto('./');
    await expect(page.locator('#live-block')).toContainText('История');

    const olderWeek = makeWeek('2026-12-21', '2026-12-26', [
      makeEntry({ subject: 'Старый предмет', entryId: 'Т-23|2026-12-21|1|' }),
    ]);
    const olderDoc = makeDoc(olderWeek, null, {
      generatedAt: '2026-12-19T10:00:00Z',
      lastSourceCheckAt: '2026-12-19T10:00:00Z',
      lastSuccessfulSourceCheckAt: '2026-12-19T10:00:00Z',
    });
    await routeDoc(page, olderDoc);
    await page.locator('#check-update').click();
    await expect(page.locator('#update-message')).toContainText('более ранняя версия данных');
    await expect(page.locator('#live-block')).toContainText('История');
    await expect(page.locator('#live-block')).not.toContainText('Старый предмет');
  });

  test('первый запуск без данных: мастер не выдумывает группы и даёт кнопку проверки', async ({ page }) => {
    await routeSchedule(page, (route) =>
      route.fulfill({ status: 503, contentType: 'text/plain', body: 'down' }),
    );
    await page.goto('./');
    await page.locator('#disclaimer-accept').click();
    await page.getByRole('button', { name: 'Пропустить', exact: true }).click();

    await expect(page.locator('#view-wizard')).toBeVisible();
    await expect(page.locator('#wizard-content')).toContainText('Список групп недоступен');
    await expect(page.locator('input[name="wizard-group"]')).toHaveCount(0);
    await expect(page.locator('#wizard-actions').getByRole('button', { name: 'Проверить обновление' })).toBeVisible();

    await page.unroute('**/schedule.json');
    await page.locator('#wizard-actions').getByRole('button', { name: 'Проверить обновление' }).click();
    await expect(page.locator('input[name="wizard-group"]').first()).toBeVisible();
  });
});

test.describe('Офлайн и обновление service worker', () => {
  test('офлайн после первого запуска: сохранённое расписание открывается из кэша', async ({ page, context }) => {
    await page.clock.setFixedTime(new Date('2026-12-20T09:00:00Z'));
    await seedSettings(page);
    await page.goto('./');
    await expect(page.locator('#live-block')).toContainText('История');
    await expect(page.locator('#status-source-check')).not.toHaveText('нет данных');
    await waitForServiceWorkerControl(page);

    await context.setOffline(true);
    await page.reload();

    await expect(page.locator('#view-app')).toBeVisible();
    await expect(page.locator('#group-select')).toHaveValue('Т-23');
    await expect(page.locator('#live-block')).toContainText('История');
    await expect(page.locator('#status-network')).toHaveText('Нет подключения');
    await expect(page.locator('#update-message')).toContainText('Показано сохранённое расписание');
    await expect(page.locator('#live-future-note')).toBeVisible();

    await context.setOffline(false);
  });

  test('обновление service worker: уведомление, обновление по кнопке, данные и группа сохраняются', async ({ page }) => {
    const fs = await import('node:fs');
    const marker = '/tmp/kti-e2e-sw-toggle';
    fs.rmSync(marker, { force: true });
    try {
      await page.clock.setFixedTime(MONDAY_0922_MSK);
      await seedSettings(page);
      await page.goto('http://127.0.0.1:8093/');
      await expect(page.locator('#live-block')).toContainText('История');
      await waitForServiceWorkerControl(page);
      await expect(page.locator('#sw-update-notice')).toBeHidden();

      // Имитируем выход новой версии service worker.
      fs.writeFileSync(marker, 'v2');
      await page.evaluate(async () => {
        const reg = await navigator.serviceWorker.getRegistration();
        await reg.update();
      });

      await expect(page.locator('#sw-update-notice')).toBeVisible();
      await expect(page.locator('#sw-update-button')).toHaveText('Обновить приложение');

      await Promise.all([
        page.waitForEvent('load'),
        page.locator('#sw-update-button').click(),
      ]);
      await expect(page.locator('#view-app')).toBeVisible();
      await expect(page.locator('#group-select')).toHaveValue('Т-23');
      await expect(page.locator('#live-block')).toContainText('История');
      await expect(page.locator('#sw-update-notice')).toBeHidden();
    } finally {
      fs.rmSync(marker, { force: true });
    }
  });
});
