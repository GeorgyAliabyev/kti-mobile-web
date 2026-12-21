import { test, expect } from '@playwright/test';
import { seedSettings, routeDoc, makeDoc, makeWeek, makeEntry } from './helpers.mjs';

test.use({ timezoneId: 'Europe/Moscow' });

test.describe('Живой блок, ACTIVE/NEXT и неизвестное время', () => {
  test('идёт занятие, граница конца, начало следующего и спокойное объявление', async ({ page }) => {
    await page.clock.setFixedTime(new Date('2026-12-21T06:22:30Z')); // Пн 09:22:30 MSK
    await seedSettings(page);
    await page.goto('./');

    const block = page.locator('#live-block');
    await expect(page.locator('#live-title')).toHaveText('Сейчас идёт занятие');
    const liveBtn = block.getByRole('button', {
      name: 'Пара 1 История 08:40–10:05 Идёт уже 42 минуты. Закончится в 10:05, осталось 43 минуты.',
      exact: true,
    });
    await expect(liveBtn).toBeVisible();
    await expect(liveBtn).toHaveAttribute('aria-haspopup', 'dialog');
    await expect(liveBtn).toHaveText(
      'Пара 1 История 08:40–10:05 Идёт уже 42 минуты. Закончится в 10:05, осталось 43 минуты.',
    );
    await expect(block).toContainText('Идёт уже 42 минуты');
    await expect(block).toContainText('Закончится в 10:05, осталось 43 минуты');
    // Счётчик «Идёт уже…» внутри кнопки и озвучивается вместе с ней.
    await expect(liveBtn.locator('.live-countdown')).toBeVisible();
    await expect(liveBtn.locator('.live-countdown')).not.toHaveAttribute('aria-hidden', 'true');
    await expect(liveBtn.locator('[data-dyn="running"]')).toHaveText('42 минуты');
    // На главной — только номер пары, предмет и время; кабинет, этаж и преподаватель — в диалоге.
    await expect(block).not.toContainText('Кабинет');
    await expect(block).not.toContainText('Шапкина А.А.');
    await expect(page.locator('#day-title')).toContainText('Сегодня: понедельник, 21 декабря');
    // Текущая пара не повторяется ещё раз в списке дня.
    await expect(page.locator('#day-list')).not.toContainText('История');
    await expect(page.locator('#day-list')).toContainText('ОАиП');

    await liveBtn.click();
    const dialog = page.locator('#lesson-dialog');
    await expect(dialog).toBeVisible();
    await expect(page.locator('#lesson-dialog-body')).toContainText('Кабинет');
    await expect(page.locator('#lesson-dialog-body')).toContainText('129');
    await expect(page.locator('#lesson-dialog-body')).toContainText('Этаж по номеру кабинета: 1');
    await expect(page.locator('#lesson-dialog-body')).toContainText('Шапкина А.А.');
    await expect(page.locator('#lesson-dialog-body')).toContainText('Идёт уже 42 минуты. Закончится в 10:05, осталось 43 минуты.');
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();

    // Ровно момент окончания первой пары: занятие уже закончилось, идёт перемена.
    await page.clock.setFixedTime(new Date('2026-12-21T07:05:00Z')); // 10:05 MSK
    await expect(block).toContainText('ОАиП');
    await expect(block).toContainText('Начнётся через 10 минут');
    await expect(block).not.toContainText('Идёт уже');
    await expect(page.locator('#live-title')).toHaveText('Следующее занятие');
    await expect(
      block.getByRole('button', {
        name: 'Пара 2 ОАиП 10:15–11:40 Начнётся через 10 минут.',
        exact: true,
      }),
    ).toBeVisible();
    await expect(page.locator('#live-region-announce')).toContainText('Сейчас занятий нет. Следующее занятие: ОАиП, Понедельник, 21 декабря, 10:15–11:40.');
    await expect(page.locator('#live-region-announce')).toContainText('Начнётся через 10 минут.');
    // Список дня перестроился вслед за живым блоком: ОАиП теперь сверху, История вернулась в список.
    await expect(page.locator('#day-title')).toContainText('Сегодня: понедельник, 21 декабря');
    await expect(page.locator('#day-list')).toContainText('История');
    await expect(page.locator('#day-list')).not.toContainText('ОАиП');

    // Ровно начало второй пары.
    await page.clock.setFixedTime(new Date('2026-12-21T07:15:00Z')); // 10:15 MSK
    await expect(page.locator('#live-title')).toHaveText('Сейчас идёт занятие');
    await expect(
      block.getByRole('button', {
        name: /^Пара 2 ОАиП 10:15–11:40 Идёт уже 0 минут\. Закончится в 11:40, осталось /,
      }),
    ).toBeVisible();
    await expect(block).toContainText('Идёт уже 0 минут');
    await expect(page.locator('#live-region-announce')).toContainText('Сейчас идёт занятие: ОАиП до 11:40.');
  });

  test('будущая неделя помечена, а завершённая без NEXT — устаревшая', async ({ page }) => {
    await page.clock.setFixedTime(new Date('2026-12-20T09:00:00Z')); // Вс 12:00 MSK, неделя с 21.12
    await seedSettings(page);
    await page.goto('./');

    await expect(page.locator('#live-future-note')).toBeVisible();
    await expect(page.locator('#live-future-note')).toContainText('Показано расписание на будущую неделю 21.12.2026–26.12.2026');
    await expect(page.locator('#live-block')).toContainText('История');
    await expect(page.locator('#live-title')).toContainText('Понедельник, 21 декабря');
    await expect(page.locator('#live-block')).toContainText('Начнётся через');
    // Воскресенье — выходной, список пар показывает ближайший учебный день (понедельник).
    await expect(page.locator('#day-title')).toHaveText('Завтра: понедельник, 21 декабря');
    await expect(page.locator('#day-list')).toContainText('ОАиП');
    await expect(page.locator('#day-list')).not.toContainText('История');

    // Воскресенье 27.12: активная неделя завершилась, NEXT нет — честно показываем устаревание.
    await page.clock.setFixedTime(new Date('2026-12-27T09:00:00Z'));
    await expect(page.locator('#stale-notice')).toBeVisible();
    await expect(page.locator('#stale-notice')).toContainText('Новое расписание ещё не получено');
    await expect(page.locator('#stale-notice')).toContainText('21.12.2026–26.12.2026');
    await expect(page.locator('#live-block')).toContainText('Новое расписание ещё не получено');
    await expect(page.locator('#live-block')).not.toContainText('Начнётся');
    await expect(page.locator('#day-title')).toBeHidden();
  });

  test('после последней пары сегодня список пар сам переключается на завтра', async ({ page }) => {
    // Понедельник 14:00 MSK (11:00 UTC): все пары дня закончились (последняя — до 13:25).
    await page.clock.setFixedTime(new Date('2026-12-21T11:00:00Z'));
    await seedSettings(page);
    await page.goto('./');

    await expect(page.locator('#live-title')).toHaveText('Следующее занятие — Вторник, 22 декабря');
    await expect(page.locator('#live-block')).toContainText('ОАиП');
    await expect(page.locator('#live-block')).toContainText('Начнётся через');
    await expect(page.locator('#day-title')).toHaveText('Завтра: вторник, 22 декабря');
    const dayList = page.locator('#day-list');
    await expect(dayList).toContainText('ЭВМ');
    await expect(dayList).toContainText('Инф.технологии');
    // Сегодняшние пары и уже показанная сверху первая пара завтра не дублируются.
    await expect(dayList).not.toContainText('История');
    await expect(dayList).not.toContainText('ОАиП');

    // Ровно в момент окончания последней пары дня (13:25 MSK = 10:25 UTC) список уже на завтра.
    await page.clock.setFixedTime(new Date('2026-12-21T10:25:00Z'));
    await expect(page.locator('#day-title')).toHaveText('Завтра: вторник, 22 декабря');
  });

  test('неизвестное время: явное сообщение без выдуманного счётчика', async ({ page }) => {
    const doc = makeDoc(
      makeWeek('2026-12-21', '2026-12-26', [
        makeEntry({
          lessonNumber: 2,
          startTime: null,
          endTime: null,
          timeOriginal: '',
          subject: 'Физкультура',
          room: 'Спортзал',
          teacher: 'Иванов И.И.',
          entryId: 'Т-23|2026-12-21|2|',
        }),
      ]),
    );
    await page.clock.setFixedTime(new Date('2026-12-21T06:00:00Z')); // 09:00 MSK
    await seedSettings(page);
    await routeDoc(page, doc);
    await page.goto('./');

    const block = page.locator('#live-block');
    await expect(page.locator('#live-title')).toHaveText('Время занятия не указано');
    await expect(
      block.getByRole('button', { name: 'Пара 2 Физкультура время не указано', exact: true }),
    ).toBeVisible();
    await expect(block).not.toContainText('Начнётся');
    await expect(block).not.toContainText('Идёт уже');
    await expect(block).not.toContainText('осталось');

    // В диалоге занятия в режиме всей недели время явно «не указано».
    await page.locator('#mode-toggle').click();
    await page.getByRole('button', { name: /Физкультура/ }).click();
    await expect(page.locator('#lesson-dialog')).toBeVisible();
    await expect(page.locator('#lesson-dialog-body')).toContainText('не указано');
    await expect(page.locator('#lesson-dialog-body')).toContainText('не определяется по номеру кабинета');
  });

  test('несколько подгрупп одновременно: показаны все варианты', async ({ page }) => {
    const doc = makeDoc(
      makeWeek('2026-12-21', '2026-12-26', [
        makeEntry({
          subgroup: '1',
          subject: 'Основы права',
          room: '204',
          teacher: 'Петров П.П.',
          entryId: 'Т-23|2026-12-21|1|1',
        }),
        makeEntry({
          subgroup: '2',
          subject: 'Информатика',
          room: '305',
          teacher: 'Сидорова С.С.',
          entryId: 'Т-23|2026-12-21|1|2',
        }),
      ]),
    );
    await page.clock.setFixedTime(new Date('2026-12-21T06:00:00Z'));
    await seedSettings(page);
    await routeDoc(page, doc);
    await page.goto('./');

    const block = page.locator('#live-block');
    await expect(page.locator('#live-title')).toHaveText('Сейчас идут занятия');
    await expect(block).toContainText('Подгруппа 1: Основы права');
    await expect(block).toContainText('Подгруппа 2: Информатика');
    await expect(block).not.toContainText('Кабинет');
    await block.getByRole('button', { name: /^Пара 1 Подгруппа 1: Основы права 08:40–10:05 / }).click();
    await expect(page.locator('#lesson-dialog-body')).toContainText('Кабинет');
    await expect(page.locator('#lesson-dialog-body')).toContainText('204');
    await page.keyboard.press('Escape');
    await block.getByRole('button', { name: /^Пара 1 Подгруппа 2: Информатика 08:40–10:05 / }).click();
    await expect(page.locator('#lesson-dialog-body')).toContainText('305');
    await page.keyboard.press('Escape');
  });

  test('после последней пары в субботу клиент сам переключается на сохранённую NEXT', async ({ page }) => {
    const active = makeWeek(
      '2026-12-21',
      '2026-12-26',
      [
        makeEntry({
          date: '2026-12-26',
          dayIndex: 6,
          dayName: 'Суббота',
          lessonNumber: 5,
          startTime: '15:20',
          endTime: '16:45',
          timeOriginal: '15.20-16.45',
          subject: 'Физика',
          room: '310',
          teacher: 'Иванов И.И.',
          entryId: 'Т-23|2026-12-26|5|',
        }),
      ],
      { changedAt: '2026-12-19T10:00:00Z' },
    );
    const next = makeWeek(
      '2026-12-28',
      '2027-01-02',
      [
        makeEntry({
          date: '2026-12-28',
          dayIndex: 1,
          dayName: 'Понедельник',
          lessonNumber: 1,
          startTime: '08:40',
          endTime: '10:05',
          subject: 'Русский язык',
          room: '204',
          teacher: 'Сидорова С.С.',
          entryId: 'Т-23|2026-12-28|1|',
        }),
        makeEntry({
          date: '2026-12-28',
          dayIndex: 1,
          dayName: 'Понедельник',
          lessonNumber: 2,
          startTime: '10:15',
          endTime: '11:40',
          subject: 'Литература',
          room: '204',
          teacher: 'Сидорова С.С.',
          entryId: 'Т-23|2026-12-28|2|',
        }),
      ],
      { changedAt: '2026-12-20T09:00:00Z' },
    );
    const doc = makeDoc(active, next);
    await page.clock.setFixedTime(new Date('2026-12-26T14:00:00Z')); // Сб 17:00 MSK, после последней пары
    await seedSettings(page);
    await routeDoc(page, doc);
    await page.goto('./');

    await expect(page.locator('#live-future-note')).toContainText('28.12.2026–02.01.2027');
    await expect(page.locator('#live-block')).toContainText('Русский язык');
    await expect(page.locator('#live-title')).toContainText('Понедельник, 28 декабря');
    await expect(page.locator('#live-block')).toContainText('Начнётся через');
    // После субботы список пар показывает ближайший учебный день — понедельник следующей недели.
    await expect(page.locator('#day-title')).toHaveText('Ближайший учебный день: понедельник, 28 декабря');
    await expect(page.locator('#day-list')).toContainText('Литература');
    await expect(page.locator('#day-list')).not.toContainText('Русский язык');
    await expect(page.locator('#status-lessons-changed')).toHaveText('20.12.2026, 12:00');

    await page.locator('#mode-toggle').click();
    await expect(page.locator('#week-title')).toHaveText('Будущая неделя: 28.12.2026–02.01.2027');
    await expect(page.locator('#week-days')).toContainText('Понедельник, 28 декабря');
  });
});
