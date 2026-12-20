# Публикация КТИ Мобайл WEB на GitHub Pages

Пошаговая инструкция владельца репозитория. Все команды выполняются из папки проекта; права администратора не нужны.

## Что получится

- Публичный репозиторий `kti-mobile-web` (например, `GeorgyAliabyev/kti-mobile-web`).
- Сайт: `https://<владелец>.github.io/kti-mobile-web/` — приложение открывается с телефона, устанавливается на экран «Домой» в Safari и работает офлайн после первой загрузки.
- Данные: `https://<владелец>.github.io/kti-mobile-web/schedule.json` — обновляются GitHub Actions каждые 15 минут (минуты 7, 22, 37, 52 UTC; в Москве минуты те же).
- Состояние конвейера ACTIVE/NEXT хранится в отдельной ветке `pipeline-state` (файл `state.json`) и не публикуется на сайте.

Стоимость: бесплатно. GitHub Pages бесплатен для публичных репозиториев, стандартные раннеры GitHub Actions для публичных репозиториев также бесплатны (актуальные условия и лимиты — в документации GitHub). Не нужны Apple Developer Program, App Store, свой сервер, постоянный включённый компьютер и платный домен.

## Что не должно попасть в публичный репозиторий

В репозиторий идут только файлы проекта: `web/`, `parser/`, `e2e/`, `tools/`, `docs/`, `public/schedule.json`, `.github/workflows/`, документация, `requirements.txt`, `package.json`, `package-lock.json`, `playwright.config.js`, `LICENSE`, `THIRD_PARTY_NOTICES.md`, конфигурационные файлы.

Не коммитьте и не загружайте вручную:

- `node_modules/`, `dist/`, `test-results/`, `.state/` (это перечислено в `.gitignore`);
- папку `reference/` с ТЗ и исходниками Android-версии;
- Android-архивы и APK, ключ подписи (`*.keystore`), пароли, токены, `.env`, `workspace/.secrets/`;
- скачанные PDF расписания (в репозитории допустимы только синтетические фикстуры `parser/fixtures/synthetic/`).

Если секрет всё же попал в коммит — смените его и удалите из истории; полагаться только на удаление файла недостаточно.

## Шаг 1. Создать публичный репозиторий и отправить основную ветку

Через GitHub CLI (уже авторизованный `gh`):

```bash
git init -b main
git add .
git commit -m "КТИ Мобайл WEB 1.0.0"
gh repo create kti-mobile-web --public --source=. --remote=origin --push
```

Либо создайте пустой публичный репозиторий `kti-mobile-web` на github.com (без README и .gitignore) и выполните:

```bash
git remote add origin https://github.com/<владелец>/kti-mobile-web.git
git push -u origin main
```

## Шаг 2. Разрешить Actions

В настройках репозитория: **Settings → Actions → General → Actions permissions** — выберите «Allow all actions and reusable workflows» (workflow используют официальные actions, закреплённые по SHA коммита).

Если это форк, на вкладке **Actions** нажмите кнопку включения workflow («I understand my workflows, go ahead and enable them»).

## Шаг 3. Включить GitHub Pages с источником «GitHub Actions»

Через веб-интерфейс: **Settings → Pages → Build and deployment → Source: GitHub Actions**.

Через API:

```bash
gh api -X POST repos/<владелец>/kti-mobile-web/pages -f build_type=workflow
```

Если Pages уже были включены с другой веткой, переключите источник на GitHub Actions в настройках Pages.

Workflow `.github/workflows/update-schedule.yml` использует:

- `contents: write` — чтобы сохранить состояние в ветку `pipeline-state` силами штатного `GITHUB_TOKEN`;
- `pages: write` и `id-token: write` — для `actions/deploy-pages`;
- `concurrency: kti-pages-deploy` с `cancel-in-progress: false` — запуски выполняются последовательно, без одновременного деплоя;
- `actions/checkout`, `actions/setup-python`, `actions/upload-pages-artifact`, `actions/deploy-pages` — закреплены по SHA коммитов, не по плавающим тегам.

Если шаг сохранения состояния падает с ошибкой доступа, проверьте **Settings → Actions → General → Workflow permissions** и разрешите «Read and write permissions» для `GITHUB_TOKEN` (либо оставьте настройку по умолчанию: workflow явно запрашивает `contents: write`).

## Шаг 4. Первый запуск и проверка

1. Откройте **Actions → Update schedule and deploy Pages → Run workflow**, ветка `main`.
2. Дождитесь зелёного запуска: он скачает PDF (основной адрес, при сбое — резервный), разберёт его, создаст `public/schedule.json`, сохранит `state.json` в новую ветку `pipeline-state`, соберёт `dist/` и опубликует его на Pages.
3. Откройте `https://<владелец>.github.io/kti-mobile-web/` и `https://<владелец>.github.io/kti-mobile-web/schedule.json`.
4. Проверьте поля JSON: `schemaVersion` = 1, `timezone` = `Europe/Moscow`, `status`, `sourceStatus`, `lastSourceCheckAt`, `active.weekStart`/`weekEnd`, `active.groups`, `active.entries`. Текст `message` и `diagnostics` объясняют, что произошло.
5. Запустите workflow ещё раз (вручную или дождитесь планового) и убедитесь, что:
   - `lastSourceCheckAt` изменился на время нового успешного обращения к источнику;
   - если расписание на сайте не менялось, `changedAt` и `semanticSha256` остались прежними, а статус — `*_UNCHANGED`;
   - ветка `pipeline-state` обновилась новым коммитом.

Примечание: GitHub Pages может отдавать обновлённый файл с небольшой задержкой после деплоя; проверяйте с параметром `?v=время` или обновлением страницы.

## Расписание запусков

В `.github/workflows/update-schedule.yml`:

```yaml
on:
  schedule:
    - cron: '7,22,37,52 * * * *'
  workflow_dispatch:
```

Интервал — 15 минут; GitHub не гарантирует запуск точно в минуту и может задержать его при нагрузке. Минимальный шаг cron в GitHub Actions — 5 минут. Для более редкого обновления измените строку cron, например `*/30 * * * *`. После правки закоммитьте файл в `main`.

## Если GitHub отключил плановый запуск

В публичном репозитории GitHub может отключить запланированный workflow после 60 дней без активности. При этом приходит уведомление на почту, а в списке workflow появляется пометка о блокировке.

Как включить обратно:

1. **Actions → Update schedule and deploy Pages**.
2. На баннере о блокировке нажмите **Enable workflow** (или меню `…` справа → **Enable workflow**).
3. Нажмите **Run workflow**, чтобы сразу обновить данные и проверить работу.

Активность в репозитории (новый коммит, ручной запуск) также снимает блокировку.

## Обновление приложения и расписания

- Изменение кода: правки в `web/`, `parser/`, `tools/`, тестах → коммит в `main`. Workflow `CI` запустит Python-тесты, веб-тесты и E2E (Chromium и WebKit). Сайт на Pages обновится при следующем запуске `Update schedule and deploy Pages` (или вручную через `workflow_dispatch`).
- Обновление расписания происходит само по cron; вручную — кнопкой **Run workflow**. Раннеры одноразовые, состояние в рабочей папке не копится: ACTIVE/NEXT читаются и записываются в ветку `pipeline-state`.
- Не удаляйте ветку `pipeline-state` без причины: в ней хранится сохранённая следующая неделя (NEXT) и история `changedAt`. При её потере конвейер восстановится с пустого состояния при следующем успешном разборе.

### Локальная проверка перед публикацией

```bash
python3 -m pip install --user -r requirements.txt
python3 -P tools/check.py
npm ci
python3 -P tools/build.py
npx playwright install --with-deps chromium webkit
npx playwright test
```

Локальное обновление данных без GitHub:

```bash
PYTHONPATH="$PWD/parser" python3 -P -m kti_schedule.pipeline --state .state/state.json --out public/schedule.json
python3 -P tools/build.py
python3 -P tools/serve.py --dir dist
```

Проверка разбора без сети: `--pdf путь/к/schedule.pdf` вместо загрузки с сайта. На Windows — `tools\check.cmd`, `tools\build.cmd`, `tools\serve.cmd`.

## Если источник недоступен или структура PDF изменилась

- При ошибке загрузки, разбора или проверки конвейер не обнуляет сохранённые данные: в `schedule.json` остаётся прежняя неделя, `status` становится `SOURCE_ERROR` или `REJECTED`, `sourceStatus` — `ERROR`/`REJECTED`, а причина перечисляется в `diagnostics` и `message`. Приложение показывает сохранённое расписание с понятным предупреждением.
- Задача workflow при этом завершается успешно (код 0), если файлы удалось записать: сайт продолжает работать со старыми данными. Проверяйте `status` и `message` в `schedule.json` или в логе шага «Fetch PDF, parse and publish JSON».
- Код 1 означает ошибку записи файлов (диск/права) — смотрите лог шага.
- Если сайт техникума сменил адрес PDF или структуру: обновите URL в `parser/kti_schedule/fetch.py` (`PRIMARY_URL`, `BACKUP_URL`) или разбор в `parser/kti_schedule/pdf_parser.py`, прогоните тесты и локальный разбор на новом PDF. Неподдерживаемая структура отклоняется целиком — частично неверное расписание не публикуется.

## Проверка с iPhone (выполняет владелец)

1. Откройте ссылку в Safari на iPhone.
2. Примите дисклеймер, пройдите мастер или пропустите его и выберите свою группу.
3. Проверьте с VoiceOver: чтение заголовков, выбор группы, переключатель режима, кнопка «Проверить обновление», живой блок, режим «Вся неделя», открытие и закрытие диалога занятия с возвратом фокуса, настройки и «О приложении».
4. Установите на экран «Домой»: «Поделиться» → «На экран „Домой“». Откройте с экрана «Домой», проверьте работу без сети (включите авиарежим после успешной первой загрузки).
5. Сверьте несколько пар с официальным расписанием на сайте техникума.
