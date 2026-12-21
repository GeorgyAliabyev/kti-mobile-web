// Логика расписания: выбор ACTIVE/NEXT по московскому времени, живое состояние
// (текущее занятие, ближайшее занятие, обратный отсчёт), этаж по номеру кабинета.
// Модуль чистый: принимает документ и момент времени, ничего не читает из DOM.
import {
  DAY_NAMES,
  isValidDateKey,
  moscowDateKey,
  utcMsForMoscow,
  endOfMoscowDayMs,
  parseDateKey,
} from './time.js';

export { DAY_NAMES };

// Граница завершения недели по московскому времени.
// Если время окончания занятия неизвестно (null), неделя консервативно
// считается идущей до конца учебного дня (23:59:59 MSK) последнего дня.
export function weekFinishedAt(week) {
  if (!week || !isValidDateKey(week.weekStart) || !isValidDateKey(week.weekEnd)) return null;
  let latest = null;
  for (const e of week.entries || []) {
    if (!isValidDateKey(e.date)) continue;
    let endMs;
    if (e.startTime && e.endTime) {
      endMs = utcMsForMoscow(e.date, e.endTime);
    } else {
      endMs = endOfMoscowDayMs(e.date);
    }
    if (endMs !== null && (latest === null || endMs > latest)) latest = endMs;
  }
  if (latest === null) return endOfMoscowDayMs(week.weekEnd);
  return latest;
}

// Занятия недели окончены в момент окончания последнего занятия (по всем
// группам). В этот момент неделя уже считается завершённой — как в конвейере.
export function isWeekFinished(week, now = new Date()) {
  const finish = weekFinishedAt(week);
  if (finish === null) return true;
  return now.getTime() >= finish;
}

// Какая неделя показывается сейчас и есть ли повод для предупреждений.
// Клиент сам переключает ACTIVE/NEXT по московским часам, даже офлайн.
export function resolveEffectiveWeeks(doc, now = new Date()) {
  const active = doc && doc.active ? doc.active : null;
  const next = doc && doc.next ? doc.next : null;
  const nowMs = now.getTime();
  const todayKey = moscowDateKey(now);
  let primary = null;
  let upcoming = null;
  let stale = false;

  if (active) {
    if (!isWeekFinished(active, now)) {
      primary = active;
      upcoming = next;
    } else if (next) {
      primary = next; // неделя ACTIVE завершилась — показываем сохранённую NEXT
      stale = isWeekFinished(next, now);
    } else {
      primary = active;
      stale = true;
    }
  } else if (next) {
    primary = next;
    stale = isWeekFinished(next, now);
  }

  const future = Boolean(primary && primary.weekStart > todayKey);
  const groupsSet = new Set();
  if (active) for (const g of active.groups || []) groupsSet.add(g);
  if (next) for (const g of next.groups || []) groupsSet.add(g);
  const knownGroups = sortGroupNames([...groupsSet]);

  return { primary, upcoming, stale, future, todayKey, nowMs, knownGroups };
}

export function sortGroupNames(groups) {
  const unique = [...new Set(groups.filter((g) => typeof g === 'string' && g.length > 0))];
  let collator = null;
  try {
    collator = new Intl.Collator('ru', { numeric: true, sensitivity: 'base' });
  } catch {
    collator = null;
  }
  return unique.sort((a, b) => (collator ? collator.compare(a, b) : a < b ? -1 : a > b ? 1 : 0));
}

// Все занятия группы по порядку: дата, время начала (неизвестное — в конец дня),
// номер пары, подгруппа, предмет. Это стабильный порядок показа.
export function entriesForGroup(week, group) {
  if (!week || !Array.isArray(week.entries)) return [];
  const list = week.entries.filter((e) => e.groupName === group);
  return list.sort(compareEntriesForDisplay);
}

export function compareEntriesForDisplay(a, b) {
  if (a.date !== b.date) return a.date < b.date ? -1 : 1;
  const at = a.startTime || '99:99';
  const bt = b.startTime || '99:99';
  if (at !== bt) return at < bt ? -1 : 1;
  if (a.lessonNumber !== b.lessonNumber) return a.lessonNumber - b.lessonNumber;
  const as = a.subgroup || '';
  const bs = b.subgroup || '';
  if (as !== bs) return as < bs ? -1 : 1;
  const aId = a.entryId || '';
  const bId = b.entryId || '';
  if (aId !== bId) return aId < bId ? -1 : aId > bId ? 1 : 0;
  const aSubj = a.subject || '';
  const bSubj = b.subject || '';
  return aSubj < bSubj ? -1 : aSubj > bSubj ? 1 : 0;
}

export function entryTimeRange(entry) {
  if (entry.startTime && entry.endTime) return `${entry.startTime}–${entry.endTime}`;
  return 'время не указано';
}

export function entryStartMs(entry) {
  if (!entry.startTime || !isValidDateKey(entry.date)) return null;
  return utcMsForMoscow(entry.date, entry.startTime);
}

export function entryEndMs(entry) {
  if (!entry.startTime || !entry.endTime || !isValidDateKey(entry.date)) return null;
  return utcMsForMoscow(entry.date, entry.endTime);
}

function withTiming(entry) {
  return {
    entry,
    startMs: entryStartMs(entry),
    endMs: entryEndMs(entry),
  };
}

// Живое состояние для выбранной группы в момент now:
//  kind = 'current' | 'next' | 'unknown-today' | 'unknown-future' | 'none'.
// В state.current / state.next лежат занятия с startMs/endMs.
// unknownToday — занятия без времени на сегодня (упоминаются явно, без счётчика).
export function computeLiveState(doc, group, now = new Date()) {
  const nowMs = now.getTime();
  const todayKey = moscowDateKey(now);
  const effective = resolveEffectiveWeeks(doc, now);
  const { primary, upcoming, stale } = effective;

  if (!primary) {
    return {
      kind: 'none',
      stale: false,
      noData: true,
      current: [],
      next: [],
      unknownToday: [],
      unknownLessons: [],
      unknownDate: null,
      effective,
    };
  }

  const all = entriesForGroup(primary, group);
  if (upcoming && upcoming.weekStart !== primary.weekStart) {
    all.push(...entriesForGroup(upcoming, group));
  }

  const timed = [];
  const unknown = [];
  for (const e of all) {
    if (e.startTime && e.endTime) {
      const startMs = entryStartMs(e);
      const endMs = entryEndMs(e);
      if (startMs !== null && endMs !== null) timed.push({ entry: e, startMs, endMs });
    } else if (e.date >= todayKey) {
      unknown.push(e);
    }
  }
  timed.sort((a, b) => {
    if (a.startMs !== b.startMs) return a.startMs - b.startMs;
    if (a.entry.lessonNumber !== b.entry.lessonNumber) return a.entry.lessonNumber - b.entry.lessonNumber;
    return compareEntriesForDisplay(a.entry, b.entry);
  });

  const current = timed.filter((t) => t.startMs <= nowMs && nowMs < t.endMs);
  const future = timed.filter((t) => t.startMs > nowMs);
  const unknownToday = unknown
    .filter((e) => e.date === todayKey)
    .sort(compareEntriesForDisplay);

  if (current.length > 0) {
    return {
      kind: 'current',
      stale: false,
      noData: false,
      current,
      next: [],
      unknownToday,
      unknownLessons: [],
      unknownDate: null,
      effective,
    };
  }

  if (future.length > 0) {
    const firstStart = future[0].startMs;
    const next = future.filter((t) => t.startMs === firstStart);
    return {
      kind: 'next',
      stale: false,
      noData: false,
      current: [],
      next,
      startsAt: firstStart,
      startsInMs: firstStart - nowMs,
      date: next[0].entry.date,
      unknownToday,
      unknownLessons: [],
      unknownDate: null,
      effective,
    };
  }

  if (unknownToday.length > 0) {
    return {
      kind: 'unknown-today',
      stale: false,
      noData: false,
      current: [],
      next: [],
      unknownToday,
      unknownLessons: unknownToday,
      unknownDate: todayKey,
      effective,
    };
  }

  const futureUnknown = unknown.filter((e) => e.date > todayKey).sort(compareEntriesForDisplay);
  if (futureUnknown.length > 0) {
    const firstDate = futureUnknown[0].date;
    const lessons = futureUnknown.filter((e) => e.date === firstDate);
    return {
      kind: 'unknown-future',
      stale: Boolean(stale),
      noData: false,
      current: [],
      next: [],
      unknownToday: [],
      unknownLessons: lessons,
      unknownDate: firstDate,
      effective,
    };
  }

  return {
    kind: 'none',
    stale: Boolean(stale),
    noData: false,
    current: [],
    next: [],
    unknownToday: [],
    unknownLessons: [],
    unknownDate: null,
    effective,
  };
}

// Дата, чьё расписание показывать списком под живым блоком:
// пока сегодня ещё есть занятия — сегодня; после окончания всех пар сегодня —
// день следующей пары (завтра или ближайший учебный день); когда занятий
// больше нет (none) — списка нет.
export function dayListDateFor(live, todayKey) {
  if (!live) return null;
  if (live.kind === 'next' && Array.isArray(live.next) && live.next.length > 0) {
    return live.next[0].entry.date;
  }
  if (live.kind === 'unknown-future' && live.unknownDate) return live.unknownDate;
  if (live.kind === 'current' || live.kind === 'unknown-today') return todayKey;
  return null;
}

// Минуты, прошедшие с начала занятия (целые, минимум 0).
export function runningMinutes(startMs, nowMs) {
  if (startMs === null || nowMs <= startMs) return 0;
  return Math.floor((nowMs - startMs) / 60000);
}

// Минуты до конца занятия (целые вверх).
export function remainingMs(endMs, nowMs) {
  return Math.max(0, endMs - nowMs);
}

// Этаж по номеру кабинета — повторяет Android floorText (MainActivity.java):
// ищутся трёхзначные числа, не примыкающие к другим цифрам, первая цифра
// (1–9) задаёт этаж. Для зала/неизвестного номера этаж не выдумывается.
// Реализовано без lookbehind для совместимости со старыми Safari.
export function floorInfo(room) {
  const s = typeof room === 'string' ? room : '';
  const floors = [];
  const runRe = /\d+/g;
  let m;
  while ((m = runRe.exec(s)) !== null) {
    const run = m[0];
    if (run.length === 3 && run[0] >= '1' && run[0] <= '9') {
      const f = Number(run[0]);
      if (!floors.includes(f)) floors.push(f);
    }
  }
  if (floors.length === 0) {
    return { floors: [], different: false, text: null };
  }
  if (floors.length === 1) {
    return {
      floors,
      different: false,
      text: `Этаж по номеру кабинета: ${floors[0]}`,
    };
  }
  const listed = floors.join(' и ');
  return {
    floors,
    different: true,
    text: `Кабинеты находятся на разных этажах (по номеру кабинета): ${listed}`,
  };
}

export function subgroupLabel(subgroup) {
  const s = typeof subgroup === 'string' ? subgroup.trim() : '';
  return s ? `Подгруппа ${s}` : '';
}

export function subjectWithSubgroup(entry) {
  const sub = subgroupLabel(entry.subgroup);
  return sub ? `${sub}: ${entry.subject}` : entry.subject;
}

export function roomText(entry) {
  return entry.room && entry.room.trim() ? `Кабинет ${entry.room.trim()}` : 'Кабинет не указан';
}

export function teacherText(entry) {
  return entry.teacher && entry.teacher.trim() ? entry.teacher.trim() : 'Преподаватель не указан';
}

// Ключ состояния для спокойного объявления смены статуса (не на каждый тик).
export function liveStateKey(state) {
  if (!state) return '';
  if (state.kind === 'current') {
    const ids = state.current.map((t) => t.entry.entryId).join(',');
    return `current:${ids}`;
  }
  if (state.kind === 'next') {
    return `next:${state.startsAt}:${state.next.map((t) => t.entry.entryId).join(',')}`;
  }
  if (state.kind === 'unknown-today' || state.kind === 'unknown-future') {
    return `${state.kind}:${state.unknownDate}:${state.unknownLessons.map((e) => e.entryId).join(',')}`;
  }
  return `${state.kind}:${state.stale ? 'stale' : ''}`;
}

// Дни учебной недели (Пн–Сб) с занятиями группы.
export function weekDays(week, group) {
  if (!week || !isValidDateKey(week.weekStart)) return [];
  const entries = entriesForGroup(week, group);
  const days = [];
  const start = parseDateKey(week.weekStart);
  for (let i = 0; i < 6; i += 1) {
    const d = new Date(Date.UTC(start.year, start.month - 1, start.day + i));
    const key = `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}-${String(d.getUTCDate()).padStart(2, '0')}`;
    days.push({
      date: key,
      dayIndex: i + 1,
      dayName: DAY_NAMES[i],
      entries: entries.filter((e) => e.date === key),
    });
  }
  return days;
}

// Вспомогательное: ISO-метка, записанная в локальное хранилище устройства
// (не путать с серверными метками источника — их не подменяем).
export function isoTimestamp(date = new Date()) {
  return date.toISOString().replace(/\.\d{3}Z$/, 'Z');
}
