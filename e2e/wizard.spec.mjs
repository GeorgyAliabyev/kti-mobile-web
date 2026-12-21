import { test, expect } from '@playwright/test';
import { acceptAndPassWizard, seedSettings } from './helpers.mjs';

test.describe('Первый запуск и мастер настройки группы', () => {
  test('дисклеймер → мастер: 2 курс + 09.02.07 → Т-23; выбор сохраняется после перезагрузки', async ({ page }) => {
    await page.goto('./');
    await expect(page.locator('#view-disclaimer')).toBeVisible();
    await expect(page.locator('#disclaimer-body')).toContainText('независимое неофициальное приложение');
    await expect(page.locator('#disclaimer-body')).not.toBeEmpty();

    await page.locator('#disclaimer-accept').click();
    await expect(page.locator('#view-wizard')).toBeVisible();
    await expect(page.locator('#wizard-progress')).toContainText('Шаг 1 из 3');

    // Далее без выбора курса — понятная ошибка, фокус на первом варианте.
    await page.getByRole('button', { name: 'Далее', exact: true }).click();
    await expect(page.locator('#wizard-error')).toHaveText('Выберите курс обучения.');
    await expect(page.locator('input[name="wizard-course"][value="1"]')).toBeFocused();

    await page.locator('input[name="wizard-course"][value="2"]').check();
    await page.getByRole('button', { name: 'Далее', exact: true }).click();
    await expect(page.locator('#wizard-progress')).toContainText('Шаг 2 из 3');
    await expect(page.locator('#wizard-progress')).toContainText('2 курс');

    await page.locator('input[name="wizard-specialty"][value="09.02.07"]').check();
    await page.getByRole('button', { name: 'Далее', exact: true }).click();

    await expect(page.locator('#view-app')).toBeVisible();
    await expect(page.locator('#group-select')).toHaveValue('Т-23');
    await expect(page.locator('#app-main')).toBeVisible();
    await expect(page.locator('#status-source-check')).not.toHaveText('нет данных');
    await expect(page.locator('#status-network')).toHaveText('В сети');

    await page.reload();
    await expect(page.locator('#view-disclaimer')).toBeHidden();
    await expect(page.locator('#view-wizard')).toBeHidden();
    await expect(page.locator('#view-app')).toBeVisible();
    await expect(page.locator('#group-select')).toHaveValue('Т-23');
  });

  test('Пропустить → ручной выбор, смена группы, режим недели и мастер из настроек', async ({ page }) => {
    await page.goto('./');
    await acceptAndPassWizard(page, { group: 'Б-22' });
    await expect(page.locator('#live-section')).toBeVisible();

    await page.locator('#group-select').selectOption('Бух-11');
    await expect(page.locator('#group-select')).toHaveValue('Бух-11');

    await page.locator('#mode-toggle').click();
    await expect(page.locator('#mode-toggle')).toHaveAttribute('aria-pressed', 'true');
    await expect(page.locator('#week-section')).toBeVisible();
    await expect(page.locator('#live-section')).toBeHidden();
    await expect(page.locator('#week-title')).toContainText('21.12.2026–26.12.2026');

    await page.reload();
    await expect(page.locator('#group-select')).toHaveValue('Бух-11');
    await expect(page.locator('#mode-toggle')).toHaveAttribute('aria-pressed', 'true');
    await expect(page.locator('#week-section')).toBeVisible();

    await page.locator('#nav-settings').click();
    await expect(page.locator('#view-settings')).toBeVisible();
    await expect(page.locator('#settings-group-line')).toHaveText('Текущая группа: Бух-11');

    await page.locator('#settings-wizard').click();
    await expect(page.locator('#view-wizard')).toBeVisible();
    await page.getByRole('button', { name: 'Пропустить', exact: true }).click();
    await page.locator('input[name="wizard-group"][value="Т-23"]').check();
    await page.getByRole('button', { name: 'Готово', exact: true }).click();
    await expect(page.locator('#view-app')).toBeVisible();
    await expect(page.locator('#group-select')).toHaveValue('Т-23');
  });

  test('09.02.11 не выдумывает группу — предлагает ручной выбор', async ({ page }) => {
    await page.goto('./');
    await page.locator('#disclaimer-accept').click();
    await page.locator('input[name="wizard-course"][value="2"]').check();
    await page.getByRole('button', { name: 'Далее', exact: true }).click();
    await page.locator('input[name="wizard-specialty"][value="09.02.11"]').check();
    await page.getByRole('button', { name: 'Далее', exact: true }).click();

    await expect(page.locator('#wizard-progress')).toContainText('Шаг 3 из 3');
    await expect(page.locator('#wizard-notice')).toContainText('соответствие групп в приложении не задано');
    await expect(page.locator('#view-app')).toBeHidden();
    await expect(page.locator('input[name="wizard-group"]').first()).toBeVisible();
  });

  test('неизвестная сохранённая группа не подменяется молча', async ({ page }) => {
    await seedSettings(page, { group: 'Нет-99' });
    await page.goto('./');
    await expect(page.locator('#view-app')).toBeVisible();
    await expect(page.locator('#unknown-group-notice')).toBeVisible();
    await expect(page.locator('#unknown-group-text')).toContainText('Нет-99');
    await expect(page.locator('#group-select')).toHaveValue('');
    await expect(page.locator('#live-section')).toBeHidden();

    await page.locator('#group-select').selectOption('Т-23');
    await expect(page.locator('#unknown-group-notice')).toBeHidden();
    await expect(page.locator('#live-section')).toBeVisible();
  });
});
