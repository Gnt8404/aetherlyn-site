# Aetherlyn — сайт сервера

Сайт Paper-сервера Aetherlyn («Хроники Бездны»): профиль игрока, привязка к
Minecraft-нику, печати/души/отчаяние, таблица лидеров, новости и обратный
отсчёт до вайпа.

Сделан без готовых шаблонов: тёмная бездна, бирюзовый туман и золото печатей,
собственный герб и орб, контрастная антиква в заголовках, canvas-фон с
угольками, аккуратные анимации появления и reveal-секций, адаптивная вёрстка
от 320 px.

**Живой сайт:** <https://aetherlyn-site.onrender.com> (Render Free, Frankfurt).
Исходники: <https://github.com/Gnt8404/aetherlyn-site>. Детали эксплуатации —
в [DEPLOY.md](DEPLOY.md).

## Что работает

- Регистрация по игровому нику и паролю сайта (пароль не связан с LoginTo).
- Вход/выход, сессии HttpOnly/SameSite, CSRF на всех POST, rate limit,
  ограничение длины и формата ника.
- Профиль: скин через MC-Heads с локальным fallback, печати, души, осколки душ,
  отчаяние, характеристики, статус привязки и онлайн, сезонный блок
  MSP-BattlePass (если плагин доступен).
- Код привязки `AETHER-XXXX-XXXX`: одноразовый, живёт 15 минут, хранится только
  в виде хэша, кнопка «Создать новый код».
- Таблица лидеров с сортировкой: печати / души / отчаяние, подсветка своего
  места, пустое состояние.
- Новости из `content.py`, человеческие 400/404/500, `/api/status`, `/healthz`.
- HMAC-подписанные endpoint'ы моста:
  `POST /api/mc/link`, `POST /api/mc/sync`, `POST /api/mc/profile`.
  Подпись считается от `timestamp.nonce.raw_body`, есть защита от повторов.
- Автоматические резервные копии SQLite: перед миграциями и по расписанию
  (`scripts/backup_db.py`, ротация, проверка `quick_check`).
- Внешний снимок SQLite в приватном GitHub-репозитории (`GITHUB_BACKUP_*`):
  нужен для Render Free, где локальный диск стирается при сне/деплое. Снимок
  загружается после пользовательских записей и восстанавливается при старте.

Анимации: появление страницы, scroll-reveal через `IntersectionObserver`,
параллакс орба, прогресс скролла, hover-подъём карточек, плавное мобильное
меню, canvas-частицы с паузой в скрытой вкладке, счётчик вайпа раз в минуту,
count-up чисел. Всё уважает `prefers-reduced-motion`, контент виден без JS.

## Быстрый запуск локально

Нужен Python 3.12+.

```powershell
cd aetherlyn-site
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Открыть: <http://127.0.0.1:5000>. Если `.venv` ещё нет:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

## Проверки

```powershell
# API + формы на временной БД (ничего не трогает в instance/)
.\.venv\Scripts\python.exe tests\smoke_test.py

# Браузерная проверка 320/375/390/768/1440 (нужен Playwright и Chrome).
# Сначала поднимите тестовый сервер на отдельной БД:
$env:PORT = "5055"; $env:DATABASE_PATH = "tests/browser-test.sqlite3"
.\.venv\Scripts\python.exe app.py
# в другом окне:
$env:BASE_URL = "http://127.0.0.1:5055"
.\.venv\Scripts\python.exe tests\browser_test.py
```

Последний прогон: smoke-тест — 25 проверок, браузерный тест — 184 проверки,
0 ошибок консоли и 0 горизонтального скролла на всех проверенных ширинах.
Скриншоты лежат в `tests/screenshots/`.

Проверка резервной копии:

```powershell
.\.venv\Scripts\python.exe scripts\backup_db.py --source tests\browser-test.sqlite3 --dest tests\tmp\backups --keep 2
```

## Настройка

Скопируйте `.env.example` в `.env` и заполните:

| Переменная | Назначение |
|---|---|
| `SECRET_KEY` | длинный случайный ключ сессий Flask |
| `BRIDGE_SECRET` | второй длинный случайный ключ; тот же — в `config.yml` моста |
| `DATABASE_PATH` | путь к SQLite, по умолчанию `instance/aetherlyn.sqlite3` |
| `SERVER_ADDRESS` | адрес для кнопки «копировать», сейчас `107.161.154.218:25646` |
| `MAX_PLAYERS` | слоты сервера |
| `NEXT_WIPE_AT` | дата вайпа, ISO 8601 с часовым поясом |
| `BATTLEPASS_END` | дата конца сезона BattlePass |
| `TG_URL` | ссылка на Telegram |
| `SITE_URL` | публичный URL сайта (для HSTS и метаданных) |
| `TRUST_PROXY` | `1`, только если сайт стоит за доверенным Nginx/Caddy/платформой |
| `COOKIE_SECURE` | `1` на HTTPS |
| `PORT`, `BIND_HOST` | адрес, который слушает gunicorn (см. `scripts/start.sh`) |
| `WEB_WORKERS`, `WEB_THREADS` | параметры gunicorn |
| `RUN_BACKUPS`, `BACKUP_INTERVAL_SECONDS`, `BACKUP_KEEP` | фоновые бэкапы SQLite |
| `GITHUB_BACKUP_TOKEN` | GitHub-токен (Contents read/write) для внешнего снимка SQLite; пусто — выключено |
| `GITHUB_BACKUP_REPO`, `GITHUB_BACKUP_BRANCH`, `GITHUB_BACKUP_PATH` | приватный репозиторий, ветка и путь снимка (по умолчанию `main`, `aetherlyn.sqlite3`) |

`.env` не коммитится. Pterodactyl API используется только для первичного
изучения сервера и сайту для работы не нужен; его ключей в проекте нет.

## Плагин-мост

Исходник: `../aetherlyn-bridge`, готовый jar:
`../aetherlyn-bridge/target/AetherlynBridge-2.0.0.jar` (Paper 1.21.11,
байткод Java 21, Maven).

Команды `/web` (алиасы `/site`, `/aetherlyn`):

| Команда | Кто | Что делает |
|---|---|---|
| `/web help` | все | список команд |
| `/web link <код>` | игрок | привязать аккаунт сайта по коду из профиля |
| `/web stats` | игрок | принудительно отправить статистику |
| `/web profile` | игрок | статус привязки и текущие печати/души/отчаяние |
| `/web site` | все | показать адрес сайта |
| `/web reload` | `aetherlyn.web.admin` | перечитать `config.yml` |
| `/web syncall` | `aetherlyn.web.admin` | отправить статистику всех онлайн-игроков |
| `/web status` | `aetherlyn.web.admin` | состояние моста, URL, последняя синхронизация |

Права: `aetherlyn.web.use` (по умолчанию true), `aetherlyn.web.admin`
(по умолчанию op).

Установка:

1. Загрузить jar в `plugins/` сервера и один раз перезапустить сервер (Paper не
   подхватывает новый плагин на лету; установка требует одного рестарта).
2. В `plugins/AetherlynBridge/config.yml` указать:
   - `site-url` — публичный HTTPS-адрес сайта;
   - `bridge-secret` — то же значение, что `BRIDGE_SECRET` в `.env` сайта.
3. `/web reload` — применить конфиг без перезапуска сервера.
4. Игрок открывает профиль на сайте, получает код, вводит
   `/web link AETHER-XXXX-XXXX`.
5. `/web stats` — принудительная отправка; дальше мост отправляет её раз в
   минуту и при входе/выходе игрока.

Мост читает публичные PDC-ключи Sorrow (`seals`, `soul_balance`,
`soul_fragments`, `despair`, `stat_strength`, `stat_health`, `stat_speed`,
`stat_luck`) только в main thread. XP/уровень/премиум BattlePass берутся через
публичный API `MSPBattlePassAPI`, если плагин установлен; без него эти поля не
отправляются и сезонный блок в профиле скрыт. HTTP-запросы асинхронные,
подпись — HMAC-SHA256 (`timestamp.nonce.body`), Bukkit-вызовы из async не
делаются, секреты не логируются.

## Публикация 24/7

Подробно — в `DEPLOY.md`. Коротко:

- **Сейчас: Render Free** — <https://aetherlyn-site.onrender.com>. Бесплатный
  инстанс засыпает после 15 минут простоя, а его локальный диск обнуляется.
  Поэтому SQLite сохраняется в приватном `Gnt8404/aetherlyn-data` и
  восстанавливается при холодном старте; `.github/workflows/keepalive.yml`
  пингует `/healthz` каждые 10 минут. Гарантий always-on у Free нет — это
  компромисс без привязанной карты.
- **Render paid + диск** — когда появится карта: план `0.5c-512mb`, диск
  1 GB в `/var/data`, `DATABASE_PATH=/var/data/aetherlyn.sqlite3`,
  `RUN_BACKUPS=1` (шаги в `DEPLOY.md`, раздел 2.2).
- **Fly.io** — `sh deploy/fly.sh` + `fly.toml`, машина без остановки;
- **Railway** — `railway.json`, диск `/data`;
- **VPS** — `deploy/aetherlyn-site.service`, `deploy/Caddyfile`,
  `deploy/aetherlyn-backup.timer`;
- **Docker** — `docker compose up -d --build` (порт наружу только через
  HTTPS-прокси).

Везде используется `gunicorn` через `scripts/start.sh`, healthcheck
`/healthz`, постоянный диск для SQLite и автоматические бэкапы (на текущем
Free-инстансе — внешний снимок в GitHub).

## Безопасность

- Пароли сайта хранятся только как Werkzeug-хэши; открытый пароль нигде не
  пишется, пароль от Minecraft сайт не принимает.
- Все изменяющие POST защищены CSRF-токеном.
- Endpoint'ы моста требуют HMAC-SHA256 от `timestamp.nonce.raw_body`;
  timestamp проверяется на окно ±5 минут, nonce — одноразовый; без
  `BRIDGE_SECRET` API отвечает 503.
- Rate limit на вход, регистрацию, код привязки и API.
- CSP разрешает скрипты только с этого домена, картинки — с MC-Heads/Crafatar.
- Никаких API-ключей хостинга в клиентском коде, `.env` или репозитории.

## Ограничения

- Новости — статический контент из `content.py`; текст обновляется вручную.
- Сезонный блок BattlePass показывается только после синхронизации, в которой
  мост нашёл плагин MSP-BattlePass; без плагина он скрыт, а не заполняется
  выдуманными числами.
- Онлайн-счётчик обновляется при запросах моста (вход/выход игрока и
  периодическая синхронизация).
- Скины — внешний MC-Heads; при недоступности сервиса используется локальный
  fallback-аватар.
- Бэкапы SQLite лежат рядом с базой; на текущем Render Free дополнительно
  действует внешний снимок в приватном GitHub-репозитории. При переезде на
  платный диск/S3 настройте отдельное хранилище (см. `DEPLOY.md`).
- Render Free может перезапустить инстанс сам; после рестарта первый запрос
  поднимает базу из GitHub-снимка (это занимает несколько секунд).

## Структура

```
aetherlyn-site/
├── app.py                     Flask, SQLite, auth, bridge API
├── content.py                 новости
├── templates/                 Jinja-шаблоны
├── static/css/style.css       оформление и анимации
├── static/js/app.js           фон, меню, reveal, счётчики
├── static/img/                герб и fallback-аватар
├── scripts/
│   ├── start.sh               gunicorn + фоновые бэкапы
│   └── backup_db.py           безопасная онлайн-копия SQLite
├── deploy/
│   ├── fly.sh                 деплой на Fly.io одной командой
│   ├── aetherlyn-site.service systemd-юнит для VPS
│   ├── Caddyfile              HTTPS-прокси
│   └── aetherlyn-backup.*     таймер ежедневных бэкапов
├── tests/                     smoke- и браузерный тесты, скриншоты
├── .github/workflows/keepalive.yml  пинг /healthz каждые 10 минут (Render Free)
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
├── render.yaml                Render Blueprint (текущий Free + GitHub-снимки)
├── fly.toml                   Fly.io
├── railway.json               Railway
├── .env.example
├── DEPLOY.md                  публикация и эксплуатация
├── SERVER-STUDY.md            что найдено на сервере
├── AI-PROMPT.md               исходное задание на доработку
└── README.md
```
