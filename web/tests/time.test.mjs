import test from 'node:test';
import assert from 'node:assert/strict';
import {
  moscowParts,
  moscowDateKey,
  moscowDayIndex,
  parseDateKey,
  isValidDateKey,
  utcMsForMoscow,
  addDaysToDateKey,
  weekdayOfDateKey,
  formatDateRu,
  formatDayHeading,
  formatDayHeadingRelative,
  formatRange,
  formatMoscowDateTime,
  pluralRu,
  minutesWord,
  formatDurationAccusative,
  formatCountdown,
  formatRemaining,
  isIsoUtc,
  parseIsoMs,
  endOfMoscowDayMs,
  startOfMoscowDayMs,
} from '../js/time.js';

test('московское время: UTC → MSK (+3)', () => {
  const d = new Date('2026-12-20T22:30:00Z');
  const p = moscowParts(d);
  assert.equal(p.year, 2026);
  assert.equal(p.month, 12);
  assert.equal(p.day, 21);
  assert.equal(p.hour, 1);
  assert.equal(p.minute, 30);
  assert.equal(p.weekday, 1); // понедельник
  assert.equal(moscowDateKey(d), '2026-12-21');
  assert.equal(moscowDayIndex(d), 1);
});

test('воскресенье в Москве — weekday 7', () => {
  const d = new Date('2026-12-20T12:00:00Z');
  assert.equal(moscowDayIndex(d), 7);
  assert.equal(moscowDateKey(d), '2026-12-20');
});

test('даты: разбор, валидация, сдвиг, день недели', () => {
  assert.deepEqual(parseDateKey('2026-12-21'), { year: 2026, month: 12, day: 21 });
  assert.equal(isValidDateKey('2026-12-21'), true);
  assert.equal(parseDateKey('2026-02-30'), null);
  assert.equal(addDaysToDateKey('2026-12-31', 1), '2027-01-01');
  assert.equal(addDaysToDateKey('2026-12-21', 5), '2026-12-26');
  assert.equal(weekdayOfDateKey('2026-12-21'), 1);
  assert.equal(weekdayOfDateKey('2026-12-26'), 6);
  assert.equal(weekdayOfDateKey('2026-12-27'), 7);
});

test('московская дата-время → UTC', () => {
  // 08:40 MSK = 05:40 UTC
  assert.equal(utcMsForMoscow('2026-12-21', '08:40'), Date.parse('2026-12-21T05:40:00Z'));
  assert.equal(utcMsForMoscow('2026-12-21', '25:00'), null);
  assert.equal(startOfMoscowDayMs('2026-12-21'), Date.parse('2026-12-20T21:00:00Z'));
  assert.equal(endOfMoscowDayMs('2026-12-21'), Date.parse('2026-12-21T20:59:59Z'));
});

test('форматирование дат по-русски', () => {
  assert.equal(formatDateRu('2026-12-21'), '21.12.2026');
  assert.equal(formatDayHeading('2026-12-21'), 'Понедельник, 21 декабря');
  assert.equal(formatDayHeading('2026-12-26'), 'Суббота, 26 декабря');
  assert.equal(formatRange('2026-12-21', '2026-12-26'), '21.12.2026–26.12.2026');
  assert.equal(
    formatDayHeadingRelative('2026-12-21', '2026-12-21'),
    'Сегодня: понедельник, 21 декабря',
  );
  assert.equal(
    formatDayHeadingRelative('2026-12-22', '2026-12-21'),
    'Завтра: вторник, 22 декабря',
  );
  assert.equal(
    formatDayHeadingRelative('2026-12-28', '2026-12-26'),
    'Ближайший учебный день: понедельник, 28 декабря',
  );
  assert.equal(formatDayHeadingRelative('2026-12-21', '2026-12-20'), 'Завтра: понедельник, 21 декабря');
  assert.equal(formatDayHeadingRelative('', '2026-12-21'), '');
  // 15:05 UTC = 18:05 MSK
  assert.equal(formatMoscowDateTime('2026-12-20T15:05:00Z'), '20.12.2026, 18:05');
  // 22:10 UTC = 01:10 MSK следующего дня
  assert.equal(formatMoscowDateTime('2026-12-20T22:10:00Z'), '21.12.2026, 01:10');
});

test('склонения и длительности', () => {
  assert.equal(pluralRu(1, 'минуту', 'минуты', 'минут'), 'минуту');
  assert.equal(pluralRu(2, 'минуту', 'минуты', 'минут'), 'минуты');
  assert.equal(pluralRu(5, 'минуту', 'минуты', 'минут'), 'минут');
  assert.equal(pluralRu(11, 'минуту', 'минуты', 'минут'), 'минут');
  assert.equal(pluralRu(21, 'минуту', 'минуты', 'минут'), 'минуту');
  assert.equal(minutesWord(45), 'минут');
  assert.equal(formatDurationAccusative(45 * 60000), '45 минут');
  assert.equal(formatDurationAccusative((2 * 60 + 15) * 60000), '2 часа 15 минут');
  assert.equal(formatDurationAccusative(90 * 60000), '1 час 30 минут');
  assert.equal(formatCountdown(45 * 60000), 'через 45 минут');
  assert.equal(formatCountdown(60000), 'через 1 минуту');
  assert.equal(formatCountdown(3600000), 'через 1 час');
  assert.equal(formatCountdown(30000), 'через 1 минуту');
  assert.equal(formatCountdown(0), 'меньше чем через минуту');
  assert.equal(formatRemaining(5 * 60000), '5 минут');
  assert.equal(formatRemaining(0), 'меньше минуты');
});

test('ISO UTC', () => {
  assert.equal(isIsoUtc('2026-12-20T15:05:00Z'), true);
  assert.equal(isIsoUtc('2026-12-20T15:05:00.123Z'), true);
  assert.equal(isIsoUtc('2026-12-20T15:05:00+03:00'), false);
  assert.equal(isIsoUtc('2026-12-20'), false);
  assert.equal(parseIsoMs('2026-12-20T15:05:00Z'), Date.parse('2026-12-20T15:05:00Z'));
});
