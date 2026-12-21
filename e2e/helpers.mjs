import { expect } from '@playwright/test';

export const SETTINGS_KEY = 'kti.settings.v1';

export const DEFAULT_SETTINGS = {
  group: 'Т-23',
  theme: 'system',
  disclaimerAccepted: true,
  wizardDone: true,
  mode: 'live',
};

// Записать настройки в localStorage до загрузки страницы (как после первого запуска).
export async function seedSettings(page, overrides = {}) {
  const value = { ...DEFAULT_SETTINGS, ...overrides };
  await page.addInitScript(
    ([key, json]) => {
      try {
        if (!localStorage.getItem(key)) localStorage.setItem(key, json);
      } catch {
        /* noop */
      }
    },
    [SETTINGS_KEY, JSON.stringify(value)],
  );
}

// Перехватить schedule.json ответом маршрута.
export async function routeSchedule(page, handler) {
  await page.route('**/schedule.json', async (route) => {
    await handler(route);
  });
}

export async function routeDoc(page, doc) {
  await routeSchedule(page, (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json; charset=utf-8',
      body: JSON.stringify(doc),
    }),
  );
}

// Первый запуск: принять дисклеймер и пройти мастер до конца.
export async function acceptAndPassWizard(page, { group = 'Т-23' } = {}) {
  await expect(page.locator('#view-disclaimer')).toBeVisible();
  await page.locator('#disclaimer-accept').click();
  await expect(page.locator('#view-wizard')).toBeVisible();
  await page.getByRole('button', { name: 'Пропустить', exact: true }).click();
  await page.locator(`input[name="wizard-group"][value="${group}"]`).check();
  await page.getByRole('button', { name: 'Готово', exact: true }).click();
  await expect(page.locator('#view-app')).toBeVisible();
  await expect(page.locator('#group-select')).toHaveValue(group);
}

const SHA = 'a'.repeat(64);

export function makeEntry(overrides = {}) {
  const e = {
    groupName: 'Т-23',
    date: '2026-12-21',
    dayIndex: 1,
    dayName: 'Понедельник',
    lessonNumber: 1,
    startTime: '08:40',
    endTime: '10:05',
    timeOriginal: '8:40-10:05',
    subject: 'История',
    room: '129',
    teacher: 'Шапкина А.А.',
    subgroup: '',
    entryId: '',
    ...overrides,
  };
  if (!e.entryId) e.entryId = `${e.groupName}|${e.date}|${e.lessonNumber}|${e.subgroup}`;
  return e;
}

export function makeWeek(weekStart, weekEnd, entries, overrides = {}) {
  return {
    weekStart,
    weekEnd,
    pdfSha256: SHA,
    semanticSha256: 'b'.repeat(64),
    changedAt: '2026-12-20T15:00:00Z',
    groups: [...new Set(entries.map((e) => e.groupName))],
    entries,
    ...overrides,
  };
}

export function makeDoc(active, next = null, overrides = {}) {
  return {
    schemaVersion: 1,
    parserVersion: '1.0.0',
    sourceUrl: 'https://kalachteh.ru/schedule/schedule.pdf',
    timezone: 'Europe/Moscow',
    generatedAt: '2026-12-20T15:00:00Z',
    lastSourceCheckAt: '2026-12-20T15:00:00Z',
    lastSuccessfulSourceCheckAt: '2026-12-20T15:00:00Z',
    status: 'ACTIVE_CREATED',
    sourceStatus: 'OK',
    message: 'Тестовые данные расписания.',
    diagnostics: [],
    active,
    next,
    ...overrides,
  };
}

export const MONDAY_0922_MSK = new Date('2026-12-21T06:22:30Z');

// Раскрыть свёрнутый блок «Состояние данных» (там же кнопка «Проверить обновление»).
export async function openStatusDetails(page) {
  const details = page.locator('#status-details');
  const isOpen = await details.evaluate((node) => node.open);
  if (!isOpen) await page.locator('#status-details summary').click();
  await expect(details).toHaveAttribute('open', '');
}
