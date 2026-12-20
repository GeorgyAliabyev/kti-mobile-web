// Хранилище устройства: IndexedDB для документа расписания (одна транзакция
// на запись ACTIVE/NEXT) и localStorage для настроек и отметки проверки.
const DB_NAME = 'kti-mobile-web';
const DB_VERSION = 1;
const STORE_NAME = 'kv';
const SCHEDULE_KEY = 'schedule';
const SETTINGS_KEY = 'kti.settings.v1';
const DEVICE_CHECK_KEY = 'kti.lastDeviceCheckAt.v1';

export const DEFAULT_SETTINGS = {
  group: '',
  theme: 'system', // 'system' | 'light' | 'dark'
  disclaimerAccepted: false,
  wizardDone: false,
  mode: 'live', // 'live' | 'week'
};

let dbPromise = null;

function openDb() {
  if (typeof indexedDB === 'undefined') return Promise.resolve(null);
  if (dbPromise) return dbPromise;
  dbPromise = new Promise((resolve) => {
    let req;
    try {
      req = indexedDB.open(DB_NAME, DB_VERSION);
    } catch {
      resolve(null);
      return;
    }
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(STORE_NAME)) {
        db.createObjectStore(STORE_NAME);
      }
    };
    req.onsuccess = () => {
      const db = req.result;
      db.onversionchange = () => {
        try {
          db.close();
        } catch {
          /* noop */
        }
        dbPromise = null;
      };
      resolve(db);
    };
    req.onerror = () => resolve(null);
    req.onblocked = () => resolve(null);
  });
  return dbPromise;
}

// Чтение сохранённого документа расписания. При любой ошибке — null.
export async function loadSavedSchedule() {
  const db = await openDb();
  if (!db) return null;
  return new Promise((resolve) => {
    try {
      const tx = db.transaction(STORE_NAME, 'readonly');
      const req = tx.objectStore(STORE_NAME).get(SCHEDULE_KEY);
      req.onsuccess = () => resolve(req.result || null);
      req.onerror = () => resolve(null);
      tx.onabort = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
}

// Атомарная запись всего документа (ACTIVE и NEXT вместе) одной транзакцией.
// Возвращает true только при успешном commit.
export async function saveSchedule(doc) {
  const db = await openDb();
  if (!db) return false;
  return new Promise((resolve) => {
    try {
      const tx = db.transaction(STORE_NAME, 'readwrite');
      let ok = true;
      tx.objectStore(STORE_NAME).put(doc, SCHEDULE_KEY);
      tx.oncomplete = () => resolve(ok);
      tx.onerror = () => resolve(false);
      tx.onabort = () => resolve(false);
    } catch {
      resolve(false);
    }
  });
}

export async function clearSavedSchedule() {
  const db = await openDb();
  if (!db) return false;
  return new Promise((resolve) => {
    try {
      const tx = db.transaction(STORE_NAME, 'readwrite');
      tx.objectStore(STORE_NAME).delete(SCHEDULE_KEY);
      tx.oncomplete = () => resolve(true);
      tx.onerror = () => resolve(false);
      tx.onabort = () => resolve(false);
    } catch {
      resolve(false);
    }
  });
}

export function loadSettings() {
  try {
    const raw = localStorage.getItem(SETTINGS_KEY);
    if (!raw) return { ...DEFAULT_SETTINGS };
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') return { ...DEFAULT_SETTINGS };
    return {
      group: typeof parsed.group === 'string' ? parsed.group : '',
      theme: ['system', 'light', 'dark'].includes(parsed.theme) ? parsed.theme : 'system',
      disclaimerAccepted: Boolean(parsed.disclaimerAccepted),
      wizardDone: Boolean(parsed.wizardDone),
      mode: parsed.mode === 'week' ? 'week' : 'live',
    };
  } catch {
    return { ...DEFAULT_SETTINGS };
  }
}

export function saveSettings(settings) {
  try {
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));
    return true;
  } catch {
    return false;
  }
}

export function loadLastDeviceCheck() {
  try {
    const v = localStorage.getItem(DEVICE_CHECK_KEY);
    return typeof v === 'string' && v ? v : null;
  } catch {
    return null;
  }
}

export function saveLastDeviceCheck(iso) {
  try {
    localStorage.setItem(DEVICE_CHECK_KEY, iso);
  } catch {
    /* хранилище недоступно — работаем из памяти */
  }
}
