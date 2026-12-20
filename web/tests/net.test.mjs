import test from 'node:test';
import assert from 'node:assert/strict';
import { fetchScheduleJson, createScheduleChecker } from '../js/net.js';

function makeDoc(generatedAt = '2026-12-20T15:00:00Z', message = 'Сохранено расписание.') {
  const entry = {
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
    entryId: 'Т-23|2026-12-21|1|',
  };
  return {
    schemaVersion: 1,
    parserVersion: '1.0.0',
    sourceUrl: 'https://kalachteh.ru/schedule/schedule.pdf',
    timezone: 'Europe/Moscow',
    generatedAt,
    lastSourceCheckAt: generatedAt,
    lastSuccessfulSourceCheckAt: generatedAt,
    status: 'ACTIVE_CREATED',
    sourceStatus: 'OK',
    message,
    diagnostics: [],
    active: {
      weekStart: '2026-12-21',
      weekEnd: '2026-12-26',
      pdfSha256: 'a'.repeat(64),
      semanticSha256: 'b'.repeat(64),
      changedAt: generatedAt,
      groups: ['Т-23'],
      entries: [entry],
    },
    next: null,
  };
}

function jsonResponse(doc) {
  return {
    ok: true,
    status: 200,
    text: async () => JSON.stringify(doc),
  };
}

test('fetchScheduleJson: успешный ответ, no-store', async () => {
  let captured = null;
  const doc = makeDoc();
  const res = await fetchScheduleJson({
    url: 'https://example.test/schedule.json',
    fetchImpl: async (url, opts) => {
      captured = { url, opts };
      return jsonResponse(doc);
    },
  });
  assert.equal(res.ok, true);
  assert.equal(res.kind, 'ok');
  assert.equal(res.doc.active.weekStart, '2026-12-21');
  assert.equal(captured.opts.cache, 'no-store');
  assert.equal(captured.opts.credentials, 'omit');
});

test('fetchScheduleJson: HTTP-ошибка, невалидный JSON, несовместимая схема', async () => {
  let res = await fetchScheduleJson({
    url: 'https://example.test/schedule.json',
    fetchImpl: async () => ({ ok: false, status: 503, text: async () => '' }),
  });
  assert.equal(res.ok, false);
  assert.equal(res.kind, 'http');
  assert.equal(res.status, 503);

  res = await fetchScheduleJson({
    url: 'https://example.test/schedule.json',
    fetchImpl: async () => ({ ok: true, status: 200, text: async () => '{oops' }),
  });
  assert.equal(res.ok, false);
  assert.equal(res.kind, 'invalid');

  res = await fetchScheduleJson({
    url: 'https://example.test/schedule.json',
    fetchImpl: async () => jsonResponse({ schemaVersion: 9 }),
  });
  assert.equal(res.ok, false);
  assert.equal(res.kind, 'incompatible');
  assert.equal(res.incompatible, true);
});

test('fetchScheduleJson: сетевой сбой и тайм-аут', async () => {
  let res = await fetchScheduleJson({
    url: 'https://example.test/schedule.json',
    fetchImpl: async () => {
      throw new TypeError('Failed to fetch');
    },
  });
  assert.equal(res.ok, false);
  assert.equal(res.kind, 'network');

  res = await fetchScheduleJson({
    url: 'https://example.test/schedule.json',
    timeoutMs: 25,
    fetchImpl: (url, opts) =>
      new Promise((resolve, reject) => {
        opts.signal.addEventListener('abort', () => reject(new Error('Aborted')));
      }),
  });
  assert.equal(res.ok, false);
  assert.equal(res.kind, 'timeout');
});

test('checker: дедупликация параллельных проверок и запись валидного', async () => {
  const doc = makeDoc();
  let calls = 0;
  const saved = [];
  let stored = null;
  const checker = createScheduleChecker({
    getStoredDoc: () => stored,
    saveDoc: async (d) => {
      saved.push(d);
      stored = d;
      return true;
    },
    url: 'https://example.test/schedule.json',
    fetchImpl: async () => {
      calls += 1;
      await new Promise((r) => setTimeout(r, 15));
      return jsonResponse(doc);
    },
  });
  const p1 = checker.check();
  const p2 = checker.check();
  assert.equal(p1, p2);
  const [r1, r2] = await Promise.all([p1, p2]);
  assert.equal(calls, 1);
  assert.equal(r1.ok, true);
  assert.equal(r1.updated, true);
  assert.equal(r2.updated, true);
  assert.equal(saved.length, 1);
});

test('checker: не откатывает сохранённое к более старому документу', async () => {
  const newer = makeDoc('2026-12-20T16:00:00Z');
  const older = makeDoc('2026-12-20T15:00:00Z');
  let savedCount = 0;
  const checker = createScheduleChecker({
    getStoredDoc: () => newer,
    saveDoc: async () => {
      savedCount += 1;
      return true;
    },
    url: 'https://example.test/schedule.json',
    fetchImpl: async () => jsonResponse(older),
  });
  const res = await checker.check();
  assert.equal(res.ok, true);
  assert.equal(res.older, true);
  assert.equal(res.updated, false);
  assert.equal(savedCount, 0);
  assert.equal(res.doc.generatedAt, '2026-12-20T16:00:00Z');
});

test('checker: одинаковый документ не перезаписывается', async () => {
  const doc = makeDoc();
  let savedCount = 0;
  const checker = createScheduleChecker({
    getStoredDoc: () => doc,
    saveDoc: async () => {
      savedCount += 1;
      return true;
    },
    url: 'https://example.test/schedule.json',
    fetchImpl: async () => jsonResponse(doc),
  });
  const res = await checker.check();
  assert.equal(res.ok, true);
  assert.equal(res.unchanged, true);
  assert.equal(savedCount, 0);
});

test('checker: невалидный ответ не пишется в хранилище', async () => {
  let savedCount = 0;
  const checker = createScheduleChecker({
    getStoredDoc: () => null,
    saveDoc: async () => {
      savedCount += 1;
      return true;
    },
    url: 'https://example.test/schedule.json',
    fetchImpl: async () => ({ ok: true, status: 200, text: async () => '{"schemaVersion":1}' }),
  });
  const res = await checker.check();
  assert.equal(res.ok, false);
  assert.equal(res.kind, 'invalid');
  assert.equal(res.incompatible, false);
  assert.equal(savedCount, 0);
});
