# Проверки Aetherlyn

Оба скрипта работают с временными базами и не трогают `instance/aetherlyn.sqlite3`.

## Smoke (Flask test client)

```powershell
.venv\Scripts\python.exe tests\smoke_test.py
```

Проверяет регистрацию, вход, CSRF, привязку по HMAC, повтор запроса (nonce),
синхронизацию статистики, `/api/mc/profile`, рейтинг, новости, 404, healthz,
скрытие сезонного блока без BattlePass и ограничения частоты.

Результат 17.12.2026: **25 из 25 проверок пройдено**.

## Браузерный прогон (Chromium / Playwright)

Нужны установленные `playwright` и Chromium либо системный Chrome. В `.venv`
использовался системный Chrome (`CHROME_PATH`, по умолчанию
`C:\Program Files\Google\Chrome\Application\chrome.exe`).

Запустите тестовый сервер в отдельном окне:

```powershell
$env:PORT = "5055"
$env:DATABASE_PATH = "tests\browser-test.sqlite3"
$env:BASE_URL = "http://127.0.0.1:5055"
$env:FLASK_DEBUG = "0"
$env:COOKIE_SECURE = "0"
$env:TRUST_PROXY = "0"
.venv\Scripts\python.exe app.py
```

Во втором окне:

```powershell
$env:BASE_URL = "http://127.0.0.1:5055"
.venv\Scripts\python.exe tests\browser_test.py
```

Скрипт создаёт пользователя, привязывает его подписанным запросом к
выдуманному UUID, синхронизирует статистику, проходит регистрацию, вход,
профиль, рейтинг, новости, 404, выход и повторный вход. Проверяются
320/375/390/768/1440 px: горизонтальный скролл, видимость reveal-блоков,
ошибки консоли и JS, запрещённые слова, счётчик вайпа. Скриншоты кладутся в
`tests/screenshots/`.

Результат 17.12.2026: **184 из 184 проверок пройдено**, ошибок консоли и JS нет.

## Рантайм плагина (Paper 1.21.11)

Плагин `AetherlynBridge-2.0.0.jar` проверялся на чистом Paper 1.21.11 build 133
с настроенным `site-url` и `bridge-secret` и тестовым сайтом на `127.0.0.1:5055`:

- плагин загружается и включается без Sorrow, MSP-BattlePass и остальных
  серверных плагинов (BattlePass API показывается как «не найден»);
- `/web help`, `/web site`, `/web status`, `/web reload`, `/web syncall`
  отвечают, сервер не падает без плагинов-соседей;
- `/web link`, `/web stats`, `/web profile` из консоли отвечают «только игроку»;
- фоновый heartbeat дошёл до сайта: `POST /api/mc/sync` → 200,
  `/api/status` показал `bridge_online: true`, `max: 2`, `online: 0`.

Привязка и синхронизация конкретного игрока (чтение PDC Sorrow и API
BattlePass) проверены только на уровне API сайта и компиляции: для полного
прогона нужен реальный игрок на сервере с Sorrow/MSP-BattlePass.
