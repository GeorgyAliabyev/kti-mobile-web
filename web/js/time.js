// Работа со временем. Расписание живёт в московском времени (Europe/Moscow, UTC+3).
// Все вычисления идут от абсолютного момента Date.now(), а не от накопленных секунд.
import { MSK_OFFSET_MINUTES } from './config.js';

export const DAY_NAMES = [
  'Понедельник',
  'Вторник',
  'Среда',
  'Четверг',
  'Пятница',
  'Суббота',
];

export const MONTHS_GENITIVE = [
  'января',
  'февраля',
  'марта',
  'апреля',
  'мая',
  'июня',
  'июля',
  'августа',
  'сентября',
  'октября',
  'ноября',
  'декабря',
];

const MSK_OFFSET_MS = MSK_OFFSET_MINUTES * 60000;
const DAY_MS = 24 * 60 * 60 * 1000;

function pad2(n) {
  return String(n).padStart(2, '0');
}

// Компоненты даты и времени в Москве для произвольного момента.
export function moscowParts(date = new Date()) {
  const ms = date instanceof Date ? date.getTime() : Number(date);
  const t = new Date(ms + MSK_OFFSET_MS);
  const weekday = t.getUTCDay() === 0 ? 7 : t.getUTCDay(); // 1=Пн … 7=Вс
  return {
    year: t.getUTCFullYear(),
    month: t.getUTCMonth() + 1,
    day: t.getUTCDate(),
    hour: t.getUTCHours(),
    minute: t.getUTCMinutes(),
    second: t.getUTCSeconds(),
    weekday,
  };
}

export function moscowDateKey(date = new Date()) {
  const p = moscowParts(date);
  return `${String(p.year).padStart(4, '0')}-${pad2(p.month)}-${pad2(p.day)}`;
}

export function moscowTimeKey(date = new Date()) {
  const p = moscowParts(date);
  return `${pad2(p.hour)}:${pad2(p.minute)}`;
}

// 1=Понедельник … 6=Суббота, 7=Воскресенье.
export function moscowDayIndex(date = new Date()) {
  return moscowParts(date).weekday;
}

export function parseDateKey(dateKey) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(dateKey || ''));
  if (!m) return null;
  const year = Number(m[1]);
  const month = Number(m[2]);
  const day = Number(m[3]);
  const d = new Date(Date.UTC(year, month - 1, day));
  if (d.getUTCFullYear() !== year || d.getUTCMonth() + 1 !== month || d.getUTCDate() !== day) {
    return null;
  }
  return { year, month, day };
}

export function isValidDateKey(dateKey) {
  return parseDateKey(dateKey) !== null;
}

// UTC-момент для московской даты и времени HH:mm.
export function utcMsForMoscow(dateKey, hhmm) {
  const d = parseDateKey(dateKey);
  const tm = /^(\d{2}):(\d{2})$/.exec(String(hhmm || ''));
  if (!d || !tm) return null;
  const hour = Number(tm[1]);
  const minute = Number(tm[2]);
  if (hour > 23 || minute > 59) return null;
  return Date.UTC(d.year, d.month - 1, d.day, hour, minute, 0) - MSK_OFFSET_MS;
}

export function startOfMoscowDayMs(dateKey) {
  return utcMsForMoscow(dateKey, '00:00');
}

export function endOfMoscowDayMs(dateKey) {
  const start = startOfMoscowDayMs(dateKey);
  if (start === null) return null;
  return start + DAY_MS - 1000; // 23:59:59 MSK
}

export function addDaysToDateKey(dateKey, days) {
  const d = parseDateKey(dateKey);
  if (!d) return null;
  const t = new Date(Date.UTC(d.year, d.month - 1, d.day + days));
  return `${String(t.getUTCFullYear()).padStart(4, '0')}-${pad2(t.getUTCMonth() + 1)}-${pad2(t.getUTCDate())}`;
}

export function weekdayOfDateKey(dateKey) {
  const d = parseDateKey(dateKey);
  if (!d) return null;
  const wd = new Date(Date.UTC(d.year, d.month - 1, d.day)).getUTCDay();
  return wd === 0 ? 7 : wd;
}

export function compareDateKeys(a, b) {
  if (a === b) return 0;
  return a < b ? -1 : 1;
}

export function formatDateRu(dateKey) {
  const d = parseDateKey(dateKey);
  if (!d) return '';
  return `${pad2(d.day)}.${pad2(d.month)}.${String(d.year).padStart(4, '0')}`;
}

export function formatDayHeading(dateKey) {
  const d = parseDateKey(dateKey);
  if (!d) return '';
  const wd = weekdayOfDateKey(dateKey);
  const name = wd >= 1 && wd <= 6 ? DAY_NAMES[wd - 1] : 'Воскресенье';
  return `${name}, ${d.day} ${MONTHS_GENITIVE[d.month - 1]}`;
}

// Заголовок списка пар выбранного дня относительно сегодняшнего:
// «Сегодня: понедельник, 21 декабря», «Завтра: вторник, 22 декабря»,
// «Ближайший учебный день: понедельник, 28 декабря».
export function formatDayHeadingRelative(dateKey, todayKey) {
  const heading = formatDayHeading(dateKey);
  if (!heading) return '';
  const lower = `${heading.charAt(0).toLowerCase()}${heading.slice(1)}`;
  if (todayKey && dateKey === todayKey) return `Сегодня: ${lower}`;
  if (todayKey && dateKey === addDaysToDateKey(todayKey, 1)) return `Завтра: ${lower}`;
  return `Ближайший учебный день: ${lower}`;
}

export function formatRange(weekStart, weekEnd) {
  if (!isValidDateKey(weekStart) || !isValidDateKey(weekEnd)) return '';
  return `${formatDateRu(weekStart)}–${formatDateRu(weekEnd)}`;
}

// Отображает UTC-метку ISO (например, 2026-12-20T15:05:00Z) в московском времени.
export function formatMoscowDateTime(iso) {
  if (!iso) return '';
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return '';
  const p = moscowParts(new Date(t));
  return `${pad2(p.day)}.${pad2(p.month)}.${String(p.year).padStart(4, '0')}, ${pad2(p.hour)}:${pad2(p.minute)}`;
}

export function formatMoscowTime(date = new Date()) {
  return moscowTimeKey(date);
}

export function pluralRu(n, one, few, many) {
  const abs = Math.abs(Math.trunc(n));
  const mod100 = abs % 100;
  const mod10 = abs % 10;
  if (mod100 >= 11 && mod100 <= 14) return many;
  if (mod10 === 1) return one;
  if (mod10 >= 2 && mod10 <= 4) return few;
  return many;
}

export function minutesWord(n) {
  return pluralRu(n, 'минуту', 'минуты', 'минут');
}

// Длительность словами для фраз «через …» и «осталось …».
export function hoursWord(n) {
  return pluralRu(n, 'час', 'часа', 'часов');
}

export function formatDurationAccusative(ms) {
  const totalMin = Math.max(1, Math.ceil(ms / 60000));
  const days = Math.floor(totalMin / 1440);
  const rem = totalMin % 1440;
  const hours = Math.floor(rem / 60);
  const mins = rem % 60;
  const parts = [];
  if (days > 0) parts.push(`${days} ${pluralRu(days, 'день', 'дня', 'дней')}`);
  if (hours > 0) parts.push(`${hours} ${hoursWord(hours)}`);
  if (mins > 0) parts.push(`${mins} ${minutesWord(mins)}`);
  if (parts.length === 0) parts.push('меньше минуты');
  return parts.join(' ');
}

// «Через 2 ч 15 мин» / «Через 45 минут» / «Через 1 минуту».
export function formatCountdown(ms) {
  if (ms <= 0) return 'меньше чем через минуту';
  return `через ${formatDurationAccusative(ms)}`;
}

export function formatRemaining(ms) {
  if (ms <= 0) return 'меньше минуты';
  return formatDurationAccusative(ms);
}

export function isIsoUtc(value) {
  return typeof value === 'string' && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$/.test(value);
}

export function parseIsoMs(value) {
  if (!isIsoUtc(value)) return null;
  const t = Date.parse(value);
  return Number.isNaN(t) ? null : t;
}
