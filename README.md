![Senler.io for Hermes Agent](assets/catalog-banner.png)

# Senler.io User for Hermes Agent

Connect your Senler.io account to Hermes through MCP OAuth and automate selected
webhook events with an outbound Relay connection. The MCP address is bundled;
each user signs in to their own account. A public IP, inbound port or tunnel is
not required for Relay.

Version **0.6.13** allows up to 120 seconds per model step. A timeout ends
that step and leaves other requests connected. Update the installed plugin
and restart the engine in the same profile to apply the new deadline.

The plugin reports its version to the linked project. For a single
ChatGPT login, it checks Hermes account usage every three minutes while connected
to a compatible Relay. Project members with access to agent settings can see the
plan, remaining quota and reset times. This includes usage outside Senler. Login
credentials and raw account data stay in Hermes. A failed quota check does not
block replies or trigger fallback. To turn off sharing, add `share_usage` to the
profile's `senler_engine` section in `config.yaml` and restart the gateway.

```yaml
senler_engine:
  share_usage: false
```

The worker checks streamed
text, refusals and tool arguments against the final response before releasing
any commands. Repeated setup verifies the existing server through Senler User MCP.
The server limit applies to all agents using that profile. Each request streams separately.
See the [agent setup](#local-test-chat) below. Install this build from the Cabinet
archive. The GitHub instructions install the published version.
The maintainer previously confirmed installation and
in-chat sign-in on native Windows Desktop. The new automatic MCP preparation still
needs a Desktop UI check. Automated tests cover connection,
installation and Relay behavior; a real Senler event workflow still needs its
own end-to-end check. See [verification details](docs/packaging.md).

## Quick start

Use a current Hermes installation with native plugins, MCP OAuth, in-chat
connection management, plugin platforms and the Relay transport. Install in the
same Hermes instance and profile that executes your agent. Git is required for
installation from this repository.

```sh
hermes plugins install SenlerBot/senler-io-user-hermes-plugin --no-enable
hermes plugins enable senler-io-user
```

When Hermes first loads the enabled plugin, it automatically prepares
`senler-io-user` in the current profile's **Connections / MCP**. Select it and
choose **Authorize** to complete native Hermes sign-in. You can also open a new
chat and ask **"Connect Senler"** to use Hermes's authorization card. No MCP URL
or OAuth settings need to be entered. The terminal alternative is `hermes senler connect`.

Then try **"List my Senler projects and their IDs. Do not change anything."**
To set up automation, name the project, event types and intended actions, for
example **"Process incoming messages in my Support project and draft replies.
Do not send them."** Hermes creates or reuses the requested subscription; Senler
activates it after the connection check succeeds. The Hermes gateway must remain
running for background processing, and Senler API/User MCP must support Hermes
Relay subscriptions. Gateway proxy mode and multiplexed profiles are not supported.

For monitoring, ask **"Watch incoming messages in Support and notify me in my
connected Telegram chat only when I need to intervene. Do not reply to customers."**
Hermes uses `senler_relay` for local setup and native MCP tools for Senler. The
recipient is resolved before subscription setup; a plain test message confirms
delivery. Quiet events produce no notification. Any selected event type can use this.

**Desktop/TUI:** plain notifications to an arbitrary local chat are not supported.
For "notify me here", select a connected messaging channel if the current surface
cannot receive messages. The plugin reports this before creating a monitor. It
does not silently use another chat or start a second agent turn. Connection,
event processing and notification delivery are checked separately.

The plugin is listed in the [official Hermes catalog](https://github.com/NousResearch/hermes-agent/blob/main/plugin-catalog/senler-io-user.yaml).
Catalog installations use the reviewed commit pinned there; newer commits from
this repository reach the catalog through a separate review. Updates use
`hermes plugins update senler-io-user`.

On first activation, the plugin prepares the MCP entry in the current
profile. Existing settings and authorization are preserved. Later loads
respect disabled or manually deleted connections. Ask **"Connect Senler"**
to restore a deleted entry.

For the local AI server, install the new ZIP from Cabinet in the same profile.
Follow the [update steps](#обновление) for an existing installation. After
restarting Hermes, `hermes senler engine status` checks the saved key. Check
**«В сети»** in Cabinet for the actual connection. The `senler_relay` status
tool reports webhook subscriptions.

After updating, restart the backend used by Desktop and the running gateway on
the host that executes the agent, then open a new chat. Restarting another CLI
backend or opening a new chat alone can leave Desktop using an older loaded
plugin. The saved MCP connection and OAuth credentials are preserved; signing
in again is not required.

## Connections, permissions and local data

- **Network:** the configured MCP endpoint is
  `https://mcp-senler-io-user.senler.io/mcp?auth_mode=oauth`. Hermes owns OAuth,
  token storage and refresh. The plugin neither reads OAuth token files nor
  implements its own login client. Senler access follows the signed-in user's
  permissions. Automation also connects by WSS to the Relay address returned
  by Senler; plain WS is accepted only on localhost for development.
- **Connection setup:** first activation of the enabled plugin prepares the
  profile's MCP entry through Hermes's configuration APIs and records completion
  in its installation-scoped plugin settings. `senler_connect` can also prepare the entry
  on an explicit chat request. `senler_relay` manages the local
  subscription, processing policy and notification recipient. Setup enables its platform
  in the same profile. Existing compatible MCP settings are preserved. Activation
  only saves connection settings; the plugin does not invoke OAuth, create a
  subscription or send a customer message. Hermes owns subsequent MCP discovery
  and sign-in.
- **Background execution:** the `senler-io` platform runs inside the Hermes
  gateway after the operator configures automation. Its authenticated events
  use `trusted_inbound` and bypass Hermes's user-pairing/allowlist flow. The
  adapter checks the saved project, subscription and event selection, disables
  gateway commands, and treats customer content as untrusted input. Saved
  operator instructions determine permitted actions; sending a reply requires
  an explicit send policy or direct request.
- **Stored data:** the active Hermes profile contains `senler-io-relay.sqlite3`
  and its lock/journal files. The SQLite database stores subscription-specific
  Relay credentials, operator instructions, event payloads, result reports and
  notification recipients. At most 1,000 pending notifications are retained for
  seven days. Latest delivery/test receipts are stored per subscription. A saved
  final decision is sent through the selected native Hermes messaging adapter;
  no additional model call is used for notification delivery.
  It is not encrypted by the plugin; protect the profile directory and backups.
  Event runs also create normal Hermes sessions. Event content is processed by
  the model provider selected in Hermes, and result reports of up to 16,000
  characters are sent back to Senler. The gateway log may contain a short
  preview. These workflow reports are not optional analytics; the plugin adds
  no separate telemetry.
- **Commands:** the terminal connection helper invokes Hermes's own MCP CLI
  using the same Python interpreter and profile. The bundled PowerShell scripts
  invoke local Hermes commands for installation or Relay setup; Relay credentials
  are passed through JSON stdin, not command-line arguments. The plugin reads its
  own bundled settings/skills, its SQLite state and the profile configuration
  through Hermes APIs. It does not replace Hermes core code or update itself.
- **Stopping and removing:** pause the local processor and disable its Senler
  subscription before removal. Removing the plugin does not revoke MCP access
  or subscription credentials, and does not erase the profile's Relay database
  or Hermes sessions. Review uncertain actions before retrying interrupted jobs;
  the plugin does not promise exactly-once execution for arbitrary MCP writes.

Registered capabilities include three tools (`senler_connect`, `senler_relay`, `senler_engine`), two hooks (`pre_tool_call`,
`on_session_end`), two skills (`senler-io-user`, `senler-io-incoming`), the `senler`
CLI command and the `senler-io` and `senler-io-engine` platforms. The declared Python dependency is
`python-socks[asyncio]`, required by the native transport for SOCKS proxies.
No environment secrets, Desktop JavaScript, or standalone background service are
installed. The command and skill descriptions are in English; detailed Windows
instructions below are in Russian. Source code is licensed under MIT.

<a id="local-test-chat"></a>

## Use Hermes for agent replies

This option is available in the Senler cabinet for a saved agent on the
Big Agent plan. You need permission to manage agents. Use a separate
Hermes profile for each project. Only connect a server you trust. The server
and your chosen provider receive the agent instructions, conversation history,
tool definitions and tool results. On Senler.io your choice applies to customer conversations and test chats.

1. In the agent’s **AI Model** settings, select **Hermes**. On first setup,
   **How to connect a server** opens the illustrated guide. Click **Connect server**.
   If a server already exists, first click the gear next to **Servers**.
2. Download the plugin from that dialog. Unpack it, choose the server’s operating
   system and follow the installation instructions in the folder containing
   `plugin.yaml`. The server needs outbound HTTPS and WebSocket access to Senler.
   Use the archive from the same cabinet where you configure the agent.
3. Copy the message containing your project ID into a new Hermes chat. Authorize
   access to Senler if prompted. Start or restart the gateway in that profile.
4. Under **Servers**, select the servers you want to use. The number beside a
   model counts the selected servers configured for that model. Click the number
   to see their names. Check **Online** in the server list. Select a model to
   close the dialog. Senler saves this choice separately from the agent draft.
5. To test Hermes, leave fallback off and send a question in the test chat.
   To enable fallback, reopen **AI Model**, turn on **Use Senler if Hermes is
   unavailable**, and select a **Senler backup model**. If the matching servers
   are busy or offline, a fallback response can use project AI credits.

With a ChatGPT profile, select **Use agent model** for image recognition
to send user photos to Hermes. The plugin accepts up to eight PNG, JPEG or WebP
images per request, up to 6 MiB combined. If you select a separate Senler image
reader, Hermes receives its description. Audio and image generation keep their
own Senler models.

This connection does not require an event subscription. See the [Russian
instructions](#local-ai-server) for details about model providers and request limits.

## Русская инструкция

### Senler.io User для Hermes Agent

Плагин содержит настройки подключения к пользовательскому MCP-серверу Senler.io,
подключение из чата и два skill: работу с User MCP и обработку входящих. Адрес сервера
и параметры OAuth уже в пакете; пользователь входит в свой аккаунт Senler.
Данные и действия доступны с правами этого пользователя.

<a id="local-ai-server"></a>

### Подключение своего Hermes к агенту

Подключение доступно в кабинете на действующем тарифе «Большой агент».
Нужны права на управление агентами. Для каждого проекта используйте отдельный
профиль Hermes. Подключайте только доверенный сервер. Он и выбранный провайдер
получат инструкцию агента, историю диалога, описания инструментов
и результаты их вызовов. На Senler.io выбор модели действует в тестовом чате и диалогах с клиентами.

1. В кабинете откройте «Модель ИИ» у сохранённого агента и выберите
   Hermes. При первом подключении по ссылке «Как подключить сервер» можно
   открыть инструкцию со скриншотами. Нажмите «Подключить сервер». Если сервер
   уже есть, сначала нажмите шестерёнку рядом с полем «Серверы».
   Нажмите «Скачать плагин» и распакуйте архив на сервере с Hermes. В разделе
   «Как установить плагин» выберите операционную систему сервера. Выполните
   команду из кабинета в папке с `plugin.yaml`. Если в Windows нужно установить
   плагин в другой профиль Hermes, передайте `install.ps1` параметр `-HermesHome`
   с путём к каталогу нужного профиля с `config.yaml`.
   Если плагин уже установлен, перейдите к разделу [«Обновление»](#обновление).
   Установщик сохраняет существующую копию и откажется перезаписывать её.
2. Проверьте исходящие соединения HTTPS и WebSocket с Senler.
   Скачивайте архив в том кабинете, где настраиваете агента. Скопируйте из кабинета команду с ID проекта
   и отправьте её в новом чате Hermes.
3. В карточке Hermes подтвердите вход в Senler. Для регистрации
   нужны права просмотра проекта и управления агентами. Hermes использует
   подключение из команды `senler_engine`. Для уже авторизованного профиля
   повторный вход может не понадобиться.
4. Запустите или перезапустите шлюз Hermes в этом профиле. Если шлюз выключен,
   можно запустить `hermes senler engine serve` в отдельном терминале.
   Оставьте работающим один процесс. Нажмите «К списку серверов». Под названием
   сервера проверьте состояние подключения. «Ожидаем подключения» означает,
   что Senler ещё не получил список моделей. Если видите «Не в сети», проверьте
   работу шлюза. Для работы нужен сервер «В сети» со статусом «Вкл.».
5. В поле «Серверы» отметьте нужные серверы. Число у модели показывает,
   на скольких из них она настроена. Нажмите на число, чтобы увидеть названия.
   Состояние «В сети» проверяйте в списке серверов. Нажмите на модель.
   Окно закроется. Выбор сохраняется отдельно от черновика агента.
6. Для проверки Hermes оставьте резерв выключенным и отправьте вопрос
   в тестовом чате. Чтобы настроить резерв, снова откройте «Модель ИИ»,
   включите «Использовать Senler при сбое Hermes» и выберите резервную модель
   Senler. Если подходящие серверы заняты или недоступны, ответ через Senler
   может расходовать AI-кредиты проекта.
7. Чтобы изменить лимит, откройте список серверов по шестерёнке и выберите
   «Изменить» в меню нужной строки. Задайте число параллельных запросов
   и сохраните. Новый сервер принимает по одному запросу. Можно выбрать 2, 4, 8, 10, 16
   или 32 запроса. Лимит общий для всех агентов, которые используют этот сервер.
   Для параллельной работы достаточно одного запущенного шлюза.
   Лимиты подписки ChatGPT продолжают действовать.

Чтобы агент видел фотографии, в разделе «Анализировать изображения от клиентов»
выберите «Использовать модель агента». Профиль ChatGPT получит сами изображения.
В одном запросе поддерживается до 8 файлов PNG, JPEG или WebP общим размером до 6 МиБ.
Если выбрана отдельная модель распознавания Senler, Hermes получит описание снимка.
Распознавание речи, озвучка и генерация изображений используют настройки Senler.

Для ChatGPT используйте профиль `openai-codex`. Чтобы ограничить список
моделей, задайте в `config.yaml` раздел `senler_engine` с полем `models`.
Например, можно указать `models: [gpt-6.3-astra, gpt-6.2-sol]`.

Для OpenAI-совместимого сервера с Chat Completions укажите в профиле
`model.provider` и `model.default`. Для `custom`, `ollama`, `vllm` и `llamacpp`
также нужен `model.base_url`. Поддерживаются профили `openrouter`, `groq`,
`deepseek` и `mistral` с совместимым форматом. В кабинет передаётся только
название и идентификатор основной модели. Сервер должен поддерживать потоковый
ответ с данными о расходе токенов, а для агентов с инструментами и вызов функций.
После изменения настроек перезапустите шлюз. Учитывайте стоимость запросов
у своего провайдера.

Выбранный сервер получает инструкцию, историю, описания функций и результаты
их вызовов. Инструменты и MCP агента запускает Senler. Подписка на события
не требуется. Выбор серверов и модели сохраняется отдельно для каждого агента.

Если в этом профиле уже идёт подключение или сброс привязки, дождитесь
завершения операции и повторите команду. Другие профили работают независимо.

`hermes senler engine status` проверяет наличие ключа в профиле. Чтобы отозвать
доступ, сначала уберите сервер из выбранных у всех агентов, которые его используют.
Затем удалите сервер из списка в кабинете. Для сброса привязки на компьютере
Hermes используйте `hermes senler engine forget`. Повторный запрос в том же
профиле с сохранённым ключом не создаёт дубликатов.

В скриптах проверяйте код завершения команды. Если `connect` или `forget` вернули
JSON с полем `error`, код завершения равен `1`. При ответе `registration_required`
профиль подготовлен, осталось завершить регистрацию через MCP.
Статус `verification_required` означает, что сервер уже зарегистрирован.
В обоих случаях выполните `next_calls` по порядку. После проверки прав MCP
возвращает `registered` и `online`. Если `online` равен `false`, запустите
или перезапустите шлюз Hermes в этом профиле.
Успешная проверка `status` возвращает `0` даже при отсутствии ключа (`configured: false`).

### Подписки и MCP

Плагин поддерживает автоматическое добавление MCP,
настройку подписки из чата и уведомления
о событиях, требующих внимания. Hermes использует инструмент `senler_relay`;
самостоятельно писать Python-скрипты для MCP или настраивать Relay через консоль не нужно.
Вебхук типа Hermes создаётся без URL: Senler выдаёт адрес подключения,
плагин подключается к нему и подписка включается после автоматической проверки.
Владелец установки ранее подтвердил установку и вход из чата Windows Desktop;
новое автоматическое добавление MCP в интерфейсе и обработка настоящего события
требуют отдельной проверки.
Новые возможности требуют соответствующего обновления
Senler API и User MCP; ZIP не обновляет серверы Senler.

## Установка из GitHub на Windows

Нужен актуальный Hermes с нативными плагинами, регистрацией платформ, Relay transport и OAuth для MCP, а также Git. Используйте тот же Hermes и
каталог данных, что и в Desktop; подключение Desktop к другому компьютеру
требует установки на том компьютере.

```powershell
hermes --version
hermes plugins install SenlerBot/senler-io-user-hermes-plugin --no-enable
hermes plugins enable senler-io-user
```

После первого включения и загрузки плагина откройте **Connections / MCP**:
`senler-io-user` добавляется автоматически. Выберите его и нажмите **Authorize / Авторизоваться**.
Другой вариант — новый чат Hermes и просьба **«Подключи Senler»**: Hermes покажет
штатную карточку входа. Адрес MCP и параметры OAuth уже заполнены.
Подробности — в разделе **Подключение Senler** ниже. Публикация в официальном каталоге Hermes для установки
из этого репозитория не требуется. Если копия из ZIP уже установлена,
сначала выполните переход на GitHub-версию по разделу **Обновление** ниже.

## Установка из ZIP на Windows

Скачайте ZIP из [GitHub Releases](https://github.com/SenlerBot/senler-io-user-hermes-plugin/releases).
Откройте PowerShell в распакованной папке, рядом с `plugin.yaml`:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

`ExecutionPolicy Bypass` действует только для этого процесса. Скрипт проверяет
пакет командой `hermes plugins validate`, копирует файлы и включает плагин
штатной командой Hermes. Существующая копия не перезаписывается.

Каталог данных берётся из `HERMES_HOME`, иначе используется современный
Windows-каталог `%LOCALAPPDATA%\hermes`. Перед записью проверяется наличие
`config.yaml`. Для другой установки или профиля укажите фактический каталог
его `config.yaml`:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -HermesHome 'C:\path\to\hermes-home'
```

Для предварительного просмотра добавьте `-WhatIf`. Если команда `hermes` не
найдена, откройте новый PowerShell или передайте фактический путь к CLI через
`-HermesCommand`. Скрипт не устанавливает и не обновляет сам Hermes.

## Подключение Senler

После включения и загрузки плагина `senler-io-user` появляется в
**Connections / MCP** того же профиля. Выберите подключение и нажмите
**Authorize / Авторизоваться**, чтобы пройти штатный вход Hermes.
Если подключение было выключено ранее, сначала включите его в этом разделе.

Для подключения через чат откройте новый чат **того же профиля Hermes** и напишите:

> Подключи Senler.

Плагин подготовит подключение из [mcp-server.json](mcp-server.json), затем Hermes
покажет штатную карточку авторизации. Нажмите кнопку открытия браузера и пройдите
вход в Senler. После подтверждения Hermes проверит подключение и загрузит инструменты.
Сохранённая рабочая авторизация используется повторно. При отмене или ошибке
Hermes сообщит результат; настройка обработки событий продолжаться не должна.

Для карточки нужны поддержка подключения MCP из чата и доступный в сессии
инструмент Hermes `manage_connections`. Если он недоступен, подготовленное
подключение будет в разделе **подключений / MCP** Desktop: выберите
`senler-io-user` и нажмите **Authorize / Авторизоваться**. Настройки уже заполнены.
Если подключение было выключено, сначала включите его в том же разделе.

После входа попросите:

> Покажи доступные мне проекты Senler: названия и ID. Ничего не изменяй.

Можно сразу попросить обработку входящих: если подключения ещё нет, Hermes
сначала предложит вход, затем продолжит настройку. Конфликтующее подключение
с тем же именем плагин сохраняет и предлагает проверить в настройках.
Hermes хранит и обновляет OAuth-токены самостоятельно.

Первое включение и загрузка плагина добавляют MCP автоматически; загрузка файлов
без включения этого не делает. Совместимое подключение сохраняется с прежними
настройками. Удалённая после настройки запись не восстанавливается при каждом
запуске: для её возврата попросите «Подключи Senler». Фоновое событие не может
запускать вход. Полный сценарий проверки — [docs/windows-test.md](docs/windows-test.md).
Переустановка плагина сбрасывает отметку настройки: после включения новая копия
снова добавит отсутствующий MCP. При переходе с 0.5.2–0.5.3 отсутствующая запись
также восстанавливается один раз; существующее выключенное подключение сохраняется.

### Подключение через терминал

Для серверов и пользователей терминала остаётся команда:

```powershell
hermes senler connect
```

Пройдите вход по ссылке Hermes и завершите вопросы подключения в терминале.
Если при установке вы передавали `-HermesHome`, сначала задайте `$env:HERMES_HOME`
с тем же путём в этом PowerShell. Desktop тоже должен использовать этот профиль.

Проверка:

```powershell
hermes plugins list
hermes senler check
```

Повторный `connect` проверяет существующее подключение, сохраняя его настройки
и выбранные инструменты. Hermes использует сохранённые токены, обновляет их
или запрашивает вход, если они больше не работают. Для принудительного нового
входа выполните:

```powershell
hermes senler connect --reauthorize
```

Если под именем `senler-io-user` уже настроен другой сервер или подключение
выключено, команда объяснит причину и сохранит настройки. Адрес и параметры
подключения находятся в `mcp-server.json`; вручную копировать их не нужно.

## Автоматическая обработка событий

Агент и плагин должны работать в одном экземпляре Hermes — на компьютере или
сервере; модель может быть облачной. Режим пересылки задач другому экземпляру
Hermes (`gateway.proxy_url` / `GATEWAY_PROXY_URL`) для входящих событий пока
не поддерживается: плагин проверяет его при настройке, возобновлении и запуске gateway.
Во время работы проверка повторяется перед каждым заданием. При несовместимой
настройке новые задания ждут; причина видна в `hermes senler relay status`
как `processing_blocked_reason`. После исправления настройки ожидание снимается
автоматически, ручная пауза сохраняется. Срок ожидания событий — до 24 часов;
готовые отчёты продолжают отправляться. Место выполнения агента следует менять
с остановкой и последующим запуском gateway.

Публичный IP, домен и открытые входящие порты не нужны: Hermes сам подключается
к Senler. В обычном чате можно попросить:

> Обрабатывай входящие сообщения проекта «Учебный»: классифицируй вопрос и
> готовь черновик ответа. Сообщения клиентам пока не отправляй.

Hermes создаст подписку, проверит приём и включит её в рамках той же просьбы.
Можно выбрать другие события, отдельные каналы, изменить правила или поставить
обработку на паузу. User OAuth остаётся одним на пользователя; каждая подписка
привязана к выбранному проекту.

В новом чате Hermes сначала находит сохранённые подключения. Повторная просьба
использует прежний сценарий и ID вебхука. При остановке сначала выключается
локальный обработчик, затем подписка Senler. Если Senler или OAuth недоступны,
Hermes сообщает, что обработчик остановлен локально, а отключение подписки ещё
не подтверждено. Новые вызовы инструментов остановленной попытки блокируются;
уже отправленное внешнее действие может завершиться. Сохранённый отчёт доставляется
в Senler даже на локальной паузе, без возобновления обработки событий.

Результат сохраняется в сессии обработки Hermes и передаётся в историю подписки Senler (до 16 000 символов). Чтобы увидеть результаты,
попросите: «Покажи последние черновики обработки Senler проекта „Учебный“».
Плагин помогает найти сохранённые ответы в истории сессий; они не появляются
автоматически в исходном чате и не сохраняются как черновики в Senler.
Журнал gateway содержит только короткое начало ответа.

Для уведомлений попросите: «Следи за входящими проекта „Учебный“ и присылай кратко
в мой подключённый Telegram, только если требуется моё внимание. Клиентам не отвечай».
Hermes уточнит получателя, сохранит правило и проверит доставку тестовым сообщением.
Обычные события останутся без уведомлений. Для других событий действуют их собственные
правила. «Присылай сюда» поддерживается для чата в подключённом мессенджере.
Для произвольного чата Desktop/TUI Hermes сообщит об ограничении до создания подписки
и предложит выбрать подключённый канал.

Статус различает сохранённые настройки, свежий сигнал Relay, итог обработки и
подтверждение доставки уведомления. При недоступном канале и подтверждённом ограничении
частоты повторяется готовый текст, без нового задания модели. При неизвестном исходе
отправки автоматического повтора нет: сначала нужно проверить чат получателя.
Локальная пауза сохраняет доставку уже подготовленных уведомлений. Смена или отключение
получателя удаляет ещё не отправленные уведомления старому адресату.

Пакет не запускает listener, не создаёт подписки, не отправляет сообщения при
установке и не добавляет фоновый опрос диалогов.

## Обновление

### Сервер ИИ в проекте Senler

1. В кабинете откройте «Серверы Hermes» → «Подключить сервер».
   Скачайте и распакуйте новый архив. Для этого подключения нужна сборка из кабинета.
2. Убедитесь, что выбран тот же профиль Hermes. Дождитесь завершения
   текущих ответов. Сохраните свои изменения в папке плагина, если они есть.
   Установщик не перезаписывает существующую папку. Чтобы заменить ZIP-копию,
   выполните `hermes plugins remove senler-io-user` и установите плагин из нового
   архива по инструкции для вашей системы в кабинете. Включите плагин.
   Сохраните профиль и ключ привязки. Для обновления не требуется удалять сервер
   в кабинете или выполнять `hermes senler engine forget`.
3. Перезапустите шлюз Hermes в этом профиле. Если вместо шлюза вы используете
   `hermes senler engine serve`, перезапустите этот процесс. В Desktop также
   перезапустите тот серверный процесс, к которому подключено приложение.
4. Выполните `hermes senler engine status`. Ответ `configured: true` означает,
   что в профиле есть ключ привязки. Проверьте соединение в кабинете по статусу
   **«В сети»** у нужного сервера. Если ключа нет, проверьте профиль и выполните
   [подключение сервера](#local-ai-server).

Вебхуки и подписки на события для сервера ИИ не нужны.

### Подписки на события и User MCP

Если раньше был настроен HTTP-приёмник из версии 0.3, перед обновлением поставьте
его вебхук в Senler на паузу и дождитесь завершения выполняющихся заданий.
Удалите прежний маршрут штатными средствами Hermes. После обновления создайте
подписку типа Hermes. Тип существующего HTTP-вебхука не меняется автоматически.
Это разовый переход: в версии 0.4 плагин использует только Relay для получения событий.

Для установки из GitHub выполните `hermes plugins update senler-io-user`.
Для ZIP-копии сохраните свои изменения, выполните `hermes plugins remove senler-io-user`
и установите новую ZIP-версию. Если в этом профиле работает и сервер ИИ, обновите
общий плагин один раз по инструкции для сервера ИИ выше.

Убедитесь, что плагин включён. При необходимости выполните
`hermes plugins enable senler-io-user`. Перезапустите работающий gateway
и серверный процесс, к которому подключён Desktop. Если одновременно работают
`serve` и `desktop-serve`, после перезапуска только `serve` Desktop может
продолжить использовать старую версию. Открытие нового чата код не перезагружает.

Чтобы проверить **подписки на события**, откройте новый чат в нужном профиле
и попросите **«Вызови senler_relay с action: status»**. Существующее MCP-подключение
сохранит свои настройки. Настройки Relay и очередь находятся в профиле Hermes
и сохраняются при замене файлов плагина. Ручная пауза остаётся в силе.
Перед полным удалением отключите соответствующие подписки Senler. Удаление
пакета само по себе не отзывает MCP-доступ и ключи подписок.

Исходники и выпуски: [SenlerBot/senler-io-user-hermes-plugin](https://github.com/SenlerBot/senler-io-user-hermes-plugin).
Не добавляйте в репозиторий папку данных Hermes, OAuth-токены и `senler-io-relay.sqlite3`.

## Логотип и формат пакета

В `assets/icon.svg` включена точная копия логотипа кабинета Senler.io из
`aibot-cabinet/public/senler-logo.svg`: голубой знак со звездой, цвет `#00ADFF`.
Этот же знак используется в баннере README и копируется при установке.
Пакет использует нативный `plugin.yaml` и Python-точку входа: они регистрируют
действие подключения из чата, CLI-команду, skills и платформу Senler Relay.

Изображение карточки в каталоге Hermes задаётся отдельным полем `image` в записи
этого каталога. Наличие SVG в ZIP само по себе не назначает значок плагину в
Desktop. Плагин уже принят в каталог; новые версии и изображения появляются
там после отдельного обновления записи. Подробности проверки и публикации —
[docs/packaging.md](docs/packaging.md).

## Проверки разработчика

Проба регистрации из валидатора Hermes на указанном в
[packaging.md](docs/packaging.md) коммите проверяет импорт нативного плагина
и команду `senler`. Тесты подключения проверяют OAuth-команды, сохранение
существующих настроек и обработку отмены или ошибок. Проверка установщика выполняется в PowerShell с тестовой
командой вместо Hermes, во временном каталоге: проверяются успешная установка,
копирование логотипа, пути с пробелами, `-WhatIf`, сохранение старой копии
и остановка при ошибках.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\tests\install.Tests.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\tests\run-relay.Tests.ps1
python -m unittest discover -s tests -p 'test_*.py'
```

Эти проверки не выполняют вход в Senler и не заменяют тест в настоящем Hermes.

## Источники совместимости

Проверено по документации Hermes 11 октября 2026; проверенный коммит исходников
указан в [docs/packaging.md](docs/packaging.md).

- [Нативные плагины Hermes](https://hermes-agent.nousresearch.com/docs/developer-guide/plugins)
- [Native Windows](https://hermes-agent.nousresearch.com/docs/user-guide/windows-native)
- [MCP OAuth](https://hermes-agent.nousresearch.com/docs/user-guide/features/mcp/#oauth-authenticated-http-servers)
- [Похожая схема OAuth-установки](https://hermes-agent.nousresearch.com/docs/plugins/letsfg)

## История изменений

В версии 0.5.6 расширена инструкция по работе с Senler. В ней описано, как выбрать
между агентом и автоматизацией, проверить документацию, изменить черновик
и опубликовать согласованные правки. Отдельно разобраны ответы агента,
материалы из раздела «База данных», таблицы, условия доступа и тесты.
Подробные правила вынесены в [отдельную инструкцию](skills/senler-io-user/references/senler-workflows.md),
которую Hermes читает для соответствующей задачи. Вместо инструментов виджета
используются доступные инструменты Hermes, MCP и проверенные ссылки.
Например: «Помоги выбрать агента или автоматизацию для этой задачи в Senler»
или «Разберись, почему этот агент ответил неверно, и предложи правку инструкции».
Правила каждой подписки Relay по-прежнему задаются её владельцем отдельно.

В 0.5.5 исправлен сбор отчёта Relay: служебные подсказки Hermes, включая `/sethome`,
и промежуточные сообщения больше не склеиваются с итоговым JSON модели.
Обычное событие с `notify: false` успешно завершается без уведомления оператору.
Отсутствующий или некорректный итоговый JSON по-прежнему считается ошибкой.

В 0.5.4 исправлено автоматическое добавление MCP после переустановки. Отметка
завершённой настройки хранится через штатные настройки плагина и удаляется
Hermes вместе с установкой. Старая отметка в постоянных данных 0.5.2–0.5.3 больше
не блокирует подготовку: отсутствующий MCP восстанавливается один раз при обновлении.
Существующее подключение, его настройки и выключенное состояние сохраняются.

В 0.5.3 добавлена зависимость `python-socks[asyncio]` для Relay через SOCKS-прокси.
Hermes устанавливает её штатным менеджером пакетов при включении или обновлении
плагина; подтвердите установку зависимости, если появится запрос. Настройки
прокси сохраняются. Ошибка загрузки зависимости теперь отмечается в журнале
gateway как `reason=dependency_error`, отдельно от сетевой ошибки и отказа HTTP.

В 0.5.2 MCP добавляется автоматически при первой загрузке включённого плагина
в каждом профиле. Обновление сохраняет существующее подключение, его выключенное
состояние и авторизацию. Если запись отсутствует, она будет подготовлена без
отдельной просьбы в чате. После этого намеренно удалённая запись сама не возвращается.

В 0.5.1 исправлен конфликт имён: локальные действия `senler_connect` и `senler_relay`
получили отдельный набор `senler-io-setup`. MCP по-прежнему называется `senler-io-user`
и использует набор `mcp-senler-io-user` с коротким именем `senler-io-user`.
Если вы вручную выбираете наборы инструментов, эти имена относятся к разным
действиям. Уже добавленный `mcp-senler-io-user` продолжит работать. Настройки
подключения и сохранённая авторизация остаются прежними; исправление не требует
повторного входа или правки конфигурации.

## Earlier releases

Version 0.5.2 prepares the MCP entry automatically on first activation in each
profile. Existing settings and authorization are preserved. Later loads respect
disabled or manually deleted connections; ask **"Connect Senler"** to restore a
deleted entry. A plugin installed with `--no-enable` waits until it is enabled
and loaded by Hermes.

Version 0.5.6 expands the Senler assistance skill with documentation-led product
guidance, agent/automation selection, scoped edits and publication, investigation
of incorrect answers, updates to materials in the Database section, tables,
access conditions and testing. The [workflow reference](skills/senler-io-user/references/senler-workflows.md)
uses Hermes's native tools and links; it does not assume Cabinet widget controls.
For example: **"Help me choose an agent or an automation for this Senler task"**
or **"Find why this agent answered incorrectly and propose an instruction change."**
Hermes loads this guidance as a skill for the relevant interactive task. Relay
continues to embed its event instruction and the operator's saved processing rules.

Version 0.5.5 keeps native setup notices and interim commentary out of Relay
processing reports. A `/sethome` hint can no longer corrupt the model's final
notification JSON. An ordinary event with `notify: false` completes without an
operator notification; malformed or missing final decisions still fail validation.

Version 0.5.4 fixes setup after reinstall: its completion marker now belongs to
the installation's plugin settings, which Hermes clears on uninstall. Enabling
a reinstalled copy prepares a missing MCP entry again. The old durable marker
from 0.5.2–0.5.3 is ignored, so upgrading also restores a missing entry once.
Existing connections, including disabled ones, keep their settings. Subsequent
loads in the same installation still respect manual removal.

Since 0.5.1 the local setup tools have their own `senler-io-setup` toolset so
they no longer hide the MCP tools under `senler-io-user` (`mcp-senler-io-user`).
Version 0.5.3 declares `python-socks[asyncio]` for Relay connections through a
SOCKS proxy. Hermes installs it through its native package manager when enabling
or updating the plugin; accept the dependency prompt if shown. The plugin uses
the existing proxy settings without changing them.
