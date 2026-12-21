// КТИ Мобайл WEB 1.0.0 — интерфейс доступного PWA-расписания.
// Все данные выводятся через textContent; innerHTML с данными не используется.
import {
  APP_VERSION,
  COURSES,
  DISCLAIMER_TEXT,
  SOURCE_PAGE_URL,
  specialtiesForCourse,
  resolveGroupFor,
  FETCH_TIMEOUT_MS,
  POLL_INTERVAL_MS,
  COUNTDOWN_TICK_MS,
} from './config.js';
import {
  DAY_NAMES,
  moscowDateKey,
  formatDateRu,
  formatDayHeading,
  formatDayHeadingRelative,
  formatRange,
  formatMoscowDateTime,
  minutesWord,
  formatCountdown,
  formatRemaining,
} from './time.js';
import {
  resolveEffectiveWeeks,
  entriesForGroup,
  computeLiveState,
  dayListDateFor,
  weekDays,
  floorInfo,
  subgroupLabel,
  subjectWithSubgroup,
  entryTimeRange,
  entryStartMs,
  entryEndMs,
  runningMinutes,
  liveStateKey,
  isoTimestamp,
} from './schedule-logic.js';
import { validateScheduleDocument } from './validation.js';
import {
  loadSavedSchedule,
  saveSchedule,
  loadSettings,
  saveSettings,
  loadLastDeviceCheck,
  saveLastDeviceCheck,
} from './store.js';
import { createScheduleChecker } from './net.js';

const $ = (id) => document.getElementById(id);

const state = {
  settings: loadSettings(),
  doc: null,
  lastDeviceCheck: loadLastDeviceCheck(),
  view: 'loading',
  networkState: 'idle',
  networkErrorKind: null,
  updateMessage: null,
  renderedUpdateText: null,
  renderedUpdateKind: null,
  wizard: {
    step: 'course',
    course: null,
    specialty: null,
    group: null,
    fromSettings: false,
    notice: '',
    prevStep: 'course',
  },
  selectedGroup: '',
  renderedLiveKey: null,
  renderedLiveGroup: null,
  renderedDocGen: null,
  renderedTodayKey: null,
  renderedDayKey: null,
  tickTimer: null,
  pollTimer: null,
  lastCheckStartedAt: 0,
  checker: null,
  checkingCount: 0,
  dialogTrigger: null,
  dialogLiveEntry: null,
  swWaiting: null,
  swUpdateRequested: false,
  swRegistration: null,
  groupSelectSig: null,
};

let darkQuery = null;

function el(tag, className = '', text = null) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== null && text !== undefined) node.textContent = String(text);
  return node;
}

function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
}

function makeButton(text, className, handler) {
  const btn = el('button', className, text);
  btn.type = 'button';
  btn.dataset.actionKey = text;
  btn.addEventListener('click', handler);
  return btn;
}

// ---------- Тема ----------

function applyTheme() {
  const pref = ['system', 'light', 'dark'].includes(state.settings.theme)
    ? state.settings.theme
    : 'system';
  const dark = pref === 'dark' || (pref === 'system' && darkQuery && darkQuery.matches);
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute('content', dark ? '#0b1220' : '#0b4fc4');
}

// ---------- Просмотр / навигация ----------

function stopTick() {
  if (state.tickTimer) {
    clearInterval(state.tickTimer);
    state.tickTimer = null;
  }
}

function canTick() {
  return (
    state.view === 'app' &&
    state.settings.mode === 'live' &&
    Boolean(state.selectedGroup) &&
    hasRenderableData() &&
    document.visibilityState !== 'hidden'
  );
}

function ensureTick() {
  if (canTick()) {
    if (!state.tickTimer) state.tickTimer = setInterval(tickLive, COUNTDOWN_TICK_MS);
  } else {
    stopTick();
  }
}

function hasRenderableData() {
  return Boolean(state.doc && (state.doc.active || state.doc.next));
}

function showView(name, { focus = true, focusId = null } = {}) {
  const views = ['loading', 'disclaimer', 'wizard', 'app', 'settings'];
  for (const v of views) {
    const node = $(`view-${v}`);
    if (node) node.hidden = v !== name;
  }
  state.view = name;
  $('nav-app').hidden = name !== 'settings';
  $('nav-settings').hidden = name !== 'app';
  if (name !== 'app') {
    stopTick();
    state.renderedLiveKey = null;
  } else {
    renderApp();
    ensureTick();
  }
  if (name === 'settings') renderSettings();
  if (focus) {
    const targetId =
      focusId ||
      (name === 'app'
        ? 'app-view-title'
        : name === 'settings'
          ? 'settings-title'
          : name === 'wizard'
            ? 'wizard-title'
            : name === 'disclaimer'
              ? 'disclaimer-title'
              : 'loading-title');
    const target = $(targetId);
    if (target) {
      if (!target.hasAttribute('tabindex')) target.setAttribute('tabindex', '-1');
      target.focus();
    }
  }
}

// ---------- Дисклеймер ----------

function populateDisclaimer() {
  const title = $('disclaimer-title');
  title.textContent = DISCLAIMER_TEXT.title;
  const body = $('disclaimer-body');
  clear(body);
  for (const text of DISCLAIMER_TEXT.paragraphs) {
    body.appendChild(el('p', '', text));
  }
  const p = el('p', '');
  const a = el('a', '', 'Официальная страница расписания на сайте техникума');
  a.href = SOURCE_PAGE_URL;
  a.target = '_blank';
  a.rel = 'noopener noreferrer';
  p.appendChild(a);
  body.appendChild(p);
  $('disclaimer-accept').textContent = DISCLAIMER_TEXT.accept;
}

// ---------- Мастер настройки ----------

function knownGroups() {
  if (!state.doc) return [];
  return resolveEffectiveWeeks(state.doc, new Date()).knownGroups;
}

function resetWizard(fromSettings) {
  state.wizard = {
    step: 'course',
    course: null,
    specialty: null,
    group: fromSettings ? state.settings.group || null : null,
    fromSettings,
    notice: '',
    prevStep: 'course',
  };
}

function openWizard({ fromSettings = false } = {}) {
  resetWizard(fromSettings);
  renderWizard();
  showView('wizard', { focus: true });
}

function showWizardError(text) {
  const node = $('wizard-error');
  node.textContent = text;
  node.hidden = false;
}

function hideWizardError() {
  const node = $('wizard-error');
  node.textContent = '';
  node.hidden = true;
}

function focusWizardStep() {
  const content = $('wizard-content');
  const legend = content.querySelector('legend, h3');
  if (legend) {
    legend.setAttribute('tabindex', '-1');
    legend.focus();
  } else {
    $('wizard-title').focus();
  }
}

function focusFirstRadio(container) {
  const radio = container.querySelector('input[type="radio"]');
  if (radio) radio.focus();
}

function finishWizard(group) {
  state.settings.group = group;
  state.settings.wizardDone = true;
  saveSettings(state.settings);
  state.selectedGroup = group;
  state.groupSelectSig = null;
  state.renderedLiveKey = null;
  state.wizard.notice = '';
  showView('app', { focus: true, focusId: 'app-view-title' });
}

function chooseSpecialtyAndContinue(w) {
  const mapped = resolveGroupFor(w.course, w.specialty);
  const groups = knownGroups();
  if (!mapped) {
    w.notice =
      'Для этой специальности соответствие групп в приложении не задано. Выберите группу из фактического списка.';
    w.prevStep = 'specialty';
    w.step = 'group';
    w.group = null;
    renderWizard();
    focusWizardStep();
    return;
  }
  if (groups.length === 0) {
    w.notice = `Не удалось проверить наличие группы ${mapped}: расписание ещё не загружено. Загрузите расписание и выберите группу из списка.`;
    w.prevStep = 'specialty';
    w.step = 'group';
    w.group = null;
    renderWizard();
    focusWizardStep();
    return;
  }
  if (groups.includes(mapped)) {
    finishWizard(mapped);
    return;
  }
  w.notice = `Группа ${mapped} не найдена в текущем расписании. Выберите группу из списка.`;
  w.prevStep = 'specialty';
  w.step = 'group';
  w.group = null;
  renderWizard();
  focusWizardStep();
}

function renderWizard() {
  const w = state.wizard;
  const progress = $('wizard-progress');
  const content = $('wizard-content');
  const actions = $('wizard-actions');
  const notice = $('wizard-notice');
  hideWizardError();

  // Запоминаем фокус для восстановления при перерисовке (например, пришёл JSON).
  const prevActive = document.activeElement;
  let restore = null;
  if (
    prevActive &&
    (content.contains(prevActive) || actions.contains(prevActive))
  ) {
    restore = {
      radioName:
        prevActive.matches && prevActive.matches('input[type="radio"]') ? prevActive.name : null,
      radioValue: prevActive.value,
      actionKey: prevActive.dataset ? prevActive.dataset.actionKey || null : null,
    };
  }

  clear(content);
  clear(actions);
  if (w.notice) {
    notice.textContent = w.notice;
    notice.hidden = false;
  } else {
    notice.textContent = '';
    notice.hidden = true;
  }

  if (w.step === 'course') {
    progress.textContent = 'Шаг 1 из 3: выберите курс';
    const fs = el('fieldset', 'wizard-options');
    fs.appendChild(el('legend', '', 'Курс обучения'));
    for (const c of COURSES) {
      const label = el('label', 'radio-label');
      const input = el('input');
      input.type = 'radio';
      input.name = 'wizard-course';
      input.value = String(c);
      input.checked = w.course === c;
      input.addEventListener('change', () => {
        if (input.checked) {
          w.course = c;
          w.notice = '';
          hideWizardError();
        }
      });
      label.appendChild(input);
      label.appendChild(el('span', '', `${c} курс`));
      fs.appendChild(label);
    }
    content.appendChild(fs);

    actions.appendChild(
      makeButton('Далее', 'primary', () => {
        if (!w.course) {
          showWizardError('Выберите курс обучения.');
          focusFirstRadio(content);
          return;
        }
        w.step = 'specialty';
        w.specialty = null;
        w.notice = '';
        renderWizard();
        focusWizardStep();
      }),
    );
    actions.appendChild(
      makeButton('Пропустить', '', () => {
        w.prevStep = 'course';
        w.step = 'group';
        w.notice = '';
        renderWizard();
        focusWizardStep();
      }),
    );
    if (w.fromSettings) {
      actions.appendChild(
        makeButton('Назад', '', () => {
          showView('settings', { focus: true, focusId: 'settings-title' });
        }),
      );
    }
  } else if (w.step === 'specialty') {
    progress.textContent = `Шаг 2 из 3: выберите специальность (${w.course} курс)`;
    const fs = el('fieldset', 'wizard-options');
    fs.appendChild(el('legend', '', 'Специальность'));
    for (const s of specialtiesForCourse(w.course)) {
      const label = el('label', 'radio-label');
      const input = el('input');
      input.type = 'radio';
      input.name = 'wizard-specialty';
      input.value = s.id;
      input.checked = w.specialty === s.id;
      input.addEventListener('change', () => {
        if (input.checked) {
          w.specialty = s.id;
          w.notice = '';
          hideWizardError();
        }
      });
      label.appendChild(input);
      label.appendChild(el('span', '', s.name));
      fs.appendChild(label);
    }
    content.appendChild(fs);

    actions.appendChild(
      makeButton('Далее', 'primary', () => {
        if (!w.specialty) {
          showWizardError('Выберите специальность.');
          focusFirstRadio(content);
          return;
        }
        chooseSpecialtyAndContinue(w);
      }),
    );
    actions.appendChild(
      makeButton('Назад', '', () => {
        w.prevStep = 'course';
        w.step = 'course';
        w.notice = '';
        renderWizard();
        focusWizardStep();
      }),
    );
    actions.appendChild(
      makeButton('Пропустить', '', () => {
        w.prevStep = 'specialty';
        w.step = 'group';
        w.notice = '';
        w.group = null;
        renderWizard();
        focusWizardStep();
      }),
    );
  } else {
    progress.textContent = 'Шаг 3 из 3: выберите группу';
    const groups = knownGroups();
    if (groups.length === 0) {
      const box = el('div', 'card');
      const loading = state.networkState === 'loading' || state.networkState === 'idle';
      box.appendChild(
        el(
          'p',
          '',
          loading
            ? 'Загрузка списка групп… Расписание ещё не получено с сервера.'
            : 'Список групп недоступен: расписание ещё не загружено. Проверьте подключение к интернету и нажмите «Проверить обновление».',
        ),
      );
      content.appendChild(box);
      const retry = makeButton('Проверить обновление', 'primary', () => checkNow({ manual: true }));
      retry.dataset.checkButton = '1';
      retry.disabled = state.checkingCount > 0 || loading;
      if (state.checkingCount > 0) retry.textContent = 'Проверяю…';
      actions.appendChild(retry);
      actions.appendChild(
        makeButton('Назад', '', () => {
          w.step = w.prevStep === 'specialty' && w.course ? 'specialty' : 'course';
          w.notice = '';
          renderWizard();
          focusWizardStep();
        }),
      );
      if (w.fromSettings) {
        actions.appendChild(
          makeButton('Отмена', '', () => {
            showView('settings', { focus: true, focusId: 'settings-title' });
          }),
        );
      }
    } else {
      const fs = el('fieldset', 'wizard-options');
      fs.appendChild(el('legend', '', 'Учебная группа'));
      for (const g of groups) {
        const label = el('label', 'radio-label');
        const input = el('input');
        input.type = 'radio';
        input.name = 'wizard-group';
        input.value = g;
        input.checked = w.group === g;
        input.addEventListener('change', () => {
          if (input.checked) {
            w.group = g;
            hideWizardError();
          }
        });
        label.appendChild(input);
        label.appendChild(el('span', '', g));
        fs.appendChild(label);
      }
      content.appendChild(fs);

      actions.appendChild(
        makeButton('Готово', 'primary', () => {
          const selected = w.group && groups.includes(w.group) ? w.group : null;
          if (!selected) {
            showWizardError('Выберите группу из списка.');
            focusFirstRadio(content);
            return;
          }
          finishWizard(selected);
        }),
      );
      actions.appendChild(
        makeButton('Назад', '', () => {
          w.step = w.prevStep === 'specialty' && w.course ? 'specialty' : 'course';
          w.notice = '';
          renderWizard();
          focusWizardStep();
        }),
      );
      if (w.fromSettings) {
        actions.appendChild(
          makeButton('Отмена', '', () => {
            showView('settings', { focus: true, focusId: 'settings-title' });
          }),
        );
      }
    }
  }

  if (restore) {
    if (restore.radioName) {
      const radios = content.querySelectorAll(`input[type="radio"]`);
      for (const r of radios) {
        if (r.name === restore.radioName && r.value === restore.radioValue) {
          r.focus();
          return;
        }
      }
    }
    if (restore.actionKey) {
      const buttons = actions.querySelectorAll('button');
      for (const b of buttons) {
        if (b.dataset.actionKey === restore.actionKey && !b.disabled) {
          b.focus();
          return;
        }
      }
    }
  }
}

// ---------- Настройки ----------

function renderSettings() {
  document.querySelectorAll('input[name="theme"]').forEach((r) => {
    r.checked = r.value === state.settings.theme;
  });
  const g = state.settings.group;
  $('settings-group-line').textContent = g ? `Текущая группа: ${g}` : 'Группа не выбрана.';
}

// ---------- Состояние данных ----------

function checkErrorSentence(kind) {
  switch (kind) {
    case 'timeout':
      return 'Не удалось получить расписание: превышено время ожидания.';
    case 'network':
      return navigator.onLine === false
        ? 'Нет подключения к интернету.'
        : 'Нет связи с сервером расписания.';
    case 'http':
      return 'Сервер расписания временно недоступен.';
    case 'incompatible':
      return 'Получены данные несовместимого формата — обновите приложение.';
    case 'invalid':
      return 'Полученный файл расписания повреждён или не прошёл проверку.';
    default:
      return 'Не удалось проверить расписание.';
  }
}

function renderStatus() {
  $('status-network').textContent =
    navigator.onLine === false ? 'Нет подключения' : 'В сети';
  $('status-device-check').textContent = state.lastDeviceCheck
    ? formatMoscowDateTime(state.lastDeviceCheck)
    : 'ещё не проверялось';
  const doc = state.doc;
  $('status-source-check').textContent =
    doc && doc.lastSuccessfulSourceCheckAt
      ? formatMoscowDateTime(doc.lastSuccessfulSourceCheckAt)
      : 'нет данных';
  let changedText = 'нет данных';
  if (doc) {
    const eff = resolveEffectiveWeeks(doc, new Date());
    if (eff.primary) changedText = formatMoscowDateTime(eff.primary.changedAt);
    else if (doc.active) changedText = formatMoscowDateTime(doc.active.changedAt);
    else if (doc.next) changedText = formatMoscowDateTime(doc.next.changedAt);
  }
  $('status-lessons-changed').textContent = changedText || 'нет данных';

  const source = $('status-source');
  if (doc && doc.sourceStatus === 'ERROR') {
    source.textContent =
      'Последняя проверка официального сайта не удалась. Показаны данные на момент последней успешной проверки.';
    source.hidden = false;
  } else {
    source.textContent = '';
    source.hidden = true;
  }

  const msg = $('status-message');
  if (doc && doc.message) {
    msg.textContent = `Сообщение системы: ${doc.message}`;
    msg.hidden = false;
  } else {
    msg.textContent = '';
    msg.hidden = true;
  }
}

function renderUpdateMessage() {
  const node = $('update-message');
  if (!state.updateMessage) {
    node.hidden = true;
    node.textContent = '';
    node.classList.remove('ok', 'error', 'info');
    state.renderedUpdateText = null;
    state.renderedUpdateKind = null;
    return;
  }
  const { text, kind } = state.updateMessage;
  node.hidden = false;
  node.classList.remove('ok', 'error', 'info');
  node.classList.add(kind || 'info');
  if (state.renderedUpdateText !== text || state.renderedUpdateKind !== kind) {
    node.textContent = text;
    state.renderedUpdateText = text;
    state.renderedUpdateKind = kind;
  }
}

function renderEmpty() {
  const loading = state.networkState === 'loading' || state.networkState === 'idle';
  $('empty-title').textContent = loading ? 'Загрузка расписания' : 'Расписание пока недоступно';
  let text;
  if (loading) {
    text = 'Получаем расписание с сервера. Пожалуйста, подождите…';
  } else if (state.doc && state.doc.message) {
    text = `${state.doc.message} Сохранённых данных нет. Проверьте подключение к интернету и нажмите «Проверить обновление».`;
  } else {
    const sentence = checkErrorSentence(state.networkErrorKind);
    text = `${sentence} Сохранённых данных нет. Проверьте подключение к интернету и нажмите «Проверить обновление».`;
  }
  $('empty-text').textContent = text;
  const btn = $('empty-retry');
  btn.disabled = state.checkingCount > 0 || loading;
  btn.textContent = state.checkingCount > 0 ? 'Проверяю…' : 'Повторить';
  $('app-empty').hidden = false;
  $('app-main').hidden = true;
}

// ---------- Основной экран ----------

function syncModeToggle() {
  const btn = $('mode-toggle');
  if (!btn) return;
  const week = state.settings.mode === 'week';
  btn.setAttribute('aria-pressed', week ? 'true' : 'false');
}

function renderGroupSelect(groups, selected) {
  const sel = $('group-select');
  const wasFocused = document.activeElement === sel;
  const sig = `${groups.join('\u0001')}|${selected}`;
  if (state.groupSelectSig !== sig) {
    clear(sel);
    if (!selected) {
      const placeholder = el('option', '', 'Выберите группу');
      placeholder.value = '';
      sel.appendChild(placeholder);
    }
    for (const g of groups) {
      const opt = el('option', '', g);
      opt.value = g;
      sel.appendChild(opt);
    }
    sel.value = selected;
    state.groupSelectSig = sig;
  } else if (sel.value !== selected) {
    sel.value = selected;
  }
  if (wasFocused) {
    try {
      sel.focus();
    } catch {
      /* noop */
    }
  }
}

function renderStaleNotice(eff) {
  if (eff && eff.stale && eff.primary) {
    $('stale-text').textContent = `Новое расписание ещё не получено. Показано расписание на ${formatRange(eff.primary.weekStart, eff.primary.weekEnd)} — эта неделя уже завершилась.`;
    $('stale-notice').hidden = false;
  } else {
    $('stale-notice').hidden = true;
    $('stale-text').textContent = '';
  }
}

function renderApp() {
  const now = new Date();
  syncModeToggle();
  renderStatus();
  renderUpdateMessage();
  if (!hasRenderableData()) {
    $('unknown-group-notice').hidden = true;
    $('stale-notice').hidden = true;
    stopTick();
    state.renderedLiveKey = null;
    state.groupSelectSig = null;
    renderEmpty();
    return;
  }
  $('app-empty').hidden = true;
  $('app-main').hidden = false;

  const eff = resolveEffectiveWeeks(state.doc, now);
  const groups = eff.knownGroups;

  let selected = state.settings.group;
  if (!groups.includes(selected)) {
    selected = '';
    const saved = state.settings.group;
    $('unknown-group-text').textContent = saved
      ? `Ранее выбранная группа «${saved}» отсутствует в текущем расписании. Выберите группу из списка или настройте её заново.`
      : 'Группа не выбрана. Выберите группу из списка.';
    $('unknown-group-notice').hidden = false;
  } else {
    $('unknown-group-notice').hidden = true;
  }
  state.selectedGroup = selected;
  renderGroupSelect(groups, selected);
  renderStaleNotice(eff);

  if (!selected) {
    $('live-section').hidden = true;
    $('week-section').hidden = true;
    stopTick();
    state.renderedLiveKey = null;
    state.renderedLiveGroup = null;
    return;
  }

  if (state.settings.mode === 'week') {
    $('live-section').hidden = true;
    $('week-section').hidden = false;
    stopTick();
    renderWeekSection(eff, selected);
  } else {
    $('live-section').hidden = false;
    $('week-section').hidden = true;
    renderLiveSection(now, { fromTick: false });
    ensureTick();
  }
}

// ---------- Неделя ----------

function appendLessonSummary(btn, entry) {
  btn.appendChild(el('span', 'lesson-number', `Пара ${entry.lessonNumber}`));
  btn.appendChild(document.createTextNode(' '));
  btn.appendChild(el('span', 'lesson-subject', subjectWithSubgroup(entry)));
  btn.appendChild(document.createTextNode(' '));
  btn.appendChild(el('span', 'lesson-time', entryTimeRange(entry)));
}

function createLessonButton(entry) {
  const btn = el('button', 'lesson-card');
  btn.type = 'button';
  btn.setAttribute('aria-haspopup', 'dialog');
  appendLessonSummary(btn, entry);
  btn.addEventListener('click', () => openLessonDialog(entry, btn));
  return btn;
}

function createLiveLessonButton(entry, statusNode = null) {
  const btn = el('button', 'live-lesson lesson-card');
  btn.type = 'button';
  btn.setAttribute('aria-haspopup', 'dialog');
  appendLessonSummary(btn, entry);
  if (statusNode) {
    btn.appendChild(document.createTextNode(' '));
    btn.appendChild(statusNode);
  }
  btn.addEventListener('click', () => openLessonDialog(entry, btn, { live: true }));
  return btn;
}

function buildLessonList(entries) {
  const ul = el('ul', 'lesson-list');
  for (const entry of entries) {
    const li = el('li', '');
    li.appendChild(createLessonButton(entry));
    ul.appendChild(li);
  }
  return ul;
}

function renderWeekSection(eff, group) {
  const week = eff.primary;
  if (!week) return;
  renderStaleNotice(eff);
  const range = formatRange(week.weekStart, week.weekEnd);
  $('week-title').textContent = eff.future
    ? `Будущая неделя: ${range}`
    : `Расписание на ${range}`;
  const note = $('week-future-note');
  if (eff.future) {
    note.textContent = `Показано расписание на будущую неделю ${range}. Когда она начнётся, занятия отобразятся автоматически.`;
    note.hidden = false;
  } else {
    note.textContent = '';
    note.hidden = true;
  }
  const container = $('week-days');
  clear(container);
  const days = weekDays(week, group);
  for (const day of days) {
    const sec = el('section', 'day');
    const headingId = `day-${day.date}`;
    const h = el('h3', '', formatDayHeading(day.date));
    h.id = headingId;
    sec.setAttribute('aria-labelledby', headingId);
    sec.appendChild(h);
    if (day.entries.length === 0) {
      sec.appendChild(el('p', 'day-empty', 'Занятий нет.'));
    } else {
      sec.appendChild(buildLessonList(day.entries));
    }
    container.appendChild(sec);
  }
}

// ---------- Живой блок ----------

function buildCurrentDynamics(item, nowMs) {
  const e = item.entry;
  const mins = runningMinutes(item.startMs, nowMs);
  const line = el('span', 'live-countdown');
  line.appendChild(document.createTextNode('Идёт уже '));
  const runSpan = el('span', '', `${mins} ${minutesWord(mins)}`);
  runSpan.dataset.dyn = 'running';
  runSpan.dataset.entry = e.entryId;
  line.appendChild(runSpan);
  line.appendChild(document.createTextNode(`. Закончится в ${e.endTime}, осталось `));
  const remSpan = el('span', '', formatRemaining(item.endMs - nowMs));
  remSpan.dataset.dyn = 'remaining';
  remSpan.dataset.entry = e.entryId;
  line.appendChild(remSpan);
  line.appendChild(document.createTextNode('.'));
  return line;
}

function buildNextDynamics(entry, startsAt, nowMs) {
  const line = el('span', 'live-countdown');
  line.appendChild(document.createTextNode('Начнётся '));
  const span = el('span', '', formatCountdown(startsAt - nowMs));
  span.dataset.dyn = 'countdown';
  span.dataset.entry = entry.entryId;
  line.appendChild(span);
  line.appendChild(document.createTextNode('.'));
  return line;
}

function renderLiveBlock(live, now, todayKey) {
  const block = $('live-block');
  clear(block);
  block.classList.remove('is-empty');
  const nowMs = now.getTime();

  if (live.kind === 'current') {
    for (const item of live.current) {
      block.appendChild(createLiveLessonButton(item.entry, buildCurrentDynamics(item, nowMs)));
    }
  } else if (live.kind === 'next') {
    for (const item of live.next) {
      block.appendChild(
        createLiveLessonButton(item.entry, buildNextDynamics(item.entry, live.startsAt, nowMs)),
      );
    }
  } else if (live.kind === 'unknown-today') {
    for (const e of live.unknownToday) block.appendChild(createLiveLessonButton(e));
  } else if (live.kind === 'unknown-future') {
    for (const e of live.unknownLessons) block.appendChild(createLiveLessonButton(e));
  } else {
    block.classList.add('is-empty');
    block.appendChild(
      el(
        'p',
        '',
        live.stale
          ? 'Новое расписание ещё не получено. В показанном расписании занятий для вашей группы нет.'
          : 'В известном расписании для вашей группы больше нет занятий.',
      ),
    );
  }
}

function renderUnknownToday(live) {
  const node = $('live-unknown-today');
  if ((live.kind === 'current' || live.kind === 'next') && live.unknownToday.length > 0) {
    const parts = live.unknownToday.map(
      (e) => `${subjectWithSubgroup(e)}, пара ${e.lessonNumber}`,
    );
    node.textContent = `Сегодня также есть занятие, время которого не указано: ${parts.join('; ')}.`;
    node.hidden = false;
  } else {
    node.textContent = '';
    node.hidden = true;
  }
}

function entriesForDay(eff, group, dateKey) {
  const weeks = [];
  if (eff && eff.primary) weeks.push(eff.primary);
  if (
    eff &&
    eff.upcoming &&
    (!eff.primary || eff.upcoming.weekStart !== eff.primary.weekStart)
  ) {
    weeks.push(eff.upcoming);
  }
  const out = [];
  for (const week of weeks) {
    if (dateKey < week.weekStart || dateKey > week.weekEnd) continue;
    out.push(...entriesForGroup(week, group).filter((e) => e.date === dateKey));
  }
  return out;
}

function renderDayList(eff, group, dayKey, todayKey, excludeIds) {
  const title = $('day-title');
  const container = $('day-list');
  clear(container);
  if (!dayKey) {
    title.textContent = '';
    title.hidden = true;
    return;
  }
  let entries = entriesForDay(eff, group, dayKey);
  if (entries.length > 0 && excludeIds && excludeIds.size > 0) {
    entries = entries.filter((e) => !excludeIds.has(e.entryId));
  }
  if (entries.length === 0) {
    title.textContent = '';
    title.hidden = true;
    return;
  }
  title.textContent = formatDayHeadingRelative(dayKey, todayKey);
  title.hidden = false;
  container.appendChild(buildLessonList(entries));
}

function describeLiveState(live) {
  if (live.kind === 'current') {
    const parts = live.current.map(
      (t) => `${subjectWithSubgroup(t.entry)} до ${t.entry.endTime}`,
    );
    return live.current.length > 1
      ? `Сейчас идут занятия: ${parts.join('; ')}.`
      : `Сейчас идёт занятие: ${parts[0]}.`;
  }
  if (live.kind === 'next') {
    const items = live.next.map(
      (t) =>
        `${subjectWithSubgroup(t.entry)}, ${formatDayHeading(t.entry.date)}, ${entryTimeRange(t.entry)}`,
    );
    const startsIn =
      typeof live.startsAt === 'number'
        ? ` Начнётся ${formatCountdown(live.startsAt - Date.now())}.`
        : '';
    return `Сейчас занятий нет. Следующее занятие: ${items.join('; ')}.${startsIn}`;
  }
  if (live.kind === 'unknown-today' || live.kind === 'unknown-future') {
    const items = live.unknownLessons.map((e) => subjectWithSubgroup(e));
    return `Есть занятие, время которого не указано: ${items.join('; ')}.`;
  }
  return live.stale
    ? 'Новое расписание ещё не получено.'
    : 'В расписании больше нет занятий.';
}

function announceLiveState(live) {
  const region = $('live-region-announce');
  const text = describeLiveState(live);
  if (region.textContent === text) {
    region.textContent = '';
    setTimeout(() => {
      region.textContent = text;
    }, 50);
  } else {
    region.textContent = text;
  }
}

function renderLiveSection(now, { fromTick = false } = {}) {
  const group = state.selectedGroup;
  const doc = state.doc;
  if (!group || !doc) return;
  const live = computeLiveState(doc, group, now);
  const key = liveStateKey(live);
  const todayKey = moscowDateKey(now);
  const eff = live.effective;
  const primary = eff.primary;
  renderStaleNotice(eff);

  const prevKey = state.renderedLiveKey;
  const prevGroup = state.renderedLiveGroup;
  const prevDocGen = state.renderedDocGen;

  const futureNote = $('live-future-note');
  if (eff.future && primary) {
    futureNote.textContent = `Показано расписание на будущую неделю ${formatRange(primary.weekStart, primary.weekEnd)}.`;
    futureNote.hidden = false;
  } else {
    futureNote.textContent = '';
    futureNote.hidden = true;
  }

  let liveTitle = 'Ближайшее занятие';
  if (live.kind === 'current') {
    liveTitle = live.current.length > 1 ? 'Сейчас идут занятия' : 'Сейчас идёт занятие';
  } else if (live.kind === 'next') {
    const first = live.next[0];
    const daySuffix =
      first && first.entry.date !== todayKey
        ? ` — ${formatDayHeading(first.entry.date)}`
        : '';
    liveTitle = `Следующее занятие${daySuffix}`;
  } else if (live.kind === 'unknown-today') {
    liveTitle = 'Время занятия не указано';
  } else if (live.kind === 'unknown-future') {
    liveTitle = `Время занятия не указано — ${formatDayHeading(live.unknownDate)}`;
  } else if (live.kind === 'none') {
    liveTitle = 'Занятия';
  }
  $('live-title').textContent = liveTitle;

  renderLiveBlock(live, now, todayKey);
  renderUnknownToday(live);
  const shownIds = new Set();
  if (live.kind === 'current') {
    live.current.forEach((t) => shownIds.add(t.entry.entryId));
  } else if (live.kind === 'next') {
    live.next.forEach((t) => shownIds.add(t.entry.entryId));
  } else if (live.kind === 'unknown-today') {
    live.unknownToday.forEach((e) => shownIds.add(e.entryId));
  } else if (live.kind === 'unknown-future') {
    live.unknownLessons.forEach((e) => shownIds.add(e.entryId));
  }
  const dayKey = dayListDateFor(live, todayKey);
  renderDayList(eff, group, dayKey, todayKey, shownIds);
  state.renderedTodayKey = todayKey;
  state.renderedDayKey = dayKey;
  updateDialogLive(now);

  const sameContext = prevGroup === group;
  const changed = prevKey !== null && prevKey !== key;
  const docChanged = prevDocGen !== doc.generatedAt;
  if (
    changed &&
    sameContext &&
    state.view === 'app' &&
    ((fromTick && state.settings.mode === 'live') || (!fromTick && docChanged))
  ) {
    announceLiveState(live);
  }
  state.renderedLiveKey = key;
  state.renderedLiveGroup = group;
  state.renderedDocGen = doc.generatedAt;
}

function updateLiveDynamics(live, now) {
  const block = $('live-block');
  const nodes = block.querySelectorAll('[data-dyn]');
  const nowMs = now.getTime();
  for (const node of nodes) {
    const kind = node.dataset.dyn;
    const id = node.dataset.entry;
    let text = null;
    if (kind === 'running') {
      const item = live.current.find((t) => t.entry.entryId === id);
      if (!item) continue;
      const m = runningMinutes(item.startMs, nowMs);
      text = `${m} ${minutesWord(m)}`;
    } else if (kind === 'remaining') {
      const item = live.current.find((t) => t.entry.entryId === id);
      if (!item) continue;
      text = formatRemaining(item.endMs - nowMs);
    } else if (kind === 'countdown') {
      if (live.startsAt === undefined) continue;
      text = formatCountdown(live.startsAt - nowMs);
    }
    if (text !== null && node.textContent !== text) node.textContent = text;
  }
  updateDialogLive(now);
}

function tickLive() {
  if (
    state.view !== 'app' ||
    state.settings.mode !== 'live' ||
    !state.selectedGroup ||
    !state.doc ||
    document.visibilityState === 'hidden'
  ) {
    return;
  }
  const now = new Date();
  const live = computeLiveState(state.doc, state.selectedGroup, now);
  const key = liveStateKey(live);
  const todayKey = moscowDateKey(now);
  if (
    key !== state.renderedLiveKey ||
    todayKey !== state.renderedTodayKey ||
    state.renderedLiveGroup !== state.selectedGroup
  ) {
    renderStatus();
    renderLiveSection(now, { fromTick: true });
    return;
  }
  updateLiveDynamics(live, now);
}

// ---------- Диалог занятия ----------

function dialogLiveText(entry, nowMs) {
  const startMs = entryStartMs(entry);
  const endMs = entryEndMs(entry);
  if (startMs === null || endMs === null) return '';
  if (nowMs >= endMs) return `Занятие закончилось в ${entry.endTime}.`;
  if (nowMs >= startMs) {
    const m = runningMinutes(startMs, nowMs);
    return `Идёт уже ${m} ${minutesWord(m)}. Закончится в ${entry.endTime}, осталось ${formatRemaining(endMs - nowMs)}.`;
  }
  return `До начала: ${formatCountdown(startMs - nowMs)}.`;
}

function updateDialogLive(now) {
  const entry = state.dialogLiveEntry;
  if (!entry) return;
  const node = document.querySelector('#lesson-dialog [data-dialog-live]');
  if (!node) return;
  const text = dialogLiveText(entry, now.getTime());
  if (node.textContent !== text) node.textContent = text;
}

function openLessonDialog(entry, trigger, { live = false } = {}) {
  const dialog = $('lesson-dialog');
  state.dialogTrigger = trigger || null;
  state.dialogLiveEntry = live ? entry : null;
  $('lesson-dialog-title').textContent = subjectWithSubgroup(entry);
  const body = $('lesson-dialog-body');
  clear(body);
  const dl = el('dl', 'detail-list');
  const add = (term, value) => {
    dl.appendChild(el('dt', '', term));
    dl.appendChild(el('dd', '', value));
  };
  add('Группа', entry.groupName);
  const dayName = entry.dayName || DAY_NAMES[(entry.dayIndex || 1) - 1] || '';
  add('День', `${dayName}, ${formatDateRu(entry.date)}`);
  add('Пара', String(entry.lessonNumber));
  add(
    'Время',
    entry.startTime && entry.endTime ? `${entry.startTime}–${entry.endTime}` : 'не указано',
  );
  add('Предмет', entry.subject);
  if (subgroupLabel(entry.subgroup)) add('Подгруппа', entry.subgroup);
  add('Кабинет', entry.room && entry.room.trim() ? entry.room : 'не указан');
  const fl = floorInfo(entry.room);
  add('Этаж', fl.text || 'не определяется по номеру кабинета');
  add(
    'Преподаватель',
    entry.teacher && entry.teacher.trim() ? entry.teacher : 'не указан',
  );
  body.appendChild(dl);
  if (!entry.startTime || !entry.endTime) {
    body.appendChild(
      el('p', 'muted', 'В расписании не указано время начала и окончания занятия.'),
    );
  } else if (state.dialogLiveEntry) {
    const liveLine = el('p', 'live-countdown');
    liveLine.dataset.dialogLive = '1';
    liveLine.textContent = dialogLiveText(entry, Date.now());
    body.appendChild(liveLine);
  }
  if (typeof dialog.showModal === 'function') {
    if (dialog.open) dialog.close();
    dialog.showModal();
  } else {
    dialog.setAttribute('open', '');
  }
  const heading = $('lesson-dialog-title');
  if (heading) heading.focus();
}

// ---------- Проверка обновлений ----------

function setCheckingUI() {
  const checking = state.checkingCount > 0;
  const mainBtn = $('check-update');
  if (mainBtn) {
    mainBtn.disabled = checking;
    mainBtn.textContent = checking ? 'Проверяю…' : 'Проверить обновление';
  }
  const retry = $('empty-retry');
  if (retry) {
    const loading = state.networkState === 'loading' || state.networkState === 'idle';
    retry.disabled = checking || loading;
    retry.textContent = checking ? 'Проверяю…' : 'Повторить';
  }
  document.querySelectorAll('[data-check-button]').forEach((b) => {
    b.disabled = checking;
    if (checking) {
      if (!b.dataset.originalText) b.dataset.originalText = b.textContent;
      b.textContent = 'Проверяю…';
    } else if (b.dataset.originalText) {
      b.textContent = b.dataset.originalText;
      delete b.dataset.originalText;
    }
  });
}

async function checkNow({ manual = false } = {}) {
  if (!state.checker) return;
  const hadError = state.networkState === 'error';
  state.checkingCount += 1;
  state.networkState = 'loading';
  state.lastCheckStartedAt = Date.now();
  if (manual) state.updateMessage = { text: 'Проверяю обновление…', kind: 'info' };
  setCheckingUI();
  if (state.view === 'app') {
    if (!hasRenderableData()) renderEmpty();
    else renderUpdateMessage();
  }
  let res;
  try {
    res = await state.checker.check();
  } catch (err) {
    res = {
      ok: false,
      kind: 'network',
      errors: [String(err)],
      incompatible: false,
      updated: false,
      doc: null,
    };
  }
  state.checkingCount = Math.max(0, state.checkingCount - 1);
  if (res.ok) {
    state.networkState = 'ok';
    state.networkErrorKind = null;
    state.lastDeviceCheck = isoTimestamp(new Date());
    saveLastDeviceCheck(state.lastDeviceCheck);
    if (res.doc) state.doc = res.doc;
    if (manual) {
      let text = 'Проверка выполнена.';
      if (res.older) {
        text = 'На сервере более ранняя версия данных. Оставлено сохранённое расписание.';
      } else if (res.doc && res.doc.message) {
        text = `Проверка выполнена. ${res.doc.message}`;
      }
      state.updateMessage = { text, kind: 'ok' };
      updateServiceWorker();
    } else if (hadError) {
      state.updateMessage = { text: 'Связь с сервером расписания восстановлена.', kind: 'ok' };
    }
  } else {
    state.networkState = 'error';
    state.networkErrorKind = res.kind;
    const sentence = checkErrorSentence(res.kind);
    const tail =
      state.doc && hasRenderableData()
        ? ' Показано сохранённое расписание.'
        : ' Сохранённых данных нет.';
    state.updateMessage = { text: `${sentence}${tail}`, kind: 'error' };
    if (res.incompatible) updateServiceWorker();
  }
  setCheckingUI();
  routeRefresh();
}

function routeRefresh() {
  if (state.view === 'app') {
    renderApp();
    ensureTick();
  } else if (state.view === 'wizard') {
    if (state.wizard.step === 'group') renderWizard();
  } else if (state.view === 'settings') {
    renderSettings();
  }
}

// ---------- Service Worker ----------

function showSwUpdate(worker) {
  state.swWaiting = worker;
  $('sw-update-notice').hidden = false;
}

function updateServiceWorker() {
  if (state.swRegistration) {
    try {
      const p = state.swRegistration.update();
      if (p && typeof p.catch === 'function') p.catch(() => {});
    } catch {
      /* noop */
    }
  }
}

function registerServiceWorker() {
  if (!('serviceWorker' in navigator)) return;
  navigator.serviceWorker.addEventListener('controllerchange', () => {
    if (!state.swUpdateRequested) return; // первый claim не перезагружает страницу
    window.location.reload();
  });
  navigator.serviceWorker
    .register('./sw.js', { scope: './' })
    .then((reg) => {
      state.swRegistration = reg;
      // Обновление — это новый работник, который ждёт за уже активным старым.
      // При первой установке активного работника ещё нет, и clients.claim не
      // должен выглядеть как обновление (гонка событий в WebKit).
      if (reg.waiting && reg.active && reg.active !== reg.waiting) showSwUpdate(reg.waiting);
      reg.addEventListener('updatefound', () => {
        const nw = reg.installing;
        if (!nw) return;
        nw.addEventListener('statechange', () => {
          if (nw.state === 'installed' && reg.waiting === nw && reg.active && reg.active !== nw) {
            showSwUpdate(nw);
          }
        });
      });
    })
    .catch(() => {
      /* без service worker приложение работает онлайн */
    });
}

// ---------- Сборка событий ----------

function bindEvents() {
  $('disclaimer-accept').addEventListener('click', () => {
    state.settings.disclaimerAccepted = true;
    saveSettings(state.settings);
    if (!state.settings.wizardDone || !state.settings.group) {
      openWizard({ fromSettings: false });
    } else {
      showView('app', { focus: true, focusId: 'app-view-title' });
    }
  });

  $('nav-settings').addEventListener('click', () => {
    showView('settings', { focus: true, focusId: 'settings-title' });
  });
  $('nav-app').addEventListener('click', () => {
    showView('app', { focus: true, focusId: 'app-view-title' });
  });
  $('settings-back').addEventListener('click', () => {
    showView('app', { focus: true, focusId: 'app-view-title' });
  });
  $('settings-wizard').addEventListener('click', () => openWizard({ fromSettings: true }));
  $('unknown-group-setup').addEventListener('click', () => openWizard({ fromSettings: true }));

  $('check-update').addEventListener('click', () => checkNow({ manual: true }));
  $('empty-retry').addEventListener('click', () => checkNow({ manual: true }));

  $('group-select').addEventListener('change', (e) => {
    const val = e.target.value;
    if (!val) return;
    state.settings.group = val;
    saveSettings(state.settings);
    state.selectedGroup = val;
    state.renderedLiveKey = null;
    state.updateMessage = null;
    renderApp();
  });

  $('mode-toggle').addEventListener('click', () => {
    state.settings.mode = state.settings.mode === 'week' ? 'live' : 'week';
    saveSettings(state.settings);
    state.renderedLiveKey = null;
    renderApp();
  });

  document.querySelectorAll('input[name="theme"]').forEach((input) => {
    input.addEventListener('change', () => {
      if (!input.checked) return;
      state.settings.theme = ['system', 'light', 'dark'].includes(input.value)
        ? input.value
        : 'system';
      saveSettings(state.settings);
      applyTheme();
    });
  });

  $('lesson-dialog-close').addEventListener('click', () => {
    const dialog = $('lesson-dialog');
    if (dialog.open) dialog.close();
    else dialog.removeAttribute('open');
  });
  const dialog = $('lesson-dialog');
  dialog.addEventListener('close', () => {
    const trigger = state.dialogTrigger;
    state.dialogTrigger = null;
    state.dialogLiveEntry = null;
    if (trigger && trigger.isConnected) {
      try {
        trigger.focus();
        return;
      } catch {
        /* noop */
      }
    }
    const main = $('app-view-title');
    if (main) main.focus();
  });
  dialog.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && dialog.open) {
      e.preventDefault();
      dialog.close();
    }
  });

  $('sw-update-button').addEventListener('click', () => {
    if (!state.swWaiting) return;
    state.swUpdateRequested = true;
    state.swWaiting.postMessage({ type: 'SKIP_WAITING' });
  });

  window.addEventListener('online', () => {
    updateNetworkLine();
    checkNow({ manual: false });
  });
  window.addEventListener('offline', () => {
    updateNetworkLine();
    if (state.view === 'app' && !hasRenderableData()) renderEmpty();
  });
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') {
      ensureTick();
      tickLive();
      if (Date.now() - state.lastCheckStartedAt > 10000) checkNow({ manual: false });
    } else {
      stopTick();
    }
  });
  window.addEventListener('pageshow', () => {
    ensureTick();
    tickLive();
    if (Date.now() - state.lastCheckStartedAt > 10000) checkNow({ manual: false });
  });
  window.addEventListener('focus', () => {
    if (Date.now() - state.lastCheckStartedAt > 15000) checkNow({ manual: false });
    else tickLive();
  });
}

function updateNetworkLine() {
  const node = $('status-network');
  if (node) node.textContent = navigator.onLine === false ? 'Нет подключения' : 'В сети';
}

// ---------- Запуск ----------

async function init() {
  darkQuery = window.matchMedia('(prefers-color-scheme: dark)');
  darkQuery.addEventListener('change', () => {
    if ((state.settings.theme || 'system') === 'system') applyTheme();
  });
  populateDisclaimer();
  bindEvents();
  applyTheme();
  renderSettings();
  registerServiceWorker();

  let stored = null;
  try {
    stored = await loadSavedSchedule();
  } catch {
    stored = null;
  }
  if (stored) {
    const check = validateScheduleDocument(stored);
    state.doc = check.ok ? stored : null;
  }

  state.checker = createScheduleChecker({
    getStoredDoc: () => state.doc,
    saveDoc: (doc) => saveSchedule(doc),
  });

  if (!state.settings.disclaimerAccepted) {
    showView('disclaimer', { focus: false });
  } else if (!state.settings.wizardDone || !state.settings.group) {
    openWizard({ fromSettings: false });
    $('wizard-title').focus();
  } else {
    showView('app', { focus: false });
  }

  state.pollTimer = setInterval(() => {
    if (document.visibilityState === 'visible') checkNow({ manual: false });
  }, POLL_INTERVAL_MS);

  checkNow({ manual: false });
}

if (typeof document !== 'undefined') {
  init().catch((err) => {
    // Последний рубеж: показать понятную ошибку вместо пустого экрана.
    const node = $('empty-text');
    if (node) {
      state.networkState = 'error';
      state.networkErrorKind = 'network';
      renderEmpty();
    }
    // eslint-disable-next-line no-console
    if (typeof console !== 'undefined' && console.error) console.error(err);
  });
}

export { APP_VERSION, FETCH_TIMEOUT_MS };
