# Деплой Aetherlyn (HTTPS, живой адрес)

## Текущий деплой — 17.12.2026

| Что | Где |
|---|---|
| Публичный URL | <https://aetherlyn-site.onrender.com> |
| Render service | `srv-dchsr3pksfps73acaulg`, Frankfurt, план **Free** |
| Исходники сайта | <https://github.com/Gnt8404/aetherlyn-site> (ветка `main`) |
| Внешняя БД | приватный репозиторий `Gnt8404/aetherlyn-data`, файл `aetherlyn.sqlite3` |
| Keep-alive | `.github/workflows/keepalive.yml` — пинг `/healthz` каждые 10 минут |

Сервис создан через Render API, потому что в аккаунте Render нет привязанной
карты: платный план `0.5c-512mb` с постоянным диском API отклоняет с `402
Payment Required`. Поэтому выбрана рабочая схема на Free:

1. SQLite после каждой записи (регистрация, вход, привязка, синхронизация)
   снимается через SQLite Backup API и выгружается в приватный GitHub-репозиторий.
2. При холодном старте / рестарте Render локальный диск пуст — сайт скачивает
   последний снимок из GitHub, проверяет `PRAGMA integrity_check` и стартует с ним.
3. GitHub Actions пингует `/healthz`, чтобы инстанс не засыпал от простоя.

Ограничения Free, которые нельзя убрать без оплаты: Render может всё равно
перезапустить инстанс, 750 free-часов в месяц и холодный старт около минуты,
если инстанс всё-таки уснул. Внешний бэкап в GitHub сохраняет данные в этих
случаях. Для гарантированного always-on нужна карта и платный план — см.
раздел 2.

Проверено на живом сервисе 17.12.2026: регистрация → вход → профиль → код
привязки → подписанный `/api/mc/link` → `/api/mc/sync` → рейтинг. После
рестарта Render аккаунт восстанавливается из GitHub-снимка. Тестовый аккаунт
после проверки удалён, боевая база пуста.

Готовые варианты в репозитории:

| Вариант | Файлы | Когда выбирать |
|---|---|---|
| Render Free + GitHub-снимки | `render.yaml`, `.github/workflows/keepalive.yml` | текущий живой деплой, без карты |
| Render Blueprint (paid) | `render.yaml` + правки из раздела 2 | нужен гарантированный always-on и диск |
| Fly.io | `fly.toml`, `deploy/fly.sh` | деплой одной командой из терминала |
| Railway | `railway.json`, `Dockerfile` | если уже есть аккаунт Railway |
| VPS | `deploy/aetherlyn-site.service`, `deploy/Caddyfile`, `deploy/aetherlyn-backup.timer` | полный контроль, свой домен |
| Docker Compose | `Dockerfile`, `docker-compose.yml` | локальный сервер или свой VPS |

**Free-тариф Render сам по себе не подходит** для always-on: сервис засыпает
после простоя и теряет локальный диск. В текущем деплое это компенсировано
внешним снимком SQLite в GitHub и keep-alive workflow; платный план остаётся
рекомендуемым, когда появится карта.

## 0. Что не делать

- Не перезапускать Minecraft-сервер при обновлении сайта и не перезапускать
  его без прямой просьбы. Установка нового jar моста требует одного рестарта,
  но сайт и `/web reload` — нет.
- Не класть `BRIDGE_SECRET`, `SECRET_KEY`, пароль Minecraft или ключ
  Pterodactyl в клиентский JS, HTML, `.env` сайта (для Pterodactyl) и git.
- Не открывать Flask-порт напрямую в интернет: перед ним HTTPS-прокси
  (на Render/Fly/Railway его даёт платформа).
- Не коммитить `.env`, `instance/`, `*.sqlite3`, `.server-study/`, `tests/tmp/`.
- Не запускать Flask dev server в продакшене: только `scripts/start.sh`
  (gunicorn).

## 1. Секреты

Сгенерируйте два независимых значения (например, `python -c
"import secrets; print(secrets.token_urlsafe(48))"`):

- `SECRET_KEY` — только для сессий сайта;
- `BRIDGE_SECRET` — тот же, что в `plugins/AetherlynBridge/config.yml`.

`SITE_URL` — итоговый публичный HTTPS-адрес без завершающего слэша.
`NEXT_WIPE_AT` и `BATTLEPASS_END` — ISO 8601 с часовым поясом, например
`2027-04-15T00:00:00+03:00`.

## 2. Render: текущий Free-режим и переключение на платный always-on

### 2.1. Как устроен текущий Free-деплой

- `render.yaml` описывает именно Free-схему: `plan: free`, без диска,
  `DATABASE_PATH=/opt/render/project/src/instance/aetherlyn.sqlite3`,
  `RUN_BACKUPS=0`.
- В Environment сервиса должны быть заданы:
  `GITHUB_BACKUP_TOKEN` (fine-grained token с правом Contents read/write
  только на приватный репозиторий `Gnt8404/aetherlyn-data`),
  `GITHUB_BACKUP_REPO=Gnt8404/aetherlyn-data`,
  `GITHUB_BACKUP_BRANCH=main`, `GITHUB_BACKUP_PATH=aetherlyn.sqlite3`.
- При старте `restore_database_from_github()` скачивает снимок из GitHub, если
  локальной БД нет. После записи в БД `commit_db()` планирует выгрузку свежего
  снимка через SQLite Backup API. Если GitHub временно недоступен, сайт
  продолжает работать локально; ошибка пишется в лог без секретов.
- `.github/workflows/keepalive.yml` раз в 10 минут запрашивает
  `https://aetherlyn-site.onrender.com/healthz`. Это снижает вероятность сна,
  но не заменяет платный always-on.
- Как проверить персистентность: создать аккаунт на сайте, убедиться, что в
  `Gnt8404/aetherlyn-data` появился коммит «Update Aetherlyn database
  snapshot», затем Render → Manual Deploy / Restart и войти тем же аккаунтом.
- Резервная копия — это сам файл `aetherlyn.sqlite3` в приватном репозитории.
  Скачать его можно через GitHub API или `git clone`; для ручного восстановления
  положите файл в `instance/aetherlyn.sqlite3` до старта процесса.

### 2.2. Если появилась карта: включить платный always-on

1. В Render Dashboard откройте сервис `aetherlyn-site` → **Settings → Plan** →
   выберите платный план (0.5 CPU / 512 MB, прежнее имя Starter) и добавьте
   способ оплаты.
2. Создайте диск: **Settings → Disks** → `aetherlyn-data`, 1 GB, mount path
   `/var/data` (либо примените Blueprint с блоком `disk` из комментариев в
   `render.yaml`).
3. В Environment задайте:
   `DATABASE_PATH=/var/data/aetherlyn.sqlite3`,
   `BACKUP_DIR=/var/data/backups`,
   `RUN_BACKUPS=1`.
4. Сделайте Manual Deploy. Перенесите текущую базу из GitHub-снимка в
   `/var/data/aetherlyn.sqlite3` (можно временно оставить `GITHUB_BACKUP_*`
   включёнными на первый старт — сайт сам восстановит базу, затем переменные
   можно убрать).
5. После переезда на постоянный диск `GITHUB_BACKUP_*` можно оставить как
   дополнительную off-site копию: она не мешает. Keep-alive workflow можно
   удалить — платный инстанс не засыпает.

При деплое через **New → Blueprint** Render запросит `SITE_URL` и
`GITHUB_BACKUP_TOKEN` (переменные с `sync: false`). Если Blueprint создаст
сервис с другим именем, пропишите фактический адрес в `SITE_URL`, а также в
`plugins/AetherlynBridge/config.yml`.

## 3. Fly.io — одной командой

Нужны установленный `flyctl` и выполненный `flyctl auth login`.

```bash
cd aetherlyn-site
sh deploy/fly.sh
```

Что делает скрипт:

1. создаёт приложение `aetherlyn-site` (имя меняется через `FLY_APP=...`);
2. создаёт постоянный том `aetherlyn_data` (1 GB) в регионе `fra`;
3. генерирует и устанавливает `SECRET_KEY`, `BRIDGE_SECRET`, `SITE_URL`
   (значения не печатает);
4. собирает образ удалённо (`fly deploy --remote-only`);
5. ждёт ответа `https://<app>.fly.dev/healthz`.

Параметры `fly.toml`: одна машина `shared-cpu-1x` / 512 MB, HTTPS,
`auto_stop_machines = "off"`, `min_machines_running = 1`, healthcheck
`/healthz`, том в `/data`, БД `/data/aetherlyn.sqlite3`, бэкапы
`/data/backups`. Машина не засыпает.

После первого деплоя вручную задайте известный вам секрет моста и
продублируйте его в `config.yml`:

```bash
flyctl secrets set BRIDGE_SECRET="$(openssl rand -hex 32)" -a aetherlyn-site
```

```yaml
# plugins/AetherlynBridge/config.yml
site-url: "https://aetherlyn-site.fly.dev"
bridge-secret: "<тот же секрет>"
```

Свой домен: `flyctl domains add <домен> -a <app>`, затем
`flyctl secrets set SITE_URL=https://<домен> -a <app>`.

## 4. Railway

Railway не засыпает платные сервисы; для снапшотов и входа в панель нужно
понимать тариф. Вариант через GitHub:

1. Залейте `aetherlyn-site` в репозиторий.
2. Railway → **New Project → Deploy from GitHub repo**. Сборка пойдёт по
   `Dockerfile` (он же прописан в `railway.json`, healthcheck `/healthz`,
   рестарт при сбое).
3. Добавьте Volume и смонтируйте его в `/data` (в сервисе → **Volumes** →
   mount path `/data`).
4. Variables:

   ```env
   PORT=5000
   DATABASE_PATH=/data/aetherlyn.sqlite3
   BACKUP_DIR=/data/backups
   SECRET_KEY=<сгенерировать>
   BRIDGE_SECRET=<сгенерировать; тот же в мосте>
   SITE_URL=https://<домен Railway или свой>
   SERVER_NAME=Aetherlyn
   SERVER_ADDRESS=107.161.154.218:25646
   MAX_PLAYERS=20
   NEXT_WIPE_AT=2027-04-15T00:00:00+03:00
   BATTLEPASS_END=2027-05-15T23:59:59+03:00
   TG_URL=https://t.me/aetherlyn
   TRUST_PROXY=1
   COOKIE_SECURE=1
   WEB_WORKERS=1
   WEB_THREADS=4
   ```

5. Settings → Networking → **Generate Domain**, порт публикации — `5000`.
6. Проверьте `/healthz` и обновите `SITE_URL`, если домен появился позже.

CLI-минимум (после `npm i -g @railway/cli` и `railway login`):

```bash
railway init --name aetherlyn-site
railway volume add --mount-path /data
# переменные — в Dashboard или через railway variables --set ...
railway up
```

`railway.json` использует Dockerfile и запускает `sh scripts/start.sh`.
Одна реплика (`numReplicas: 1`) — это важно для SQLite на локальном томе.

## 5. VPS с systemd + Caddy

Рассчитано на Ubuntu/Debian с доменом, направленным A/AAAA-записью на VPS.

```bash
sudo apt update
sudo apt install -y python3.12 python3.12-venv caddy ca-certificates
sudo useradd --system --home /opt/aetherlyn-site --shell /usr/sbin/nologin www-data 2>/dev/null || true
sudo mkdir -p /opt/aetherlyn-site
# скопируйте проект в /opt/aetherlyn-site (git clone / rsync / scp)
cd /opt/aetherlyn-site
sudo python3.12 -m venv .venv
sudo .venv/bin/pip install --no-cache-dir -r requirements.txt
sudo cp .env.example .env
sudo nano .env          # SECRET_KEY, BRIDGE_SECRET, SITE_URL=https://домен, COOKIE_SECURE=1, TRUST_PROXY=1
sudo chown -R www-data:www-data /opt/aetherlyn-site
sudo mkdir -p instance && sudo chown -R www-data:www-data instance
```

Юниты и прокси:

```bash
sudo cp deploy/aetherlyn-site.service /etc/systemd/system/
sudo cp deploy/aetherlyn-backup.service /etc/systemd/system/
sudo cp deploy/aetherlyn-backup.timer /etc/systemd/system/
sudo cp deploy/Caddyfile /etc/caddy/Caddyfile   # замените aetherlyn.example на домен
sudo systemctl daemon-reload
sudo systemctl enable --now aetherlyn-site aetherlyn-backup.timer
sudo systemctl enable caddy
sudo systemctl restart caddy
```

`aetherlyn-site.service` запускает `scripts/start.sh` с `BIND_HOST=127.0.0.1`,
то есть порт 5000 наружу не смотрит (его закрывает Caddy с автоматическим
HTTPS). На VPS фоновый цикл бэкапов внутри `start.sh` отключён
(`RUN_BACKUPS=0`), вместо него работает `aetherlyn-backup.timer` (ежедневно в
03:00, ротация 20 копий в `instance/backups/`).

Проверка:

```bash
systemctl status aetherlyn-site
curl -fsS http://127.0.0.1:5000/healthz
curl -fsS https://<домен>/healthz
journalctl -u aetherlyn-site -n 100 --no-pager
systemctl list-timers aetherlyn-backup.timer
```

Брандмауэр: откройте только 22/80/443, порт 5000 не публикуйте.

## 6. Свой сервер / Docker Compose

```bash
cd aetherlyn-site
cp .env.example .env
# заполнить .env: SECRET_KEY, BRIDGE_SECRET, SITE_URL, COOKIE_SECURE=1,
# TRUST_PROXY=1 (если перед контейнером Caddy/Nginx)
docker compose up -d --build
curl http://127.0.0.1:5000/healthz
```

Если сайт принимает HTTPS-трафик снаружи, можно оставить
`COOKIE_SECURE=1` и `TRUST_PROXY=1` после настройки прокси. Для локального
`http://127.0.0.1:5000` без прокси — `COOKIE_SECURE=0`, `TRUST_PROXY=0`.
`docker-compose.yml` публикует порт только на `127.0.0.1:5000` и монтирует
`./instance` для сохранности SQLite. Бэкапы создаются автоматически внутри
контейнера (`scripts/start.sh` → `scripts/backup_db.py`, каждые 6 часов,
`instance/backups/`).

Nginx (если уже используется вместо Caddy):

```nginx
server {
    listen 443 ssl http2;
    server_name aetherlyn.example;

    ssl_certificate /etc/letsencrypt/live/aetherlyn.example/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/aetherlyn.example/privkey.pem;

    client_max_body_size 1m;

    location / {
        proxy_pass http://127.0.0.1:5000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

## 7. Переменные окружения

| Переменная | Обязательна | Назначение |
|---|---|---|
| `SECRET_KEY` | да | случайный ключ сессий Flask |
| `BRIDGE_SECRET` | для моста | случайный ключ HMAC; тот же в `config.yml` моста |
| `SITE_URL` | да | публичный HTTPS-адрес без `/` в конце |
| `DATABASE_PATH` | нет | путь к SQLite (по умолчанию `instance/aetherlyn.sqlite3`) |
| `BACKUP_DIR`, `BACKUP_KEEP`, `BACKUP_INTERVAL_SECONDS` | нет | куда и как часто делать копии, сколько хранить |
| `SERVER_ADDRESS`, `SERVER_HOST`, `SERVER_PORT`, `MAX_PLAYERS` | нет | адрес и слоты сервера в интерфейсе |
| `NEXT_WIPE_AT`, `BATTLEPASS_END` | нет | даты вайпа и конца сезона, ISO 8601 с TZ |
| `TG_URL` | нет | ссылка Telegram |
| `TRUST_PROXY` | нет | `1` за доверенным HTTPS-прокси/платформой |
| `COOKIE_SECURE` | нет | `1` на HTTPS (обязательно в продакшене) |
| `PORT`, `BIND_HOST` | нет | адрес gunicorn для `scripts/start.sh` |
| `WEB_WORKERS`, `WEB_THREADS`, `WEB_TIMEOUT` | нет | параметры gunicorn |
| `RUN_BACKUPS` | нет | `1` — фоновый цикл бэкапов внутри `start.sh`; на VPS с таймером `0`, на Render Free `0` |
| `GITHUB_BACKUP_TOKEN` | для Render Free | GitHub-токен с Contents read/write только на приватный репозиторий снимков; пусто — функция выключена |
| `GITHUB_BACKUP_REPO` | для Render Free | `владелец/репозиторий` для внешнего снимка SQLite |
| `GITHUB_BACKUP_BRANCH`, `GITHUB_BACKUP_PATH` | нет | ветка и путь файла в репозитории снимков (по умолчанию `main`, `aetherlyn.sqlite3`) |

`FLASK_DEBUG` в продакшене должен быть `0`. Сайт не зависит от Pterodactyl
API: ключи панели в его окружение не попадают.

## 8. Обновление сайта

- Render/Fly/Railway: `git push` (Render), `sh deploy/fly.sh` (Fly),
  пересборка из репозитория (Railway). На платном Render, Fly и Railway
  постоянный диск не стирается. На текущем Render Free локальный диск при
  деплое обнуляется, но сайт поднимает SQLite из GitHub-снимка; не отключайте
  `GITHUB_BACKUP_*`, пока не переедете на платный план с диском.
- VPS: `git pull && .venv/bin/pip install -r requirements.txt`, затем
  `systemctl restart aetherlyn-site`.
- Docker: `docker compose up -d --build`.

Миграции схемы идут при старте (`init_db` в `app.py`). Перед изменением схемы
автоматически создаётся копия `pre-migration` в `backups/`. Всё равно держите
внешнюю копию БД.

## 9. Резервные копии и восстановление

`scripts/backup_db.py` использует SQLite Backup API (безопасно при WAL),
пишет во временный файл, проверяет `PRAGMA quick_check`, затем переименовывает
и удаляет старые копии сверх `BACKUP_KEEP` (по умолчанию 20). Запуск вручную:

```bash
python scripts/backup_db.py
python scripts/backup_db.py --source /var/data/aetherlyn.sqlite3 --dest /var/data/backups --keep 30
```

Восстановление:

```bash
systemctl stop aetherlyn-site          # или остановить контейнер/сервис
cp /path/backups/aetherlyn-YYYYMMDD-HHMMSSZ-auto.sqlite3 /var/data/aetherlyn.sqlite3
rm -f /var/data/aetherlyn.sqlite3-wal /var/data/aetherlyn.sqlite3-shm
systemctl start aetherlyn-site
curl -fsS http://127.0.0.1:5000/healthz
```

Копии на том же диске не спасают от потери сервера. Настройте выгрузку
`backups/` в S3-совместимое хранилище, другой сервер или приватный репозиторий
(например, `rclone sync` по cron/systemd timer). Не кладите копии в публичный
git.

На текущем Render Free внешняя копия уже работает через `GITHUB_BACKUP_*`:
файл `aetherlyn.sqlite3` в приватном `Gnt8404/aetherlyn-data` обновляется после
пользовательских записей. Это одновременно и восстановление после холодного
старта, и off-site копия. Для ручного восстановления скачайте файл из GitHub и
подмените `instance/aetherlyn.sqlite3` (или дождитесь рестарта — при пустом
диске сайт сам подтянет снимок).

## 10. Плагин AetherlynBridge 2.0.0

Готовый jar: `../aetherlyn-bridge/target/AetherlynBridge-2.0.0.jar`
(Paper 1.21.11, байткод Java 21). Он собран 17.12.2026 с боевыми
`site-url: "https://aetherlyn-site.onrender.com"` и `bridge-secret` внутри
встроенного `config.yml`, поэтому для текущего сайта его можно загрузить
как есть. Jar содержит секрет — не публикуйте его. При пересборке из
исходников впишите секрет заново (в исходнике `config.yml` стоит заглушка).
На сервер jar **не загружался**, сервер **не перезапускался**.

1. Загрузите jar в `plugins/` Minecraft-сервера (старый
   `AetherlynBridge-1.0.0.jar`, если он там есть, удалите).
2. **Один раз** перезапустите сервер — Paper не загружает новый плагин на лету.
   Без прямой просьбы владельца сервера рестарт не делайте.
3. Если на сервере уже есть `plugins/AetherlynBridge/config.yml` от прошлой
   версии — проверьте, что там актуальные значения (при пустом каталоге Paper
   создаст файл из jar):

   ```yaml
   site-url: "https://aetherlyn-site.onrender.com"
   bridge-secret: "<BRIDGE_SECRET из Render → aetherlyn-site → Environment>"
   sync-interval-seconds: 60
   request-timeout-seconds: 10
   max-players: 0
   debug: false
   ```

4. `/web reload` — применить конфиг без перезапуска.
5. Проверьте в игре:

   ```text
   /web help
   /web site
   /web status          (нужно право aetherlyn.web.admin)
   /web profile
   /web stats
   /web link AETHER-XXXX-XXXX
   ```

Привязка: игрок регистрируется на сайте, копирует код из профиля (живёт
15 минут, одноразовый) и вводит его в игре. Сайт сверяет код, ник и UUID из
подписанного запроса; затем мост отправляет статистику.

Права: `aetherlyn.web.use` — по умолчанию true; `aetherlyn.web.admin` — по
умолчанию op. Алиасы команд: `/site`, `/aetherlyn`.

Если сайт недоступен или не настроен, команды отвечают понятным сообщением и
не роняют сервер. Мост не делает Bukkit-вызовов из async-потоков и не пишет
секреты в лог. После деплоя рекомендуется перевыпустить ключ Pterodactyl,
который использовался только для изучения сервера (в сайт он не попадает).

## 11. Healthcheck и мониторинг

- `GET /healthz` — живость процесса и БД, ответ `200` с JSON `ok`.
- `GET /api/status` — публичный статус: онлайн, слоты, вайп, число привязанных
  профилей, без секретов.
- Логи платформы/systemd/контейнера — ошибки Flask, bridge-запросов и бэкапов.
- Проверяйте `/healthz` из внешнего мониторинга (UptimeRobot и т. п.).

## 12. Чек-лист перед открытием игрокам

- [ ] `SECRET_KEY` и `BRIDGE_SECRET` сгенерированы заново, не из примера.
- [ ] `.env` не попал в git и не отдаётся веб-сервером.
- [ ] `COOKIE_SECURE=1`, HTTPS работает, HTTP редиректит на HTTPS.
- [ ] `TRUST_PROXY=1` только за известным прокси/платформой.
- [ ] Постоянный диск подключён, БД лежит на нём — **или** (как на текущем
      Render Free) настроен и проверен внешний снимок `GITHUB_BACKUP_*`.
- [ ] `/healthz` отвечает снаружи по HTTPS (<https://aetherlyn-site.onrender.com/healthz>).
- [ ] GitHub Actions keep-alive включён и хотя бы раз отработал (Render Free).
- [ ] Регистрация → вход → профиль → код привязки → `/web link` →
      `/web stats` проходят на реальном сервере.
- [ ] Профиль показывает скин, печати, души, отчаяние, характеристики.
- [ ] `/leaderboard` сортируется по печатям/душам/отчаянию.
- [ ] На телефоне нет горизонтальной прокрутки, меню открывается.
- [ ] `NEXT_WIPE_AT` — реальная дата, а не пример.
- [ ] Бэкап создаётся и проверен (`PRAGMA quick_check` = ok).
- [ ] Внешняя копия бэкапов настроена.
- [ ] Проверено восстановление после рестарта Render Free (аккаунт на месте).
- [ ] Тестовые аккаунты удалены, боевая база чистая.
- [ ] Pterodactyl-ключ перевыпущен, в проекте его нет.
- [ ] Render/GitHub-токены, использованные для деплоя, перевыпущены или
      ограничены минимальными правами; `GITHUB_BACKUP_TOKEN` — только
      Contents read/write на приватный репозиторий снимков.
