// Сетевые операции: network-first загрузка schedule.json без кэша,
// проверка и дедупликация параллельных запросов, защита от откатов.
// Ошибка/невалидный JSON никогда не попадают в рабочее хранилище.
import { FETCH_TIMEOUT_MS } from './config.js';
import { parseScheduleJson } from './validation.js';

export async function fetchScheduleJson({
  url = null,
  timeoutMs = FETCH_TIMEOUT_MS,
  fetchImpl = null,
  docBase = null,
} = {}) {
  const fetchFn = fetchImpl || globalThis.fetch;
  const target =
    url ||
    new URL(
      'schedule.json',
      docBase || (typeof document !== 'undefined' ? document.baseURI : undefined),
    ).href;
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  let response;
  try {
    response = await fetchFn(target, {
      method: 'GET',
      cache: 'no-store',
      credentials: 'omit',
      redirect: 'follow',
      headers: {
        Accept: 'application/json',
        'Cache-Control': 'no-cache',
      },
      signal: controller.signal,
    });
  } catch (err) {
    clearTimeout(timer);
    return {
      ok: false,
      kind: timedOut ? 'timeout' : 'network',
      errors: [String(err && err.message ? err.message : err)],
      incompatible: false,
      doc: null,
    };
  }
  clearTimeout(timer);

  if (!response || !response.ok) {
    return {
      ok: false,
      kind: 'http',
      status: response ? response.status : 0,
      errors: [`HTTP ${response ? response.status : '?'}`],
      incompatible: false,
      doc: null,
    };
  }

  let text;
  try {
    text = await response.text();
  } catch (err) {
    return {
      ok: false,
      kind: 'network',
      errors: [String(err && err.message ? err.message : err)],
      incompatible: false,
      doc: null,
    };
  }

  const parsed = parseScheduleJson(text);
  if (!parsed.ok) {
    return {
      ok: false,
      kind: parsed.incompatible ? 'incompatible' : 'invalid',
      errors: parsed.errors,
      incompatible: Boolean(parsed.incompatible),
      doc: null,
    };
  }
  return { ok: true, kind: 'ok', errors: [], incompatible: false, doc: parsed.doc };
}

// Проверяющий объект: дедуплицирует параллельные проверки, не откатывает
// сохранённые данные к более старому документу и пишет только валидное.
export function createScheduleChecker({
  getStoredDoc,
  saveDoc,
  fetchImpl = null,
  timeoutMs = FETCH_TIMEOUT_MS,
  url = null,
  docBase = null,
}) {
  let inflight = null;

  async function doCheck() {
    const res = await fetchScheduleJson({ url, timeoutMs, fetchImpl, docBase });
    if (!res.ok) {
      return {
        ok: false,
        kind: res.kind,
        errors: res.errors,
        incompatible: Boolean(res.incompatible),
        updated: false,
        doc: null,
      };
    }
    const incoming = res.doc;
    const stored = typeof getStoredDoc === 'function' ? getStoredDoc() : null;
    if (
      stored &&
      typeof stored.generatedAt === 'string' &&
      Date.parse(incoming.generatedAt) < Date.parse(stored.generatedAt)
    ) {
      return {
        ok: true,
        kind: 'older',
        errors: [],
        incompatible: false,
        updated: false,
        doc: stored,
        older: true,
      };
    }
    const same =
      stored &&
      stored.generatedAt === incoming.generatedAt &&
      stored.lastSourceCheckAt === incoming.lastSourceCheckAt &&
      stored.status === incoming.status;
    if (same) {
      return {
        ok: true,
        kind: 'ok',
        errors: [],
        incompatible: false,
        updated: false,
        doc: stored,
        unchanged: true,
      };
    }
    let saved = false;
    if (typeof saveDoc === 'function') {
      try {
        saved = await saveDoc(incoming);
      } catch {
        saved = false;
      }
    }
    return {
      ok: true,
      kind: 'ok',
      errors: [],
      incompatible: false,
      updated: true,
      doc: incoming,
      saved: Boolean(saved),
    };
  }

  function check() {
    if (inflight) return inflight;
    inflight = doCheck().finally(() => {
      inflight = null;
    });
    return inflight;
  }

  return {
    check,
    isChecking: () => inflight !== null,
  };
}
