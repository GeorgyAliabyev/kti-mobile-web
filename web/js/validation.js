// Проверка schedule.json на устройстве до записи в IndexedDB.
// Невалидный или несовместимый документ НИКОГДА не попадает в рабочий кэш.
import { SCHEMA_VERSION, TIMEZONE } from './config.js';
import {
  DAY_NAMES,
  isIsoUtc,
  isValidDateKey,
  parseDateKey,
  utcMsForMoscow,
  weekdayOfDateKey,
} from './time.js';

const STATUSES = new Set([
  'ACTIVE_CREATED',
  'ACTIVE_REPLACED',
  'ACTIVE_UNCHANGED',
  'NEXT_SAVED',
  'NEXT_REPLACED',
  'NEXT_UNCHANGED',
  'STALE_IGNORED',
  'PROMOTED',
  'SOURCE_ERROR',
  'REJECTED',
  'NO_DATA',
]);

const SHA256_RE = /^[0-9a-f]{64}$/;
const TIME_RE = /^([01]\d|2[0-3]):[0-5]\d$/;

function isPlainObject(v) {
  return v !== null && typeof v === 'object' && !Array.isArray(v);
}

function compareStrings(a, b) {
  if (a === b) return 0;
  return a < b ? -1 : 1;
}

function compareEntries(a, b) {
  return (
    compareStrings(a.date, b.date) ||
    a.lessonNumber - b.lessonNumber ||
    compareStrings(a.groupName, b.groupName) ||
    compareStrings(a.subgroup || '', b.subgroup || '') ||
    compareStrings(a.entryId || '', b.entryId || '')
  );
}

export function validateWeek(week, label = 'week') {
  const errors = [];
  if (!isPlainObject(week)) return [`${label}: неделя должна быть объектом`];

  const start = week.weekStart;
  const end = week.weekEnd;
  if (!isValidDateKey(start) || !isValidDateKey(end)) {
    return [`${label}: некорректные даты недели`];
  }
  if (weekdayOfDateKey(start) !== 1) errors.push(`${label}: weekStart должен быть понедельником`);
  if (weekdayOfDateKey(end) !== 6) errors.push(`${label}: weekEnd должна быть субботой`);
  const startMs = utcMsForMoscow(start, '00:00');
  const endMs = utcMsForMoscow(end, '00:00');
  if (startMs !== null && endMs !== null && endMs - startMs !== 5 * 86400000) {
    errors.push(`${label}: диапазон недели должен быть ровно Пн–Сб (6 дней)`);
  }
  if (!isIsoUtc(week.changedAt)) errors.push(`${label}: changedAt должен быть ISO 8601 UTC`);
  if (!SHA256_RE.test(String(week.pdfSha256 || ''))) errors.push(`${label}: некорректный pdfSha256`);
  if (!SHA256_RE.test(String(week.semanticSha256 || ''))) {
    errors.push(`${label}: некорректный semanticSha256`);
  }

  const groups = week.groups;
  if (!Array.isArray(groups) || groups.length === 0) {
    errors.push(`${label}: пустой список групп`);
  } else {
    if (groups.some((g) => typeof g !== 'string' || g.length === 0)) {
      errors.push(`${label}: некорректное имя группы`);
    }
    if (new Set(groups).size !== groups.length) {
      errors.push(`${label}: список групп содержит повторы`);
    }
  }
  const groupSet = new Set(Array.isArray(groups) ? groups : []);

  const entries = week.entries;
  if (!Array.isArray(entries) || entries.length === 0) {
    errors.push(`${label}: нет занятий`);
    return errors;
  }

  const seenIds = new Set();
  const baseCounts = new Map();
  for (let idx = 0; idx < entries.length; idx += 1) {
    const e = entries[idx];
    const prefix = `${label}.entries[${idx}]`;
    if (!isPlainObject(e)) {
      errors.push(`${prefix}: запись должна быть объектом`);
      continue;
    }
    if (!groupSet.has(e.groupName)) {
      errors.push(`${prefix}: группа отсутствует в groups`);
    }
    if (!isValidDateKey(e.date)) {
      errors.push(`${prefix}: некорректная дата`);
      continue;
    }
    if (e.date < start || e.date > end) {
      errors.push(`${prefix}: дата вне диапазона недели`);
    }
    const wd = weekdayOfDateKey(e.date);
    if (wd < 1 || wd > 6) {
      errors.push(`${prefix}: дата приходится на воскресенье`);
    } else {
      if (e.dayIndex !== wd) errors.push(`${prefix}: dayIndex не соответствует дате`);
      if (e.dayName !== DAY_NAMES[wd - 1]) errors.push(`${prefix}: dayName не соответствует дате`);
    }
    const ln = e.lessonNumber;
    if (!Number.isInteger(ln) || ln < 1 || ln > 6) {
      errors.push(`${prefix}: lessonNumber вне 1–6`);
    }
    const st = e.startTime;
    const en = e.endTime;
    if ((st === null) !== (en === null)) {
      errors.push(`${prefix}: startTime и endTime должны быть оба заданы или оба null`);
    } else if (st !== null) {
      if (typeof st !== 'string' || typeof en !== 'string' || !TIME_RE.test(st) || !TIME_RE.test(en)) {
        errors.push(`${prefix}: некорректный формат времени`);
      } else {
        const sMs = utcMsForMoscow(e.date, st);
        const eMs = utcMsForMoscow(e.date, en);
        if (sMs === null || eMs === null || sMs >= eMs) {
          errors.push(`${prefix}: некорректный интервал ${st}–${en}`);
        }
      }
    }
    if (typeof e.timeOriginal !== 'string') errors.push(`${prefix}: timeOriginal должен быть строкой`);
    if (typeof e.subject !== 'string' || e.subject.trim() === '') {
      errors.push(`${prefix}: пустой предмет`);
    }
    if (typeof e.room !== 'string') errors.push(`${prefix}: room должен быть строкой`);
    if (typeof e.teacher !== 'string') errors.push(`${prefix}: teacher должен быть строкой`);
    if (typeof e.subgroup !== 'string') errors.push(`${prefix}: subgroup должен быть строкой`);

    const base = `${e.groupName}|${e.date}|${ln}|${e.subgroup || ''}`;
    const n = baseCounts.get(base) || 0;
    baseCounts.set(base, n + 1);
    const expectedId = n === 0 ? base : `${base}#${n + 1}`;
    if (e.entryId !== expectedId) {
      errors.push(`${prefix}: entryId не соответствует ключу`);
    }
    if (seenIds.has(e.entryId)) errors.push(`${prefix}: повтор entryId`);
    seenIds.add(e.entryId);
  }

  for (let i = 1; i < entries.length; i += 1) {
    const prev = entries[i - 1];
    const cur = entries[i];
    if (isPlainObject(prev) && isPlainObject(cur) && compareEntries(prev, cur) > 0) {
      errors.push(`${label}: записи не отсортированы детерминированно`);
      break;
    }
  }
  return errors;
}

// Результат: { ok, errors, incompatible }.
// incompatible=true — документ новее поддерживаемой версии схемы:
// старые данные сохраняются, приложение предлагает обновиться.
export function validateScheduleDocument(doc) {
  if (!isPlainObject(doc)) {
    return { ok: false, errors: ['документ должен быть JSON-объектом'], incompatible: false };
  }
  if (doc.schemaVersion !== SCHEMA_VERSION) {
    const incompatible =
      typeof doc.schemaVersion === 'number' && doc.schemaVersion > SCHEMA_VERSION;
    return {
      ok: false,
      errors: [`неподдерживаемая версия схемы: ${String(doc.schemaVersion)}`],
      incompatible,
    };
  }

  const errors = [];
  if (typeof doc.parserVersion !== 'string' || doc.parserVersion.length === 0) {
    errors.push('parserVersion');
  }
  if (typeof doc.sourceUrl !== 'string' || !doc.sourceUrl.startsWith('https://')) {
    errors.push('sourceUrl');
  }
  if (doc.timezone !== TIMEZONE) errors.push('timezone');
  for (const field of ['generatedAt', 'lastSourceCheckAt']) {
    if (!isIsoUtc(doc[field])) errors.push(field);
  }
  if (doc.lastSuccessfulSourceCheckAt !== null && !isIsoUtc(doc.lastSuccessfulSourceCheckAt)) {
    errors.push('lastSuccessfulSourceCheckAt');
  }
  if (!STATUSES.has(doc.status)) errors.push('status');
  if (doc.sourceStatus !== 'OK' && doc.sourceStatus !== 'ERROR') errors.push('sourceStatus');
  if (typeof doc.message !== 'string') errors.push('message');
  if (!Array.isArray(doc.diagnostics) || doc.diagnostics.some((d) => typeof d !== 'string')) {
    errors.push('diagnostics');
  }
  if (!('active' in doc) || !('next' in doc)) errors.push('active/next');
  if (errors.length > 0) {
    return { ok: false, errors, incompatible: false };
  }

  if (doc.active !== null) errors.push(...validateWeek(doc.active, 'active'));
  if (doc.next !== null) errors.push(...validateWeek(doc.next, 'next'));

  if (doc.lastSuccessfulSourceCheckAt !== null) {
    const okMs = Date.parse(doc.lastSuccessfulSourceCheckAt);
    const checkMs = Date.parse(doc.lastSourceCheckAt);
    if (okMs > checkMs) errors.push('lastSuccessfulSourceCheckAt позже lastSourceCheckAt');
  }
  if (doc.active === null && doc.next !== null) {
    errors.push('next без active не допускается');
  }
  if (doc.active && doc.next) {
    // active и next не должны пересекаться: next начинается после конца active.
    if (!(doc.next.weekStart > doc.active.weekEnd)) {
      errors.push('active и next перекрываются');
    }
  }
  if (doc.sourceStatus === 'OK' && doc.lastSuccessfulSourceCheckAt === null) {
    errors.push('sourceStatus=OK требует lastSuccessfulSourceCheckAt');
  }
  return { ok: errors.length === 0, errors, incompatible: false };
}

export function parseScheduleJson(text) {
  let doc;
  try {
    doc = JSON.parse(text);
  } catch {
    return { ok: false, errors: ['JSON повреждён'], incompatible: false, doc: null };
  }
  const res = validateScheduleDocument(doc);
  return { ...res, doc: res.ok ? doc : null };
}
