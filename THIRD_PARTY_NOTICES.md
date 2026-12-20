# Сторонние компоненты и лицензии

Сам проект «КТИ Мобайл WEB 1.0.0» распространяется по лицензии MIT (см. `LICENSE`).

## Веб-приложение (папка `dist/`)

Готовое веб-приложение не содержит сторонних библиотек и шрифтов: только собственные HTML, CSS, JavaScript-модули, иконки и JSON-данные. Все ресурсы локальные, внешних CDN, счётчиков и шрифтов нет.

## Конвейер расписания (Python)

Устанавливаются из `requirements.txt` с точными версиями. Полные тексты лицензий — в `docs/licenses/`.

| Пакет | Версия | Лицензия | Файл лицензии |
|---|---|---|---|
| pdfplumber | 0.11.11 | MIT | `docs/licenses/pdfplumber-LICENSE.txt` |
| pdfminer.six | 20260107 | MIT | `docs/licenses/pdfminer-six-LICENSE` |
| Pillow | 13.0.0 | MIT-CMU (HPND) | `docs/licenses/Pillow-LICENSE` |
| pypdfium2 | 5.15.2 | Apache-2.0 / BSD-3-Clause и лицензии встроенных компонентов | `docs/licenses/pypdfium2/` |
| jsonschema | 4.26.0 | MIT | `docs/licenses/jsonschema-COPYING` |
| jsonschema-specifications | 2025.9.1 | MIT | `docs/licenses/jsonschema-specifications-COPYING` |
| referencing | 0.37.0 | MIT | `docs/licenses/referencing-COPYING` |
| rpds-py | 2026.9.1 | MIT | `docs/licenses/rpds-py-LICENSE` |
| attrs | 26.1.0 | MIT | `docs/licenses/attrs-LICENSE` |
| tzdata | 2026.6 | Apache-2.0 | `docs/licenses/tzdata-LICENSE` |

Только для перегенерации синтетических тестовых PDF (в поставку не входит и для работы не нужен): reportlab 5.1.3 (BSD).

## Инструменты разработки и тестирования (не входят в `dist/`)

| Пакет | Версия | Лицензия |
|---|---|---|
| @playwright/test, playwright, playwright-core | 1.66.1 | Apache-2.0 |
| @axe-core/playwright, axe-core | 4.14.1 | MPL-2.0 |

Точные версии зафиксированы в `package.json` и `package-lock.json`.
