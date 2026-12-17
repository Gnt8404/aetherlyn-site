# Aetherlyn: что есть на сервере

Снимок на 16.12.2026. Сервер: Paper 1.21.11, Java 25 в рантайме, 10 GB RAM,
500% CPU, слотов 20, `online-mode=false`. Публичный адрес:
`107.161.154.218:25646`.

## Плагины (30 jar)

| Плагин | Роль |
|---|---|
| Sorrow 1.49.2 | основной контент: подземелье, печати, души, отчаяние |
| MSP-BattlePass 0.1.5-sorrow | сезонный пропуск «Сезон Основателей» |
| AetherlynTab 1.0.6 | таб, верхняя панель, бренд Aetherlyn, плейсхолдеры |
| LoginTo 4.2.1 | авторизация Minecraft, SQLite-база игроков |
| SkinsRestorer + BedrockSkinRestorer | скины Java/Bedrock |
| Geyser-Spigot + Floodgate | вход с Bedrock |
| ViaVersion + ViaBackwards | поддержка версий клиентов |
| LuckPerms | права и группы |
| PlaceholderAPI | `%sorrow_*%`, `%aetherlyn_*%` |
| EssentialsX 2.22.0 | базовые команды, варпы, экономика Essentials |
| AdvancedTeleport | телепорты и варпы |
| WorldEdit + WorldGuard | защита регионов и постройки |
| Chunky | предгенерация мира |
| CoreProtect CE | аудит блоков и контейнеров |
| InventoryRollbackPlus | откат инвентарей |
| GrimAC | античит |
| ProtocolLib | пакетная библиотека |
| SimpleWhitelist | вайтлист |
| RedstoneReboot | перезапуск по редстоуну |
| AxGraves | могилы |
| GSit | сидение |
| Voicechat | голосовой чат |
| Wedding | свадьбы |
| pvpoption | PvP-флаги |
| zMItemsBuilder | кастомные предметы |
| LogCleaner | чистка логов |

Vault и отдельного банковского плагина в списке нет; сайт не пытается
показывать стороннюю экономику.

## Что важно для сайта

### Sorrow

Данные лежат в PDC игрока (namespace `sorrow`):

| Ключ | Тип | Смысл |
|---|---|---|
| `seals` | int | печати Бездны |
| `soul_balance` | int | чистые души |
| `soul_fragments` | int | прогресс до следующей души, 0–99 |
| `despair` | int | отчаяние, 0–100 |
| `stat_strength`, `stat_health`, `stat_speed`, `stat_luck` | int | характеристики 0–3 |

### AetherlynTab

Плейсхолдеры `%sorrow_seals%`, `%sorrow_despair%`, `%sorrow_bar%` уже
показывают часть этих данных в игре. Сайт берёт те же значения через мост, а не
читает плагин напрямую.

### MSP-BattlePass

Сезон идёт с 16.11.2026 по 15.05.2027, 100 уровней. Профили плагин хранит в
`.properties`, но у него есть публичный API для других плагинов:

- класс `com.mrslowpaint.battlepass.api.MSPBattlePassAPI`, доступ через
  `MSPBattlePassPlugin.api()`;
- методы `seasonId()`, `isSeasonActive()`, `player(UUID)` →
  `Optional<BattlePassPlayerView>`;
- `BattlePassPlayerView` — запись с полями `playerId`, `playerName`,
  `seasonId`, `experience`, `tier`, `premium`.

Мост 2.0.0 использует только этот публичный API (без рефлексии и чтения
файлов) в main thread и отправляет в sync поля `battlepass_xp`,
`battlepass_tier`, `battlepass_premium`, если плагин установлен и игрок найден.
Сайт хранит их в `stats`, а профиль показывает сезонный блок только после
реальной синхронизации с BattlePass. Если плагин недоступен, поля не
отправляются, сезонный блок скрыт — выдуманных нулей в профиле нет.

### LoginTo

Пароль Minecraft и пароль сайта — разные вещи. Сайт не принимает пароль от
игры; аккаунт связывается одноразовым кодом из профиля через `/web link`.
Это защищает от передачи игрового пароля в веб-форму.

### Скины

Аватар строится по нику через `mc-heads.net/avatar/{nick}/256`, с fallback на
локальный SVG. SkinsRestorer/Floodgate не обязательны для работы сайта.

## Как устроена привязка

1. Игрок регистрируется на сайте под своим игровым ником.
2. Сайт выдаёт код `AETHER-XXXX-XXXX` на 15 минут.
3. В игре: `/web link AETHER-XXXX-XXXX`.
4. Плагин подписывает запрос и отправляет `POST /api/mc/link`.
5. Сайт сверяет ник, UUID, код и срок; после успеха сохраняет связь.
6. Раз в 60 секунд (а также при входе и выходе) плагин отправляет
   `POST /api/mc/sync` с PDC, BattlePass и онлайном.

Запросы подписаны HMAC-SHA256 от `timestamp.nonce.raw_body`; `X-Bridge-Nonce`
одноразовый, timestamp живёт ±5 минут. Старый формат подписи без nonce не
принимается.

## Команды моста

`/web help`, `/web link <код>`, `/web stats`, `/web profile`, `/web site` —
игрокам; `/web reload`, `/web syncall`, `/web status` — администраторам с
`aetherlyn.web.admin`. Алиасы: `/site`, `/aetherlyn`. Право на игровые команды:
`aetherlyn.web.use` (по умолчанию true).

## Что не подключено

- Клан, свадьба, квесты и голосовой чат не входят в текущий мост.
- Онлайн-счётчик появляется только после запроса моста.
- Pterodactyl API нужен был для чтения файлов и списка плагинов; сайт его не
  использует и не хранит ключ хостинга.
- Никакой перезагрузки сервера сайт не выполняет. `/web reload` перечитывает
  только `config.yml` моста.
