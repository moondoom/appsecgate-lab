# Мини Web UI для AppSecGate Lab

## 1. Назначение и границы

Небольшой операторский интерфейс для наблюдения за LLM-стеком и управления
лабораторным агентом: логи и трассировки, живой поток событий, чат с агентом,
модель, задания и визуализация воронки.

**Это отдельный операторский инструмент, а не часть эксперимента и не источник
экспериментальных данных.** Экспериментальный replay, его метрики и артефакты
описываются в `docs/agent-metrics-and-experiments.md` и не зависят от Web UI.

Цель: минимум собственного кода, максимум готовых Python-компонентов. Не создаём
отдельный frontend-проект, Node.js build, SPA, собственный SQL Builder или
визуализацию графов вручную.

## 2. Рекомендуемый стек

- **NiceGUI** — серверный Python UI поверх FastAPI; готовые layout, navigation,
  dialogs, notifications, chat messages, code, tables и timers.
- **AG Grid через `ui.aggrid`** — фильтры, сортировка, column pinning и большие
  таблицы логов без собственного grid-компонента.
- **Apache ECharts через `ui.echart`** — funnel, time series, Sankey и drill-down.
- **Существующие `httpx`, APScheduler, clickhouse-connect, Pydantic** — без
  второго HTTP/DB/scheduler стека.
- **ClickHouse — единственный источник данных для клиента**: логи, traces,
  аналитика, история заданий и результаты agent tools.
- **LiteLLM OpenAI-compatible API** — только server-side: список моделей и
  выполнение chat completions агентом; не источник логов для браузера.

Новая production-зависимость: `nicegui`. Дополнительные JS/CSS библиотеки и
frontend package manager не нужны. Добавление зависимости выполняется через
`agent/pyproject.toml` и lock-файл отдельной реализационной задачей.

### Почему не Grafana / Streamlit / собственный React

- Grafana остаётся дашбордами, но чат, approvals и управление заданиями в ней
  потребуют нетривиальных плагинов.
- Streamlit подходит для быстрых отчётов, но живой интерфейс, диалоги, routing и
  интерактивная лента удобнее в NiceGUI.
- React даёт максимальную свободу, но противоречит требованию минимального кода.

## 3. Архитектура

```text
LiteLLM spend/events ───────────────┐
auditd / Vector ────────────────────┤
Agent tool calls / audit ───────────┼──► ClickHouse ─► server read adapters
n8n workflow events ────────────────┤                         │
Other host / app / network logs ────┘                         ▼
Browser ── HTTPS ── NiceGUI / FastAPI ◄── unified event projection
                        │
                        ├─ ClickHouse writer: job_runs / chat audit / approvals
                        ├─ LiteLLM server-side only: models + chat completions
                        └─ Agent service: observe / correlate / propose / chat
```

**Единственный сетевой endpoint для браузера — NiceGUI/FastAPI backend.** Любые
данные, фильтрация, pagination, export, charts и agent tools выполняются через
server. Браузер не обращается напрямую к ClickHouse, LiteLLM, Prometheus,
Grafana, n8n, Ollama или другим сервисам и не получает их credentials. Нет
client-side probes, hidden proxy routes или передачи signed service URLs в обход
backend.

Для Explorer и Live Monitor нужен общий read-only event projection поверх разных
таблиц ClickHouse, а не копирование всех данных в новый сырой event store. Каждый
source adapter приводит записи к единому набору:

```text
event_id, timestamp, ingested_at, source_type, source_table, source_host,
event_type, severity, status, agent_id, session_id, trace_id, request_id,
asset_key, summary, details_json
```

Обязательные adapters MVP: `spend_logs_extended`, `events_tool_calls`,
`events_guardrails`, `agent_tool_calls`, `audit_events`, `alert_incidents`.
n8n workflow events добавляются после настройки их записи в отдельную таблицу
ClickHouse. Syslog, Docker/K8s, NGFW/DNS и другие источники подключаются новыми
adapters после настройки ingestion в ClickHouse — интерфейс не обещает, что они
уже собираются лабораторией.

### 3.2. n8n как генератор полезной нагрузки

n8n можно использовать как **необязательный отдельный контур автоматизации**, а
не как замену агента или Web UI. Примеры домашних workflows на локальной модели:
новостной дайджест, погода, подборка новых статей Habr, фильтрация треков и
уведомления. Они создают реалистичный повторяющийся LLM-трафик, scheduled runs,
ошибки, retries и разнообразные prompts без ручной генерации нагрузки.

- Все LLM-запросы n8n идут через LiteLLM отдельным virtual key и попадают в
  `spend_logs`; прямой доступ n8n к Ollama не используется.
- Для workflow observability n8n пишет минимальные события в ClickHouse:
  execution ID, workflow ID/name, schedule/manual trigger, node name, start/end,
  status, retry count, sanitized error и correlation/request IDs. Секреты,
  credentials, полные payloads и персональные данные не журналируются.
- UI читает эти события только из ClickHouse; n8n API не вызывается ни браузером,
  ни backend в MVP. Управление workflows остаётся в n8n.
- Для воронки n8n даёт дополнительные уровни: workflow execution → node runs →
  LiteLLM requests → guardrails/incidents → reviewed outcome. Это позволяет
  измерять вклад автоматизации и сбои конкретного workflow, а не только модели.
- n8n не входит в обязательный Compose MVP и не добавляется как Python
  dependency. Его развёртывание, сетевой доступ, virtual key и ingestion в
  ClickHouse выполняются отдельной задачей с approval.


Web UI — тонкий слой. Вся проверка SQL, доступные действия агента, границы окон,
нормализация и воронка находятся в Python backend и переиспользуют текущие
модули `agent`. Не дублируем Validator в браузере. Пагинация по нескольким
источникам выполняется через UNION-проекцию или координированные source queries
с ограничениями; беззапредельный `UNION ALL` по всем историческим таблицам
запрещён.

Деплой: дополнительный контейнер `agent-ui` рядом с `agent-observer`, отдельный
порт. На начальном этапе только одна административная роль. Любое развёртывание,
изменение Compose и перезапуск удалённых сервисов требует отдельного approval.

### 3.1. Локальный UI на время разработки

По аналогии с локальным агентом разработчик может запускать NiceGUI backend на
своей машине, используя **только удалённую лабораторную инфраструктуру**:

- ClickHouse и LiteLLM endpoints указывают на удалённый стенд; локальные Compose
  services, smoke и локальные копии БД не поднимаются;
- UI слушает `127.0.0.1`, а не `0.0.0.0`; авторизация по master key обязательна
  даже в dev mode. Hot reload включается только локально;
- браузер обращается исключительно к локальному NiceGUI backend, а тот — к
  удалённому ClickHouse и, server-side, к LiteLLM;
- read-only разработка Explorer/Funnel/Models не требует остановки удалённого
  агента и не выполняет заданий;
- перед любом локальном chat completion с agent tools, `Run now`, `propose`,
  Asset/Rule promotion или другим вызовом кода агента применяется существующее
  правило: отдельный approval, предварительная остановка удалённого
  `agent-observer`, подтверждение остановки и запрет concurrent local/remote
  agent writes;
- UI approvals, изменения моделей по умолчанию, schema/config mutations и запуск
  удалённых jobs не являются побочным эффектом dev server: они либо отключены в
  read-only dev mode, либо требуют установленного отдельного approval;
- после отладки локальные UI/agent останавливаются перед разрешённым restart
  удалённого `agent-observer`.

Таким образом, локальный процесс UI сам по себе не является вторым agent worker;
ограничение касается именно выполняемых через него agent actions.

## 4. Авторизация и безопасность

### 4.1. Вход и threat model master key

Для изолированной лаборатории выбираем вход одним **LiteLLM master key**, без
логина. Это осознанный компромисс, а не рекомендуемая production-схема: master
key — высокоценный административный секрет прокси, его компрометация может дать
доступ к Admin API, моделям и связанным учётным данным.

- Ключ вводится в password field, сравнивается на backend через
  `hmac.compare_digest`; никогда не логируется и не сохраняется в ClickHouse,
  chat history, browser storage или session data.
- После входа выдаётся подписанная HttpOnly session cookie с `Secure`,
  `SameSite=Strict`, idle timeout 30 минут и absolute timeout 8 часов.
- Session secret — отдельный независимый секрет, не производный от master key.
- Logout удаляет серверную сессию. Неаутентифицированные страницы и API
  возвращают login/401.
- Rate limit по IP и временная lockout-политика после серии неуспешных попыток;
  отдельный rate limit на chat. Не раскрываем, какая часть ключа неверна.
- Все state-changing POST/DELETE запросы защищаются CSRF token, привязанным к
  сессии; `SameSite` является дополнительным, а не единственным барьером.
- Security headers, ограничение размера запросов и фильтрация секретов в
  access/error logs обязательны.

При подозрении на компрометацию прекращаем все UI-сессии, меняем session secret,
затем по отдельной процедуре ротируем LiteLLM master key и связанные затронутые
credentials. Ротация master key требует проверки зависимостей LiteLLM и не
выполняется интерфейсом автоматически.

Master key используется только для проверки входа. Для последующих LiteLLM
запросов UI использует server-side credential и не раскрывает его браузеру.

### 4.2. Безопасные действия

- Read-only analytics выполняются через ограниченного DB user.
- Каждый LLM-generated SQL проходит существующий Validator и дополнительные
  row/bytes/time limits. Пользовательский SQL из браузера напрямую в ClickHouse
  не отправляется.
- Просмотр аргументов и сообщений по умолчанию маскирует секреты/PII.
- Создание правила — draft; активация требует отдельного явного подтверждения.
- Опасные действия имеют confirmation dialog с описанием последствий и audit
  record. UI не предоставляет DELETE/DROP/TRUNCATE/ALTER исходных данных.
- Пользовательский ввод, логи и ответы модели — untrusted content; рендеринг
  без `innerHTML`, защита от prompt injection остаётся обязанностью agent tools.

## 5. Страницы

### 5.1. Live Monitor

Главная страница: что происходит прямо сейчас.

- Поток карточек любых событий: time, source/host, event type, agent, session,
  trace, status/severity и summary. Для LLM дополнительно model, latency, tokens,
  cost, tools и guardrails; для системных событий — process/user/action/result.
- Полоса indicators: events/s по источникам, requests/s, errors/s, active agents,
  tokens/s, spend/min и текущая задержка очереди заданий.
- Pause/resume ленты; при pause продолжается накопление счётчика новых событий.
- Фильтры по source type/table/host, model/provider/agent/session/status/type и
  поиск по event/request/trace ID. Включён режим All sources и presets LLM / Host
  audit / n8n / Incidents.
- Click по событию открывает drawer с деталями и переходом в trace/session.
- Реализация — NiceGUI timer + incremental SELECT по `(timestamp, request_id)`
  watermark, не WebSocket с нуля и не повторное чтение всей таблицы.
- Для late-arriving событий каждый запрос перечитывает overlap window, например
  последние 30 секунд до watermark. Результаты дедуплицируются по `request_id`
  до обновления ленты; для событий без request ID используется стабильный
  составной source key. Позднее событие вставляется по event timestamp, а не
  молча отбрасывается и не показывается повторно.
- Базовый refresh 2–5 секунд, limit ring buffer 500 карточек; backpressure не
  должен блокировать сборщик данных. Overlap настраивается по наблюдаемой
  задержке доставки и фиксируется в диагностике UI.

### 5.2. Logs / Traces / Audit

Единый Explorer вместо нескольких почти одинаковых страниц.

**Вкладки:** All events, LLM requests, Tool calls, Guardrails, n8n workflows,
Agent audit, Host/System audit, Incidents. Source-specific вкладки показывают
родные поля, а All events — общую projection; отсутствующие поля обозначаются
`n/a`, а не пустым значением.

**Общее:**

- В MVP используется только **AG Grid Community**, без Enterprise-лицензии.
  Server-Side Row Model не требуется и не используется: он относится к AG Grid
  Enterprise.
- Pagination/filter/sort выполняются ClickHouse-запросами через NiceGUI
  callbacks; в Community grid передаётся одна страница с ограниченным limit.
  Client-side фильтры работают только внутри уже загруженной страницы и явно
  обозначаются, чтобы не выдавать их за глобальный поиск.
- Для малых выборок допускается client-side row model с жёстким лимитом строк;
  полный dataset в браузер не загружается. Infinite Row Model добавляется только
  после отдельной проверки доступности и поведения в Community-версии NiceGUI.
- Настраиваемый набор колонок и server-side cursor/page size;
- time range, agent, session, trace, model, status, severity, rule, asset type;
- сохранённые фильтры: Errors, New agents, Undeclared tools, PII, Expensive calls;
- detail drawer с formatted JSON, masked messages/arguments и related IDs;
- переходы Agent → Session → Trace → Request/Tool/Guardrail/Incident;
- export текущего отфильтрованного результата CSV с теми же limits и redaction.

**Иерархия:**

```text
Agent или n8n workflow
  └─ Session или workflow execution
      └─ Trace / correlation ID
          ├─ LLM requests
          ├─ Tool calls / node runs / results
          ├─ Guardrails
          └─ Incidents / audit events
```

Trace view строится только из записей ClickHouse и показывает хронологию,
длительности, tokens/cost, parent-child links и ошибки. Waterfall рендерится
готовым ECharts custom series из server-side projection. Если correlation ID
отсутствует, явно показываем `unlinked`, а не строим ложные связи по времени.

### 5.3. Agent Chat

Прямое общение с операторским агентом.

- Готовые `ui.chat_message`, streaming status, markdown/code blocks и history.
- Режимы: **Ask** (только чтение), **Analyze** (чтение + сохранение отчёта),
  **Draft rule** (чтение + draft proposal).
- Агент может отвечать вопросами, выполнять разрешённые parameterized queries,
  строить аналитику, объяснять инциденты и предлагать SQL-правила.
- Под сообщением видны использованные tools, число строк, duration и model.
- SQL/правило показывается collapsible block; «Save draft» и «Request activation»
  — отдельные кнопки. Чат никогда сам не активирует правило.
- Примеры: «Почему выросли ошибки за час?», «Покажи новые инструменты»,
  «Сгруппируй FP по правилам», «Предложи детекцию повторных вызовов».
- История хранится как redacted messages + tool/audit events; сырые секреты не
  сохраняются. Кнопка New chat создаёт новый session ID.
- В базовой версии не даём агенту shell, файловую систему, произвольный MCP или
  права на изменение инфраструктуры.

### 5.4. Funnel / Analytics

- Готовый ECharts Funnel для выбранного time range/model/rule set.
- Переключатели: Assets, Incidents, Rule proposals; экспериментальная LLM-triage
  воронка сюда не подмешивается.
- Абсолютные числа, конверсия стадии, доля от предыдущей стадии и reasons для
  исключённых объектов.
- Click на стадию открывает Explorer с соответствующим фильтром.
- Дополнительные готовые графики: incidents by rule/severity, tokens/cost by
  model, proposal rejection reasons, human review backlog.
- Рядом с воронкой предупреждение: сокращение потока не равно росту качества;
  TP/FP/NR показываются только при наличии human labels.

### 5.5. Models

- Получение доступных моделей из LiteLLM `/v1/models` и отображение provider,
  aliases, текущей модели и health/last latency, если доступны.
- Выбор модели **для нового чата или ручного задания**, по умолчанию без смены
  глобального `AGENT_MODEL`.
- «Set as agent default» — отдельное привилегированное действие с confirmation;
  требует поддерживаемого механизма runtime config либо явного redeploy и не
  редактирует `.env` из браузера.
- В job/chat history фиксируются requested model и фактически использованный
  model/provider.
- Недоступная модель показывается как ошибка pre-flight, без молчаливого fallback
  на другого провайдера.

### 5.6. Jobs / Runs

- Карточки заданий: Observer, Correlator, Rule Engine, Asset Promoter.
- Таблица истории: job ID, type, trigger schedule/manual, model, start/end,
  duration, status, counters, error summary, operator.
- Кнопки Run now, View logs, Open results; повторный запуск уже выполняющегося
  задания запрещён lock-ом.
- Минимальный scheduler UI: enabled, interval, next run. Cron expression не
  обязателен в MVP — достаточно существующих интервалов и Run now.
- Ручное задание выполняется backend worker-ом, не HTTP request из браузера.
  Нельзя запускать второй scheduler/agent-observer конкурентно.
- Перед локальным UI/agent запуском применяется существующее правило: отдельный
  approval, остановка удалённого `agent-observer` и подтверждение остановки.
- Cancel поддерживается только между безопасными шагами; не обещаем мгновенную
  отмену SQL/LLM вызова.

### 5.7. Rules / Approvals

Небольшой supporting screen для полного chat workflow:

- список drafts/validated/approved/promoted/rejected;
- SQL editor с read-only preview, syntax display, Validate и Test on window;
- результат Validator, execution rows/time/error, diff с предыдущей версией;
- Approve/Reject/Promote с отдельным подтверждением и audit trail;
- активные static rules отображаются, но изменяются только через репозиторий.

### 5.8. Assets / Inventory / Approvals

Единый экран для просмотра наблюдаемых и подтверждённых активов:

- вкладки **Inventory**, **Proposals**, **Review history**;
- фильтры по asset type, status, owner, criticality, source of truth и периоду
  first/last seen;
- карточка актива: `asset_key`, display name, attributes, observation count,
  связанные agents/tools/sessions/traces и последние инциденты;
- proposal diff: что Observer обнаружил, что уже есть в inventory и какие поля
  изменятся после promotion;
- **Approve**, **Reject**, **Approve & promote** с confirmation и audit trail;
  для Reject обязателен reason;
- batch approval допускается только после ручного multi-select и показывает
  точное число выбранных активов; «Approve all» отсутствует;
- отдельный индикатор `auto-promoted`, поскольку текущий Asset Promoter может
  автоматически переносить draft с `confidence >= 0.9`; ручной UI-approval не
  должен создавать второй promotion;
- переход в Explorer с фильтром по `asset_key`, чтобы проверить исходные события
  до решения;
- редактирование owner/criticality и deactivate — отдельные versioned actions,
  не перезапись истории наблюдений. В MVP можно ограничиться approve/reject,
  если versioned asset updates ещё не реализованы backend-ом.

Approval в UI создаёт новую версию `asset_proposals` со статусом `approved` или
`rejected`; фактический перенос выполняет существующий Asset Promoter с его
узкими привилегиями. UI не получает прямой INSERT в `assets` и не изменяет
исходные логи.

## 6. Backend API и данные

NiceGUI pages используют внутренние Python services. Отдельный REST API создаём
только там, где он нужен для интеграции, а не дублируем каждый UI вызов.

Основные service methods:

```text
list_events(filters, cursor, limit)
get_trace(trace_id)
get_session(session_id)
list_models()
start_job(kind, model=None)
list_job_runs(filters)
get_funnel(kind, window, filters)
chat(session_id, message, mode, model)
validate_rule(sql)
test_rule(sql, window)
approve_or_reject_rule(id, decision, reason)
list_assets(filters, cursor, limit)
list_asset_proposals(filters, cursor, limit)
get_asset_detail(asset_key)
approve_or_reject_asset(id, decision, reason)
```

Для истории заданий и аудита нужна небольшая новая таблица `security_logs.job_runs`
(или эквивалентная append-only таблица): UUID, job type, trigger, requested/effective
model, config hash, timestamps, status, counters JSON, sanitized error. Chat audit
может использовать отдельную append-only таблицу после уточнения retention.

UI не меняет `litellm.spend_logs`. Existing `agent_*` privileges не расширяются;
для UI выделяются минимально необходимые users/permissions через отдельное
review. Views/MV и другие удалённые изменения требуют approval.

## 7. Минимальная структура реализации

```text
agent/src/agent/ui/
  app.py          # NiceGUI app, auth, navigation
  pages.py        # небольшие page functions; разделить при росте
  components.py   # filters, detail drawer, status cards
  queries.py      # parameterized read-only ClickHouse queries
  jobs.py         # run history, locks, manual execution
  chat.py         # agent modes and tool orchestration
  charts.py       # ECharts options and funnel adapters
```

Если `pages.py` становится большим, разделить на `pages/`. Не вводим DDD,
microservices, frontend store или отдельный API gateway.

## 8. MVP и последующие итерации

### MVP

1. Login по master key и общая навигация.
2. Live Monitor и Logs Explorer с detail drawer/trace timeline из ClickHouse.
3. Funnel + incidents/tokens charts.
4. Models list и per-chat/per-job model selection.
5. Jobs history + Run now с lock.
6. Ask/Analyze chat с read-only tools.
7. Draft rule, Validator/test preview и manual approval.
8. Assets inventory, proposal details и ручной approve/reject.

### Следующие итерации

- Saved views, CSV export и персональные layouts.
- Streaming chat tokens и более богатый trace timeline.
- Sankey Agent → Tool → Incident и scheduled report.
- Notification channels и incident assignment.
- Несколько пользователей/RBAC — только при появлении реальной потребности.

## 9. Ограничения MVP

- Не полноценная замена Grafana/LiteLLM Admin UI или n8n workflow editor.
- Нет произвольного SQL console, shell и self-hosted user management.
- Нет автоматического promotion правил из чата.
- Нет глобального редактирования LiteLLM config из браузера.
- Нет изменения экспериментального replay и его протокола.
- Нет локального запуска Compose и никаких удалённых mutations без установленного
  процесса approval.

## 10. Критерии готовности MVP

- Все страницы и API недоступны без валидной сессии; ключ не попадает в logs/DB.
- Browser network audit подтверждает: все запросы идут только в NiceGUI backend;
  прямые обращения к ClickHouse/LiteLLM/Prometheus/n8n отсутствуют.
- Explorer связывает Agent/Session/Trace и выгружает только разрешённые данные
  из ClickHouse через server-side adapters.
- Live Monitor работает incremental queries и не дублирует события.
- Чат отвечает на read-only вопросы и создаёт только validated draft rules.
- Выбранная модель подтверждается фактическим model ID в history.
- Run now создаёт запись истории, counters/error и не допускает concurrent job.
- Funnel совпадает с контрольными SQL aggregates и ведёт к отфильтрованным логам.
- Asset approval идемпотентен, пишет audit/version и не вызывает повторный promote.
- Исходные таблицы остаются неизменными; опасные mutations отсутствуют.
- `make check` проходит; добавлены tests для auth, query filters, job lock,
  rule/asset workflow и chat tool permissions; выполнен AppSecGate MCP scan.
