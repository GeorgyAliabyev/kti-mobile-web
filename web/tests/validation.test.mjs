import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { validateScheduleDocument, validateWeek, parseScheduleJson } from '../js/validation.js';

function loadGolden(name) {
  const url = new URL(`../../parser/fixtures/golden/${name}`, import.meta.url);
  return JSON.parse(readFileSync(url, 'utf-8'));
}

function makeDoc(active, next = null, overrides = {}) {
  return {
    schemaVersion: 1,
    parserVersion: '1.0.0',
    sourceUrl: 'https://kalachteh.ru/schedule/schedule.pdf',
    timezone: 'Europe/Moscow',
    generatedAt: '2026-12-20T15:00:00Z',
    lastSourceCheckAt: '2026-12-20T15:00:00Z',
    lastSuccessfulSourceCheckAt: active || next ? '2026-12-20T15:00:00Z' : null,
    status: active || next ? 'ACTIVE_CREATED' : 'NO_DATA',
    sourceStatus: active || next ? 'OK' : 'ERROR',
    message: 'Сохранено расписание.',
    diagnostics: [],
    active,
    next,
    ...overrides,
  };
}

test('эталонные недели из настоящих PDF проходят проверку', () => {
  const live = loadGolden('live_2026-12-21_26.json');
  assert.equal(live.weekStart, '2026-12-21');
  assert.equal(live.entries.length, 124);
  const resLive = validateScheduleDocument(makeDoc(live));
  assert.deepEqual(resLive.errors, []);
  assert.equal(resLive.ok, true);

  const prev = loadGolden('previous_2026-12-14_19.json');
  assert.equal(prev.entries.length, 209);
  const resPrev = validateScheduleDocument(makeDoc(prev));
  assert.deepEqual(resPrev.errors, []);
  assert.equal(resPrev.ok, true);
});

test('несовместимая версия схемы помечается отдельно', () => {
  const live = loadGolden('live_2026-12-21_26.json');
  const res = validateScheduleDocument(makeDoc(live, null, { schemaVersion: 2 }));
  assert.equal(res.ok, false);
  assert.equal(res.incompatible, true);
  const old = validateScheduleDocument(makeDoc(live, null, { schemaVersion: 0 }));
  assert.equal(old.ok, false);
  assert.equal(old.incompatible, false);
});

test('повреждённый JSON и не-объект отклоняются', () => {
  assert.equal(parseScheduleJson('{broken').ok, false);
  assert.equal(parseScheduleJson('[]').ok, false);
  assert.equal(parseScheduleJson('null').ok, false);
  const res = validateScheduleDocument(makeDoc(null, null, { timezone: 'UTC' }));
  assert.equal(res.ok, false);
  assert.ok(res.errors.includes('timezone'));
});

test('контрактные нарушения отклоняются', () => {
  const live = structuredClone(loadGolden('live_2026-12-21_26.json'));
  // next без active
  let res = validateScheduleDocument(makeDoc(null, live));
  assert.equal(res.ok, false);
  assert.ok(res.errors.some((e) => e.includes('next без active')));

  // перекрытие active и next
  const next = structuredClone(live);
  next.weekStart = '2026-12-26';
  next.weekEnd = '2026-12-31';
  res = validateScheduleDocument(makeDoc(live, next));
  assert.equal(res.ok, false);
  assert.ok(res.errors.some((e) => e.includes('перекрываются')));

  // sourceStatus OK без lastSuccessfulSourceCheckAt
  res = validateScheduleDocument(makeDoc(live, null, { lastSuccessfulSourceCheckAt: null }));
  assert.equal(res.ok, false);
  assert.ok(res.errors.some((e) => e.includes('sourceStatus=OK')));

  // lastSuccessful позже lastSourceCheck
  res = validateScheduleDocument(
    makeDoc(live, null, {
      lastSourceCheckAt: '2026-12-20T14:00:00Z',
      lastSuccessfulSourceCheckAt: '2026-12-20T15:00:00Z',
    }),
  );
  assert.equal(res.ok, false);

  // лишнее поле
  res = validateScheduleDocument(makeDoc(live, null, { extra: 1 }));
  // клиентская проверка не запрещает лишние поля документа, но ловит ключевые ошибки
  assert.equal(res.ok, true);
});

test('проверка недели: время, даты, сортировка, entryId, группы', () => {
  const live = loadGolden('live_2026-12-21_26.json');

  const badTime = structuredClone(live);
  badTime.entries[0].startTime = '9:00';
  assert.ok(validateWeek(badTime).some((e) => e.includes('формат времени')));

  const badInterval = structuredClone(live);
  badInterval.entries[0].startTime = '10:05';
  badInterval.entries[0].endTime = '08:40';
  assert.ok(validateWeek(badInterval).some((e) => e.includes('интервал')));

  const partialTime = structuredClone(live);
  partialTime.entries[0].endTime = null;
  assert.ok(validateWeek(partialTime).some((e) => e.includes('оба заданы')));

  const badDay = structuredClone(live);
  badDay.entries[0].dayIndex = 2;
  assert.ok(validateWeek(badDay).some((e) => e.includes('dayIndex')));

  const unsorted = structuredClone(live);
  [unsorted.entries[0], unsorted.entries[1]] = [unsorted.entries[1], unsorted.entries[0]];
  assert.ok(validateWeek(unsorted).some((e) => e.includes('отсортированы')));

  const badId = structuredClone(live);
  badId.entries[0].entryId = 'чужой';
  assert.ok(validateWeek(badId).some((e) => e.includes('entryId')));

  const badGroup = structuredClone(live);
  badGroup.entries[0].groupName = 'Нет-99';
  assert.ok(validateWeek(badGroup).some((e) => e.includes('группа')));

  const emptyGroups = structuredClone(live);
  emptyGroups.groups = [];
  assert.ok(validateWeek(emptyGroups).some((e) => e.includes('групп')));

  const noEntries = structuredClone(live);
  noEntries.entries = [];
  assert.ok(validateWeek(noEntries).some((e) => e.includes('нет занятий')));
});

test('неизвестное время (оба null) допустимо', () => {
  const live = loadGolden('live_2026-12-21_26.json');
  const w = structuredClone(live);
  w.entries[0].startTime = null;
  w.entries[0].endTime = null;
  w.entries[0].timeOriginal = '';
  const errors = validateWeek(w);
  assert.deepEqual(errors, []);
});
