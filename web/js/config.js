// Конфигурация КТИ Мобайл WEB 1.0.1. Все ресурсы локальные, без внешних запросов.
export const APP_VERSION = '1.0.1';
export const SCHEMA_VERSION = 1;
export const TIMEZONE = 'Europe/Moscow';
// Европейское московское время постоянно UTC+3 (с 2014 года без перехода на летнее).
export const MSK_OFFSET_MINUTES = 180;
export const SOURCE_PAGE_URL = 'https://kalachteh.ru/raspisanie';
export const SOURCE_PDF_URL = 'https://kalachteh.ru/schedule/schedule.pdf';
export const FETCH_TIMEOUT_MS = 10000;
export const POLL_INTERVAL_MS = 5 * 60 * 1000;
export const COUNTDOWN_TICK_MS = 1000;

export const COURSES = [1, 2, 3, 4];

// Проверенные соответствия из Android-версии «КТИ Мобайл» 2.2.0.
// Для 09.02.11 обозначение групп неизвестно — НЕ придумываем: пользователь
// выбирает группу из фактического списка JSON.
export const SPECIALTIES = [
  {
    id: '38.02.01',
    name: '38.02.01 Экономика и бухгалтерский учёт (по отраслям)',
    groups: { 1: 'Бух-11', 2: 'Бух-21', 3: 'Бух-31', 4: null },
  },
  {
    id: '38.02.07',
    name: '38.02.07 Банковское дело',
    groups: { 1: 'Б-12', 2: 'Б-22', 3: 'Б-32', 4: null },
  },
  {
    id: '09.02.07',
    name: '09.02.07 Информационные системы и программирование',
    groups: { 1: 'Т-13', 2: 'Т-23', 3: 'Т-33', 4: 'Т-43' },
  },
  {
    id: '09.01.03',
    name: '09.01.03 Оператор информационных систем и ресурсов',
    groups: { 1: 'Оис-14', 2: 'Оис-24', 3: null, 4: null },
  },
  {
    id: '09.02.11',
    name: '09.02.11 Разработка и управление программным обеспечением',
    groups: { 1: null, 2: null, 3: null, 4: null },
  },
];

// Специальности, соответствующие курсу: есть известная группа для курса,
// либо обозначение группы неизвестно (09.02.11) — тогда выбор группы вручную.
export function specialtiesForCourse(course) {
  const c = Number(course);
  if (!COURSES.includes(c)) return [];
  return SPECIALTIES.filter((s) => s.groups[c] || s.id === '09.02.11');
}

export function resolveGroupFor(course, specialtyId) {
  const s = SPECIALTIES.find((x) => x.id === specialtyId);
  if (!s) return null;
  return s.groups[Number(course)] || null;
}

export function specialtyName(specialtyId) {
  const s = SPECIALTIES.find((x) => x.id === specialtyId);
  return s ? s.name : '';
}

export const DISCLAIMER_TEXT = {
  title: 'Важно знать перед началом',
  paragraphs: [
    'Это независимое неофициальное приложение. Оно не является официальным приложением техникума.',
    'Расписание берётся из открытого PDF на официальном сайте техникума и публикуется автоматически. Возможна задержка: сайт проверяется примерно каждые 15 минут, а не в реальном времени.',
    'Если данные приложения расходятся с официальным расписанием, ориентируйтесь на официальное расписание на сайте техникума.',
  ],
  accept: 'Принимаю, продолжить',
};
