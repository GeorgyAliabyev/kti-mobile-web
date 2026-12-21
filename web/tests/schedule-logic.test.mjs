import test from 'node:test';
import assert from 'node:assert/strict';
import {
  weekFinishedAt,
  isWeekFinished,
  resolveEffectiveWeeks,
  entriesForGroup,
  computeLiveState,
  dayListDateFor,
  floorInfo,
  weekDays,
  liveStateKey,
  subjectWithSubgroup,
  roomText,
  teacherText,
} from '../js/schedule-logic.js';

function makeEntry(overrides = {}) {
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
  if (!e.entryId) {
    e.entryId = `${e.groupName}|${e.date}|${e.lessonNumber}|${e.subgroup}`;
  }
  return e;
}

function makeWeek(weekStart, weekEnd, entries, groups = null) {
  const gs = groups || [...new Set(entries.map((e) => e.groupName))];
  return {
    weekStart,
    weekEnd,
    pdfSha256: 'a'.repeat(64),
    semanticSha256: 'b'.repeat(64),
    changedAt: '2026-12-20T15:00:00Z',
    groups: gs,
    entries,
  };
}

const week1 = makeWeek('2026-12-21', '2026-12-26', [
  makeEntry({ lessonNumber: 1, startTime: '08:40', endTime: '10:05', subject: 'История', room: '129' }),
  makeEntry({
    lessonNumber: 2,
    startTime: '10:15',
    endTime: '11:40',
    subject: 'Информатика',
    room: '283/278',
    teacher: 'Лобачева Л.Ю., Мещеряков Л.В.',
  }),
  makeEntry({
    date: '2026-12-22',
    dayIndex: 2,
    dayName: 'Вторник',
    lessonNumber: 1,
    startTime: '08:40',
    endTime: '10:05',
    subject: 'Математика',
    room: '310',
    teacher: 'Петров П.П.',
  }),
  makeEntry({
    date: '2026-12-26',
    dayIndex: 6,
    dayName: 'Суббота',
    lessonNumber: 5,
    startTime: '15:20',
    endTime: '16:45',
    subject: 'Физика',
    room: '310',
    teacher: 'Иванов И.И.',
  }),
]);

const week2 = makeWeek('2026-12-28', '2027-01-02', [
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
  }),
  makeEntry({
    date: '2026-12-29',
    dayIndex: 2,
    dayName: 'Вторник',
    lessonNumber: 1,
    startTime: '08:40',
    endTime: '10:05',
    subject: 'Литература',
    room: '204',
    teacher: 'Сидорова С.С.',
  }),
]);

function doc(active, next = null) {
  return {
    generatedAt: '2026-12-20T15:00:00Z',
    active,
    next,
  };
}

const at = (iso) => new Date(iso);

test('граница завершения недели: обычное время и неизвестное время', () => {
  // последнее занятие субботы 15:20–16:45 MSK = 12:20–13:45 UTC
  const finish = weekFinishedAt(week1);
  assert.equal(finish, Date.parse('2026-12-26T13:45:00Z'));
  assert.equal(isWeekFinished(week1, at('2026-12-26T13:44:59Z')), false);
  assert.equal(isWeekFinished(week1, at('2026-12-26T13:45:00Z')), true); // в момент окончания последней пары
  assert.equal(isWeekFinished(week1, at('2026-12-26T13:45:01Z')), true);

  const unknownWeek = makeWeek('2026-12-21', '2026-12-26', [
    makeEntry({ date: '2026-12-25', dayIndex: 5, dayName: 'Пятница', lessonNumber: 2, startTime: null, endTime: null, timeOriginal: '' }),
  ]);
  // консервативно — до 23:59:59 MSK последнего дня = 20:59:59 UTC
  assert.equal(weekFinishedAt(unknownWeek), Date.parse('2026-12-25T20:59:59Z'));
  assert.equal(isWeekFinished(unknownWeek, at('2026-12-25T20:59:00Z')), false);
  assert.equal(isWeekFinished(unknownWeek, at('2026-12-25T21:00:00Z')), true);
  const emptyWeek = makeWeek('2026-12-21', '2026-12-26', []);
  assert.equal(weekFinishedAt(emptyWeek), Date.parse('2026-12-26T20:59:59Z'));
});

test('ACTIVE и NEXT: выбор недели по московским часам офлайн', () => {
  const d = doc(week1, week2);
  // четверг 24.12 — активна первая неделя
  let eff = resolveEffectiveWeeks(d, at('2026-12-24T09:00:00Z'));
  assert.equal(eff.primary.weekStart, '2026-12-21');
  assert.equal(eff.upcoming.weekStart, '2026-12-28');
  assert.equal(eff.stale, false);
  assert.equal(eff.future, false);
  assert.deepEqual(eff.knownGroups, ['Т-23']);

  // суббота после последнего занятия (16:45 MSK) — клиент сам показывает NEXT
  eff = resolveEffectiveWeeks(d, at('2026-12-26T13:46:00Z'));
  assert.equal(eff.primary.weekStart, '2026-12-28');
  assert.equal(eff.upcoming, null);
  assert.equal(eff.stale, false);
  assert.equal(eff.future, true); // понедельник ещё не наступил

  // воскресенье 27.12 — primary всё ещё будущая неделя с 28.12
  eff = resolveEffectiveWeeks(d, at('2026-12-27T09:00:00Z'));
  assert.equal(eff.primary.weekStart, '2026-12-28');
  assert.equal(eff.future, true);

  // устаревание: активная неделя завершилась, NEXT нет
  eff = resolveEffectiveWeeks(doc(week1), at('2026-12-27T09:00:00Z'));
  assert.equal(eff.primary.weekStart, '2026-12-21');
  assert.equal(eff.stale, true);
});

test('будущая неделя в ACTIVE явно помечается', () => {
  const d = doc(week1);
  const eff = resolveEffectiveWeeks(d, at('2026-12-20T12:00:00Z')); // воскресенье 20.12 MSK
  assert.equal(eff.primary.weekStart, '2026-12-21');
  assert.equal(eff.future, true);
  assert.equal(eff.stale, false);
});

test('живое состояние: до начала, ровно старт, середина, ровно конец, перемена', () => {
  const d = doc(week1);
  // до первой пары: понедельник 08:00 MSK = 05:00 UTC
  let live = computeLiveState(d, 'Т-23', at('2026-12-21T05:00:00Z'));
  assert.equal(live.kind, 'next');
  assert.equal(live.next.length, 1);
  assert.equal(live.next[0].entry.subject, 'История');
  assert.equal(live.startsInMs, 40 * 60000);
  assert.equal(live.date, '2026-12-21');

  // ровно старт 08:40 MSK = 05:40 UTC → уже идёт
  live = computeLiveState(d, 'Т-23', at('2026-12-21T05:40:00Z'));
  assert.equal(live.kind, 'current');
  assert.equal(live.current[0].entry.subject, 'История');
  assert.equal(live.current[0].startMs, Date.parse('2026-12-21T05:40:00Z'));
  assert.equal(live.current[0].endMs, Date.parse('2026-12-21T07:05:00Z'));

  // середина 09:22:30 MSK → 42 полных минуты идёт
  live = computeLiveState(d, 'Т-23', at('2026-12-21T06:22:30Z'));
  assert.equal(live.kind, 'current');
  assert.equal(
    Math.floor((at('2026-12-21T06:22:30Z').getTime() - live.current[0].startMs) / 60000),
    42,
  );

  // ровно конец 10:05 MSK = 07:05 UTC → занятие уже закончилось, перемена до 10:15
  live = computeLiveState(d, 'Т-23', at('2026-12-21T07:05:00Z'));
  assert.equal(live.kind, 'next');
  assert.equal(live.next[0].entry.subject, 'Информатика');
  assert.equal(live.startsInMs, 10 * 60000);

  // перемена 10:10 MSK
  live = computeLiveState(d, 'Т-23', at('2026-12-21T07:10:00Z'));
  assert.equal(live.kind, 'next');
  assert.equal(live.next[0].entry.lessonNumber, 2);
  assert.equal(live.startsInMs, 5 * 60000);
});

test('живое состояние: после последнего, следующий день, воскресенье, будущая неделя', () => {
  const d = doc(week1, week2);
  // понедельник после всех пар 11:50 MSK = 08:50 UTC → следующий день, вторник
  let live = computeLiveState(d, 'Т-23', at('2026-12-21T08:50:00Z'));
  assert.equal(live.kind, 'next');
  assert.equal(live.next[0].entry.subject, 'Математика');
  assert.equal(live.date, '2026-12-22');

  // после последнего занятия субботы (16:46 MSK) → первое занятие следующей недели
  live = computeLiveState(d, 'Т-23', at('2026-12-26T13:46:00Z'));
  assert.equal(live.kind, 'next');
  assert.equal(live.next[0].entry.subject, 'Русский язык');
  assert.equal(live.date, '2026-12-28');
  assert.equal(live.startsInMs, Date.parse('2026-12-28T05:40:00Z') - Date.parse('2026-12-26T13:46:00Z'));

  // воскресенье 27.12: занятий сегодня нет, ближайшее — понедельник 28.12
  live = computeLiveState(d, 'Т-23', at('2026-12-27T09:00:00Z'));
  assert.equal(live.kind, 'next');
  assert.equal(live.next[0].entry.subject, 'Русский язык');
  assert.equal(live.date, '2026-12-28');

  // будущая неделя получена заранее в воскресенье 20.12
  live = computeLiveState(doc(week1), 'Т-23', at('2026-12-20T12:00:00Z'));
  assert.equal(live.kind, 'next');
  assert.equal(live.date, '2026-12-21');

  // вторая неделя закончилась, NEXT нет → none + stale
  live = computeLiveState(doc(week1, week2), 'Т-23', at('2027-01-03T09:00:00Z'));
  assert.equal(live.kind, 'none');
  assert.equal(live.stale, true);
});

test('дата списка пар: сегодня, пока сегодня есть занятия; после всех пар — следующий учебный день', () => {
  const d = doc(week1, week2);
  // понедельник 09:00 MSK — идёт занятие, список на сегодня
  let live = computeLiveState(d, 'Т-23', at('2026-12-21T06:00:00Z'));
  assert.equal(dayListDateFor(live, '2026-12-21'), '2026-12-21');
  // понедельник 10:05 MSK — перемена, следующая пара ещё сегодня
  live = computeLiveState(d, 'Т-23', at('2026-12-21T07:05:00Z'));
  assert.equal(dayListDateFor(live, '2026-12-21'), '2026-12-21');
  // понедельник 11:50 MSK — все пары дня закончились, список на вторник
  live = computeLiveState(d, 'Т-23', at('2026-12-21T08:50:00Z'));
  assert.equal(live.kind, 'next');
  assert.equal(dayListDateFor(live, '2026-12-21'), '2026-12-22');
  // суббота после последней пары — ближайший учебный день следующей недели
  live = computeLiveState(d, 'Т-23', at('2026-12-26T13:46:00Z'));
  assert.equal(dayListDateFor(live, '2026-12-26'), '2026-12-28');
  // воскресенье — без пары — ближайший учебный день понедельник
  live = computeLiveState(d, 'Т-23', at('2026-12-27T09:00:00Z'));
  assert.equal(dayListDateFor(live, '2026-12-27'), '2026-12-28');
  // занятий больше нет — списка нет
  live = computeLiveState(d, 'Т-23', at('2027-01-03T09:00:00Z'));
  assert.equal(live.kind, 'none');
  assert.equal(dayListDateFor(live, '2027-01-03'), null);
  // занятие с неизвестным временем в будущем — список на его дату
  const w = makeWeek('2026-12-21', '2026-12-26', [
    makeEntry({ date: '2026-12-23', dayIndex: 3, dayName: 'Среда', startTime: null, endTime: null, timeOriginal: '', subject: 'Физкультура' }),
  ]);
  live = computeLiveState(doc(w), 'Т-23', at('2026-12-21T09:00:00Z'));
  assert.equal(live.kind, 'unknown-future');
  assert.equal(dayListDateFor(live, '2026-12-21'), '2026-12-23');
});

test('неизвестное время: явное состояние без выдуманного счётчика', () => {
  const w = makeWeek('2026-12-21', '2026-12-26', [
    makeEntry({
      date: '2026-12-21',
      dayIndex: 1,
      dayName: 'Понедельник',
      lessonNumber: 2,
      startTime: null,
      endTime: null,
      timeOriginal: '',
      subject: 'Физкультура',
      room: '310/312',
    }),
  ]);
  const d = doc(w);
  let live = computeLiveState(d, 'Т-23', at('2026-12-21T09:00:00Z'));
  assert.equal(live.kind, 'unknown-today');
  assert.equal(live.startsAt, undefined);
  assert.equal(live.unknownToday.length, 1);
  assert.equal(live.unknownLessons[0].subject, 'Физкультура');

  // на следующий день прошедшее занятие с неизвестным временем не считается ближайшим
  live = computeLiveState(d, 'Т-23', at('2026-12-22T09:00:00Z'));
  assert.equal(live.kind, 'none');
  assert.equal(live.unknownLessons.length, 0);

  const w2 = makeWeek('2026-12-21', '2026-12-26', [
    makeEntry({
      date: '2026-12-23',
      dayIndex: 3,
      dayName: 'Среда',
      lessonNumber: 1,
      startTime: null,
      endTime: null,
      timeOriginal: '',
      subject: 'Физкультура',
      room: '310/312',
    }),
  ]);
  live = computeLiveState(doc(w2), 'Т-23', at('2026-12-21T09:00:00Z'));
  assert.equal(live.kind, 'unknown-future');
  assert.equal(live.unknownDate, '2026-12-23');
  assert.equal(live.unknownLessons[0].subject, 'Физкультура');
});

test('несколько подгрупп одновременно: показываются все варианты', () => {
  const w = makeWeek('2026-12-21', '2026-12-26', [
    makeEntry({ lessonNumber: 1, startTime: '08:40', endTime: '10:05', subgroup: '1', subject: 'Основы права', room: '204', entryId: 'Т-23|2026-12-21|1|1' }),
    makeEntry({ lessonNumber: 1, startTime: '08:40', endTime: '10:05', subgroup: '2', subject: 'Информатика', room: '305', entryId: 'Т-23|2026-12-21|1|2' }),
  ]);
  const live = computeLiveState(doc(w), 'Т-23', at('2026-12-21T06:00:00Z'));
  assert.equal(live.kind, 'current');
  assert.equal(live.current.length, 2);
  assert.deepEqual(
    live.current.map((t) => subjectWithSubgroup(t.entry)).sort(),
    ['Подгруппа 1: Основы права', 'Подгруппа 2: Информатика'],
  );
});

test('этаж по номеру кабинета — правила Android floorText', () => {
  assert.equal(floorInfo('129').text, 'Этаж по номеру кабинета: 1');
  assert.equal(floorInfo('283/278').text, 'Этаж по номеру кабинета: 2');
  assert.equal(floorInfo('310/312').text, 'Этаж по номеру кабинета: 3');
  assert.equal(floorInfo('404').text, 'Этаж по номеру кабинета: 4');
  const diff = floorInfo('101/201');
  assert.equal(diff.different, true);
  assert.deepEqual(diff.floors, [1, 2]);
  assert.match(diff.text, /разных этажах/);
  assert.equal(floorInfo('').text, null);
  assert.equal(floorInfo('Спортзал').text, null);
  assert.equal(floorInfo('12').text, null);
  assert.equal(floorInfo('012').text, null);
  assert.equal(floorInfo('1234').text, null);
  assert.equal(floorInfo('каб. 305').text, 'Этаж по номеру кабинета: 3');
});

test('сортировка занятий, дни недели и служебные подписи', () => {
  const list = entriesForGroup(week1, 'Т-23');
  assert.deepEqual(
    list.map((e) => `${e.date}:${e.lessonNumber}`),
    ['2026-12-21:1', '2026-12-21:2', '2026-12-22:1', '2026-12-26:5'],
  );
  const days = weekDays(week1, 'Т-23');
  assert.equal(days.length, 6);
  assert.equal(days[0].date, '2026-12-21');
  assert.equal(days[0].dayName, 'Понедельник');
  assert.equal(days[5].date, '2026-12-26');
  assert.equal(days[5].entries.length, 1);
  assert.equal(days[4].entries.length, 0);
  assert.equal(roomText(makeEntry({ room: '' })), 'Кабинет не указан');
  assert.equal(teacherText(makeEntry({ teacher: '' })), 'Преподаватель не указан');
  assert.equal(liveStateKey(computeLiveState(doc(week1), 'Т-23', at('2026-12-21T05:40:00Z'))), 'current:Т-23|2026-12-21|1|');
});
