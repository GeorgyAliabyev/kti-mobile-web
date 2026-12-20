import test from 'node:test';
import assert from 'node:assert/strict';
import {
  COURSES,
  SPECIALTIES,
  specialtiesForCourse,
  resolveGroupFor,
  APP_VERSION,
  TIMEZONE,
  MSK_OFFSET_MINUTES,
} from '../js/config.js';

test('контрольный пример из ТЗ: 2 курс + 09.02.07 → Т-23', () => {
  assert.equal(resolveGroupFor(2, '09.02.07'), 'Т-23');
  assert.equal(resolveGroupFor(1, '09.02.07'), 'Т-13');
  assert.equal(resolveGroupFor(3, '09.02.07'), 'Т-33');
  assert.equal(resolveGroupFor(4, '09.02.07'), 'Т-43');
});

test('проверенные соответствия групп по курсам', () => {
  assert.equal(resolveGroupFor(1, '38.02.01'), 'Бух-11');
  assert.equal(resolveGroupFor(2, '38.02.01'), 'Бух-21');
  assert.equal(resolveGroupFor(3, '38.02.01'), 'Бух-31');
  assert.equal(resolveGroupFor(1, '38.02.07'), 'Б-12');
  assert.equal(resolveGroupFor(2, '38.02.07'), 'Б-22');
  assert.equal(resolveGroupFor(3, '38.02.07'), 'Б-32');
  assert.equal(resolveGroupFor(1, '09.01.03'), 'Оис-14');
  assert.equal(resolveGroupFor(2, '09.01.03'), 'Оис-24');
});

test('09.02.11: обозначение групп не выдумано — только ручной выбор', () => {
  const s = SPECIALTIES.find((x) => x.id === '09.02.11');
  assert.ok(s);
  for (const c of COURSES) {
    assert.equal(s.groups[c], null);
    assert.equal(resolveGroupFor(c, '09.02.11'), null);
  }
});

test('специальности фильтруются по курсу', () => {
  const c4 = specialtiesForCourse(4).map((s) => s.id);
  assert.deepEqual(c4, ['09.02.07', '09.02.11']);
  const c3 = specialtiesForCourse(3).map((s) => s.id);
  assert.deepEqual(c3, ['38.02.01', '38.02.07', '09.02.07', '09.02.11']);
  const c1 = specialtiesForCourse(1).map((s) => s.id);
  assert.equal(c1.length, 5);
  assert.deepEqual(specialtiesForCourse(0), []);
  assert.deepEqual(specialtiesForCourse(5), []);
});

test('константы конфигурации', () => {
  assert.equal(APP_VERSION, '1.0.0');
  assert.equal(TIMEZONE, 'Europe/Moscow');
  assert.equal(MSK_OFFSET_MINUTES, 180);
});
