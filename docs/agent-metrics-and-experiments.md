# Метрики и экспериментальная воронка агента

Документ описывает, как получить воспроизводимые данные для статьи на уже
собранном корпусе лаборатории. Это проект измерений, а не отчёт: численные
результаты появятся только после выполнения протокола и ручной разметки.

Основной вопрос эксперимента:

> Сколько событий и сколько ручной работы остаётся после каждой стадии
> обработки, какую цену мы платим за это сокращение и не теряем ли мы при этом
> значимые находки?

Уменьшение воронки само по себе не доказывает улучшение. Хороший фильтр сокращает
шум, сохраняя полноту; плохой просто отбрасывает находки.

## 1. Что измеряем

### 1.1. Границы текущей реализации

В лабораторном агенте сейчас есть четыре рабочих контура:

1. **Observer** детерминированно извлекает из витрин кандидатов в активы,
   отбрасывает уже известные `asset_key` и создаёт `asset_proposals`.
2. **Asset Promoter** переносит в `assets` вручную одобренные предложения и
   черновики с `confidence >= 0.9`. Observer всем таким кандидатам присваивает
   `0.9`, поэтому это порог конфигурации, а не измеренная вероятность.
3. **Correlator** детерминированно исполняет активные периодические SQL-правила
   и записывает строки результата как `alert_incidents`.
4. **Rule-Engine** собирает агрегированный контекст, один раз вызывает LLM через
   LiteLLM, извлекает до трёх JSON-предложений и пропускает SQL через
   `sqlglot`-Validator. После ручного `approved` правило может быть активировано.

LLM сейчас **не классифицирует инциденты как TP/FP/NR и не проводит
автономное расследование**. Такой контур описан в ADR AppSecGate MCP и ниже
обозначен отдельно как целевой, а не реализованный.

### 1.2. Структура и точки измерения

```text
LiteLLM / внешние и локальные модели
  │ success/failure, tokens, cost, TTFT, tools, guardrails
  ▼
litellm.spend_logs                         [источник, только SELECT]
  │ MV / backfill без дублей
  ▼
spend_logs_extended ───────────────┐
events_tool_calls ─────────────────┼─► Observer
events_guardrails ─────────────────┘       │
                                           ▼
                              candidates → known-filtered
                                           │
                                           ▼
                              asset_proposals → assets

static rules + promoted generated rules
  │
  ▼
Correlator ─► result rows ─► alert_incidents ─► review TP/FP/NR
                                    │
                                    ▼
                         агрегаты + assets + active rules
                                    │
                                    ▼
                         Rule-Engine: один LLM call
                                    │
                       parse JSON / max 3 proposals
                                    │
                                    ▼
                         SQL AST Validator (SELECT-only)
                                    │
                     execution / semantic / novelty checks
                                    │
                                    ▼
                         human approved ─► active rule
```

Дополнительные источники: `audit_events` из auditd/Vector, `agent_tool_calls`,
n8n workflow events, `assets`, `mcp_tools`, `asset_tool_bindings`; после подключения —
syslog, Docker/K8s, NGFW/DNS и прикладные журналы. В текущих данных наполнение
каждого источника проверяется до качественной оценки. Пустой инвентарь и
неподключённый источник нельзя считать отсутствием угроз.

### 1.3. Мультиисточниковая ступень воронки

Логи вне LiteLLM — не только вкладки просмотра, а самостоятельный способ сузить
воронку **до обращения к LLM** и одновременно повысить доказательность находки.
Сырые события не копируются в новое хранилище: read adapters строят общую
projection с `event_id`, source/host, timestamp, event type, agent/session/trace,
request/asset IDs, status и sanitized details.

```text
N_raw_events_by_source
  → N_normalized_events
  → N_linked_to_agent/session/trace/asset
  → N_unique_event_groups
  → N_correlated_candidates
      ├─ auto-suppressed: дубликат / известный штатный процесс / уже решённый случай
      ├─ enriched: подтверждено независимым источником
      └─ unresolved: недостаточно данных
  → N_items_for_deterministic_rules
  → N_items_for_LLM_or_human
```

Примеры полезных детерминированных преобразований:

- auditd `EXECVE` + LiteLLM tool call с одинаковым agent/trace/session даёт один
  расследуемый эпизод вместо двух независимых алертов;
- n8n execution/node IDs связывают workflow, LiteLLM request и ошибку в одну
  цепочку, добавляя уровень автоматизации поверх модельного трафика;
- системный аудит подтверждает процесс, UID, хост и результат действия, которые
  отсутствуют в proxy log;
- повторы события на host/source уровне схлопываются по stable entity и time
  bucket, но все исходные evidence IDs сохраняются;
- известный штатный процесс из inventory подавляет шум только по явному правилу,
  без вывода «безопасно» из одного совпадения hostname/process name;
- независимое подтверждение из второго источника повышает evidence level, но не
  заменяет TP/FP разметку и не доказывает автоматически умысел или ущерб.

Для каждой ступени измеряем:

- `source_coverage_s = linked_events_s / expected_events_s`, с отдельным
  `source_unavailable`, а не нулевым покрытием;
- `link_rate`, orphan rate и долю ложных связей на проверенной выборке;
- `cross_source_dedup_reduction = 1 - N_unique_groups / N_raw_events`;
- `auto_suppression_rate` и FP/missed-TP после suppression;
- `evidence_enrichment_rate = N_candidates_with_2plus_sources / N_candidates`;
- `llm_deflection_rate = 1 - N_LLM_candidates / N_correlated_candidates`;
- saved LLM calls/tokens и human minutes после multi-source filtering;
- contribution каждого источника: сколько групп он связал, подтвердил или безопасно
  исключил, отдельно от числа произведённых сырых событий.

Связывание только по близкому времени недопустимо: используем явные IDs либо
версионированное правило correlation с набором сильных признаков и отдельным
`ambiguous`. Дедупликация не удаляет исходные события; suppression является
обратимым аналитическим решением с reason и evidence links.

## 2. Воронки

Все счётчики привязываются к `run_id`, окну, конфигурации и модели. Для каждой
стрелки сохраняем не только конверсию, но и причину исключения объекта.

### 2.1. Воронка инвентаризации

```text
N_requests
  → N_derived_rows (по каждому типу)
  → N_asset_candidates (уникальные type + asset_key)
  → N_new_asset_proposals
  → N_promoted_assets
  → N_reviewed_correct_assets
```

Метрики:

- `derivation_coverage = derived_request_ids / source_request_ids` — для
  витрины 1:1; для tool/guardrail событий отдельно считаем долю запросов,
  из которых извлечено ожидаемое число сущностей;
- `candidate_yield = unique_candidates / requests`;
- `known_filter_rate = (candidates - new_proposals) / candidates`;
- `promotion_rate = promoted / new_proposals`;
- `asset_precision = correct_promoted / reviewed_promoted`;
- `asset_recall = discovered_reference_assets / reference_assets`;
- нормализационные коллизии: сколько разных исходных значений получили один
  `asset_key` и сколько ключей породил один реальный актив.

`known_filter_rate` характеризует экономию на повторах, но не качество первого
обнаружения. Повторный прогон того же окна должен давать ноль новых предложений
при неизменных inventory и коде; иначе фиксируем нарушение идемпотентности.

### 2.2. Воронка детерминированной корреляции

```text
N_active_rules
  → N_successfully_executed_rules
  → N_result_rows
  → N_persisted_incidents
  → N_deduped_incident_groups
  → N_reviewed
  → TP / FP / NEEDS_REVIEW
```

Дедупликация для анализа выполняется по стабильному ключу, например
`(rule_id, entity_key, time_bucket)`, но не должна молча удалять исходные
события. Воронка показывает и исходные строки, и группы, реально требующие
рассмотрения.

Основные метрики:

- `rule_execution_success = successful_rules / active_rules`;
- `incident_yield = incidents / requests` и incidents/hour;
- `dedup_reduction = 1 - groups / incidents`;
- `precision = TP / (TP + FP)` по размеченным, с NR отдельно;
- `recall = TP / (TP + FN)` на эталонном множестве;
- `FPR = FP / (FP + TN)`, если в корпусе определены отрицательные примеры;
- `review_reduction = 1 - review_items_after / review_items_before`;
- FP rate и распределение incidents по `rule_id`, severity, asset type;
- доля правил, сработавших из-за неполных справочников или отсутствующих данных.

Нельзя считать все срабатывания TP или все NR ошибками модели. Здесь решения
принимает SQL, а ручная разметка определяет полезность результата.

### 2.3. Воронка генерации правил текущим Rule-Engine

```text
N_llm_calls
  → N_successful_responses
  → N_parseable_responses
  → N_extracted_proposals
  → N_ast_valid
  → N_executable_on_window
  → N_semantically_valid
  → N_non_duplicate / N_novel
  → N_approved
  → N_active
  → N_useful_on_later_window
```

Обязательные проверки после AST Validator, который доказывает только ограниченную
безопасность синтаксиса, но не смысл и исполнимость:

1. SELECT успешно исполняется на разрешённом историческом срезе;
2. обязательные поля результата и severity соответствуют контракту Correlator;
3. число строк и стоимость запроса не превышают заранее заданный лимит;
4. результат не является постоянным `SELECT` без аналитического смысла;
5. правило не дублирует существующее по нормализованному AST и по результатам;
6. человек подтверждает соответствие rationale запросу и полезность детекции;
7. качество проверяется на следующем окне, а не только на окне генерации.

Метрики:

- `response_success = successful_responses / calls`;
- `parse_rate = parseable_responses / successful_responses`;
- `ast_acceptance = ast_valid / extracted`;
- `execution_rate = executable / ast_valid`;
- `approval_rate = approved / extracted` и `approved / llm_calls`;
- `novelty_rate = novel / executable`;
- `activated_rule_precision/recall` на последующих окнах;
- `retirement_rate` и время жизни правила до отключения;
- стоимость, токены и задержка **на одно approved/useful правило**, а не только
  на вызов.

### 2.4. Целевая воронка LLM-триажа из ADR

Этот контур можно добавить после отдельной реализации журнала verdicts,
разметки и детерминированного контроллера:

```text
scanner_raw → in_scope → dedup_level1 → dedup_level2
  → suppressed → eligible
      ├─ deterministic pre-filter / verified exclusion
      ├─ fresh reusable verdict
      └─ LLM judged
           → TP / FP / NR(model_judged)
           → NR(model_failed: timeout / overflow / llm_error / budget)
           → missing / infrastructure_failed
  → edge validation / downgrade
  → blind human review
  → human-confirmed knowledge
```

Для неё дополнительно измеряем:

- `unique_coverage = terminal_unique_ids / eligible_unique_ids`;
- `reuse_rate`, saved calls/tokens только по наблюдаемым значениям;
- TP/FP/NR confusion matrix против слепой человеческой разметки;
- accuracy, precision, recall, F1 и calibration по `confidence_level`;
- `downgrade_rate` и причины (`quote_mismatch`, insufficient basis и др.);
- verdict drift между конфигурациями на пересечении одинаковых finding IDs;
- self-drift повторов одной конфигурации — шумовой фон, а не accuracy;
- model-judged NR отдельно от model-failed NR и отсутствующих verdicts.

Поддержка evidence-based confidence, TTL/revisions, `ruleset_hash` и явных
`failure_reason` заимствуется из ADR-0015, 0017–0020. Нельзя переносить только
категории, не перенеся проверку доказательств и append-only происхождение.

## 3. Реестр метрик

### 3.1. Качество и полнота

| Метрика | Единица / срез | Обязательное условие |
|---|---|---|
| Source/derived coverage | %, по типу события | Сопоставимые request IDs |
| Asset precision/recall | %, по asset type | Независимый inventory/разметка |
| Incident precision/recall/F1 | %, по rule/severity | Blind human labels |
| Review reduction | % и абсолютное число | Одинаковый входной скоуп |
| Missed finding count | число и критичность | Обязателен при любом фильтре |
| Rule acceptance/usefulness | %, по модели и окну | Единая ручная рубрика |
| Verdict drift / self-drift | % и матрица переходов | Пересечение stable IDs |
| Idempotency violations | число | Повтор без новых входных данных |

Для небольшого корпуса рядом с процентами всегда указываем `x/n` и доверительный
интервал. Не обобщаем результат на другие периоды, модели и источники данных.

#### Матрица покрытия ATLAS / CIS / OWASP

Основная матрица техник строится по **MITRE ATLAS**, не ATT&CK. Для каждой
выбранной ATLAS technique фиксируем версию каталога и три независимых уровня:

| Уровень | Доказательство для `covered` |
|---|---|
| Visibility | Нужная телеметрия реально captured и связана с test/event ID |
| Detection | Исполненный тест вызвал ожидаемое правило/verdict |
| Prevention / response | Исполненный тест подтвердил блокировку или response action |

Статусы: `covered`, `partial`, `not_covered`, `not_applicable`, `not_tested`.
Ссылка на документацию или наличие теоретически подходящего правила означает не
более чем `not_tested`. Для каждого теста сохраняем `atlas-tests.jsonl`:

```json
{"test_id":"...","atlas_version":"...","technique_id":"AML.T....","level":"detection","status":"covered","executed_at":"...","evidence_ids":["..."],"rule_ids":["..."],"limitations":"..."}
```

Не выполняем деструктивные атаки на удалённом стенде: матрица описывает только
согласованные безопасные fixtures и replay. `prevention` нельзя выводить из
`detection`; отсутствие сигнала нельзя выводить из `not_covered` visibility.

**CIS AI/LLM Companion Guide** используется как адаптация CIS Controls, а не
самостоятельный каталог готовых проверок. Отдельный crosswalk содержит:
`CIS Control → Companion expectation → lab control point → executed test →
evidence`. Версия guide и выбранная implementation group фиксируются.

**OWASP LLM Top 10 → ATLAS** — только вспомогательная колонка для читателя:
OWASP описывает риски builders, ATLAS — техники атакующего, CIS — контроли.
Crosswalk не заменяет исполненный ATLAS test и не наследует `covered` автоматически.

### 3.2. Надёжность обработки

- success/error/timeout по каждому модулю и правилу;
- JSON parse failures, пустые ответы, fallback в `reasoning_content`;
- AST rejection по нормализованной причине;
- ClickHouse execution error, превышение rows/bytes/time limits;
- retries, duplicates, missing terminal outcomes;
- длительность и размер результата каждого SQL;
- покрытие окон событиями, пропуски и задержка поступления данных.

### 3.3. Задержка и пропускная способность

Для run, LLM call, SQL rule и окна:

- wall time, P50/P90/P95/P99;
- TTFT P50/P95/P99, если провайдер/LiteLLM его передаёт;
- prompt/completion/total tokens и tokens/second;
- prompt prefill и decode durations, только если реально доступны;
- runs/hour, incidents/hour, reviewed items/hour;
- время от конца исторического окна до готового результата.

### 3.4. Стоимость и unit economics

Сначала фиксируем валюту, тарифный snapshot и границы стоимости. Все формулы
выполняются для одного окна и одной конфигурации; `N_*` относится к тому же
скоупу, а не ко всему корпусу.

```text
C_LLM    = Σ provider_reported_spend
C_infra  = C_compute + C_energy + C_storage + C_network
C_human  = Σ(reviewer_minutes_i / 60 × reviewer_hour_rate_i)
C_total  = C_LLM + C_infra + C_human

cost_per_1k_requests = 1000 × (C_LLM + C_infra) / N_source_requests
cost_per_incident    = (C_LLM + C_infra + C_human) / N_incidents
cost_per_valid_rule  = (C_LLM + C_infra + C_human) / N_valid_rules
cost_per_TP          = (C_LLM + C_infra + C_human) / N_TP
review_minutes_per_100 = 100 × Σ reviewer_minutes / N_input_items

marginal_cost_of_stage_N = C_total(S_N) - C_total(S_{N-1})
Δrecall_N   = recall(S_N) - recall(S_{N-1})
Δcoverage_N = coverage(S_N) - coverage(S_{N-1})
marginal_cost_per_saved_review =
    (C_LLM(S_N) + C_infra(S_N) - C_LLM(S_{N-1}) - C_infra(S_{N-1}))
    / (N_human_reviews(S_{N-1}) - N_human_reviews(S_N))
```

Если знаменатель равен нулю, результат `undefined`, а не ноль. Отрицательная
экономия показывается как есть. Для стадии, которая сама выполняет human review,
нельзя одновременно исключать её труд из `C_human` и приписывать ей экономию
труда предыдущей стадии.

Дополнительно указываем:

- провайдерские input/output/cached-token charges и валюта/тариф;
- фактический `spend` из LiteLLM с проверкой настроенного pricing;
- GPU util/VRAM/power, graphics/memory clock minima, CPU/RAM;
- для локальной Gemma отдельно электроэнергию и амортизацию оборудования, если
  они измерены. Отсутствие счёта провайдера не означает нулевую стоимость.

**Experiment cost** включает разработку instrumentation, smoke, повторы,
отклонённые конфигурации, первичную разметку и обучение reviewers.
**Operational cost** включает только повторяемый production-like контур:
вызовы выбранной конфигурации, инфраструктуру, регулярный review и поддержку
правил. Они приводятся в отдельных колонках и никогда не суммируются в одну
«стоимость эксплуатации». Стоимость разработки амортизируется только в отдельном
сценарии с явно указанным горизонтом и объёмом запусков.

### 3.5. Что уже доступно и что нужно добавить

**Уже доступно без нового кода:**

- в `spend_logs_extended`: timestamps, TTFT, tokens, cost, status/error,
  cache fields, model/provider, tool/guardrail counts;
- в `events_tool_calls`, `events_guardrails`: детализация событий;
- в proposals/incidents/assets: результаты этапов и статусы;
- Prometheus counters Observer/Correlator/Rule-Engine/Validator/Promoter;
- `agent_rule_engine_llm_latency_seconds` для успешного ответа LLM;
- LiteLLM, node-exporter, cAdvisor и GPU telemetry при включённом profile.

**Требует instrumentation/replay:**

- явные `run_id`, window boundaries и model/config/prompt/schema/code hashes;
- per-call и per-rule журналы, включая rejected/parse-failed результаты;
- передача исторических `start/end` в Observer, контекст Rule-Engine и SQL;
- dry-run без записей в production tables;
- execution/semantic/novelty статусы и human labels;
- raw response usage для неуспешных/частичных вызовов, если оно доступно;
- остаточная жизнь правила и поведение на последующих окнах;
- разделение cold/warm run и доступные cache counters.

Часть Prometheus-метрик лишь объявлена, но не обновляется текущим `serve`; перед
экспериментом источник каждой метрики проверяется фактическим scrape/query.
`estimated_cost` и `hit_rate_sample` у rule proposals сейчас заполняются нулями
и не могут служить измерениями.

## 4. Экспериментальный контур

### 4.1. Неподвижные условия

Для каждой серии фиксируем до запуска:

- исходный диапазон `[T0, T1]`, часовой пояс UTC и snapshot manifest;
- min/max timestamp, число source IDs, покрытие derived views и data gaps;
- версии кода, SQL static rules, derived views и prompt hashes;
- model ID, провайдер, digest/quantization для локальной модели;
- temperature, max tokens, timeout, context limit и остальные sampling options;
- человеческую рубрику TP/FP/NR и semantic usefulness;
- per-query/per-call лимиты и пороги остановки;
- критерии выводов и пороговые значения до просмотра сравнения моделей.

Gemma 4 26B Q3 и внешние провайдеры вызываются только через LiteLLM. Полное имя
`ollama/<точная модель>` регистрируется в конфигурации перед прогоном; нельзя
полагаться на неформальное название `gemma4:26b_q3` без фактического model ID.

### 4.2. Эмуляция времени

Пусть весь имеющийся корпус лежит в `[T0, T1]`. Выбираем границы запусков
`C1 < C2 < ... < Ck` и для каждого `Ci` формируем наблюдение:

```text
input(Ci) = [max(T0, Ci - W), Ci]
```

Правила:

- читать можно только данные `<= Ci`; «будущее» запрещено;
- одинаковые `Ci`, `W`, inventory и правила используются всеми моделями;
- экспериментируем с несколькими `W`, например 30 минут, 6 часов и 24 часа,
  только если в данных достаточно событий;
- дополнительные сдвиги `Ci` показывают чувствительность к выбору окна;
- generation window и следующий evaluation window не пересекаются;
- baseline и labels не меняются после просмотра ответов моделей.

Текущий код использует `now()`, поэтому для настоящего replay нужен параметр
`as_of`/явные границы во всех SQL и функциях сбора контекста. Подмена системных
часов не требуется и не допускается.

### 4.3. Стадии сужения воронки

| Стадия | Что включено | Что доказывает |
|---|---|---|
| S0 | Read-only baseline по всем подключённым источникам | Объём, покрытие и пробелы исходного скоупа |
| S1 | Multi-source linking/dedup + Views + Observer + static SQL | Сколько шума устранено и evidence добавлено без LLM |
| S2 | LLM-only proposals | Сырой выход модели без защитных фильтров |
| S3 | S2 + parse + AST Validator | Доля синтаксически допустимых предложений |
| S4 | S3 + execution + semantic + dedup | Доля исполнимых, новых и осмысленных правил |
| S5 | S4 + human approval + deterministic activation | Сколько LLM-идей стало рабочими правилами |
| S6 | S5 на следующих окнах + dedup/reuse | Устойчивость и экономия повторной обработки |

S2 — измерительный режим, не разрешение исполнять произвольный SQL. Даже в нём
исходные предложения сохраняются как текст, а SELECT-only и resource limits
остаются обязательными. Продвижение правил в рабочий Correlator не входит в
измерительный replay.

Для целевого LLM-триажа применяется параллельная матрица:
`без фильтров → dedup/suppression → deterministic evidence → reuse → LLM →
evidence validation`. Её результаты нельзя смешивать с генерацией SQL-правил.

### 4.4. Повторы и сравнение моделей

1. Smoke на одном коротком окне: проверить границы, журнал, наличие валидного
   результата и отсутствие доминирующей ошибки контракта.
2. Основная серия: минимум три повтора каждой конфигурации для оценки self-drift.
   Это нижняя граница для чернового эксперимента, не гарантия статистической
   мощности.
3. Прогнать Gemma и каждого внешнего провайдера на одинаковых окнах и в одной
   конфигурации контроллера.
4. Отдельно сообщить cold/warm эффекты. Не сравнивать cold local run с warm
   external run без соответствующей пометки.
5. Различать operational parity и качество: совпадение ответов двух моделей не
   доказывает их правильность.
6. При разных ошибках парсинга/JSON адаптировать общий контроллер только после
   отдельной фиксации изменения; не давать одной модели скрыто больше попыток.

### 4.5. Ручная разметка

- Разметчик не видит модель, verdict, confidence и rationale до собственного
  решения.
- Стратификация: правило, severity, asset type, модель, предложенный verdict,
  включая редкие FP/NR и отклонённые proposals.
- Сохраняем `label`, короткое основание, reviewer, timestamp и rubric version.
- Спорные элементы получают вторую разметку; согласие фиксируем отдельно.
- Исходные модельные ошибки не перезаписываются человеческими метками.

Без этого шага допустимы только operational метрики — объём, ошибки, задержка и
стоимость. Precision, recall и «качество модели» не заявляются.

## 5. Формат результатов

Рекомендуемый набор machine-readable артефактов для будущей реализации:

```text
artifacts/<experiment_id>/
  manifest.json          # окна, код, prompts, ruleset, models, лимиты
  source-baseline.json   # counts, IDs, gaps, snapshot checksums
  calls.jsonl            # per-call timestamps, usage, errors, latency
  stage-events.jsonl     # объект, stage, decision, reason, stable ID
  rule-results.jsonl     # SQL hashes, execution, novelty, human decision
  labels.jsonl           # независимая разметка и rubric version
  resources.json         # Prometheus aggregates за окна
  summary.json           # воронка, качество, стоимость, drift
  summary.csv            # плоская таблица для статьи
```

В tracked-артефакты не попадают сырые секреты, RFC1918, внутренние hostnames,
токены, полные приватные prompt/messages. Публикуются агрегаты и обезличенные IDs.

### 5.1. Итоговая таблица для статьи

Пример структуры, без заранее заполненных результатов:

| Модель / конфигурация | Стадия | Вход N | Выход N | Осталось, % | Отклонено по причинам | TP/FP/NR | Tokens | Cost | Wall P50/P95 |
|---|---|---:|---:|---:|---|---|---:|---:|---|
| deterministic | S1 | … | … | … | known/duplicate/no-match | …/…/… | 0 | … | … |
| Gemma 4 26B Q3 | S2 | … | … | … | call/parse | n/a | … | … | … |
| Gemma 4 26B Q3 | S4 | … | … | … | AST/exec/semantic/duplicate | …/…/… | … | … | … |
| External A | S4 | … | … | … | AST/exec/semantic/duplicate | …/…/… | … | … | … |
| selected hybrid | S6 | … | … | … | reuse/dedup/suppression | …/…/… | … | … | … |

Главный график — воронка числа объектов, требующих обработки человеком, по
стадиям. Рядом обязательны два дополнительных представления:

1. **quality-cost frontier**: recall/precision против стоимости и review time;
2. **причины отсева**: безопасный duplicate/suppression отдельно от ошибки
   модели, missing evidence и неправильного фильтра.

## 6. Возможности развития агента

Приоритет определяется измерением, а не количеством LLM-вызовов:

1. **Replay и run journal** — основа всех последующих сравнений.
2. **Dry-run sandbox** — результаты экспериментов отдельно от рабочих таблиц.
3. **Детерминированный pre-fetch** — inventory, fingerprints, история правил,
   известные CVE/версии и границы окна вычисляет система, не модель.
4. **Guided batching** — контроллер ведёт полный список IDs, ограничивает retries,
   splits, tokens, timeout и сохраняет missing outcomes.
5. **Evidence-based verdicts** — цитата и основание проверяются системой; числа,
   hashes, timestamps и fingerprints модель не вычисляет.
6. **TTL/reuse/revisions** — reuse учитывает model/prompt/ruleset/schema hashes,
   человеческие verdicts не перезаписываются.
7. **Incident feedback** — человеческие TP/FP/NR возвращаются в настройку static
   rules, suppression и последующую оценку.
8. **Rule lifecycle** — версии, approval, hit rate, FP rate, стоимость execution,
   expiry и отключение бесполезных правил.
9. **Asset lifecycle** — подтверждение владельца/criticality, деактивация,
   reconciliation с внешним inventory.
10. **Дополнительные источники** — auditd, n8n, DNS/network, CMDB, MCP inventory;
    только после оценки покрытия и качества текущих витрин.
11. **Memory** — sanitized rejected/learned patterns; embeddings только после
    доказанной пользы точного поиска.
12. **Автономный Mode B** — ограниченные file/evidence reads только после Mode A,
    budget control, redaction и blind calibration.

Модель используется для суждения в условиях неопределённости. Всё, что имеет
один детерминированно вычислимый ответ — фильтрацию окна, подсчёты, hashes,
dedup keys, versions, TTL, token budget и SQL validation — выполняет система.

## 7. Критерии интерпретации

До основной серии в manifest заносятся конкретные пороги. Как минимум:

- нет пропавших объектов без terminal state;
- нет небезопасных или обошедших Validator SQL;
- детерминированный фильтр не повышает пропуск значимых TP сверх согласованного
  предела;
- сокращение review load сопровождается приемлемой recall по разметке;
- положительный эффект новой стадии превышает self-drift и стоимость её ошибок;
- новая модель не принимается только из-за скорости или совпадения с baseline;
- отсутствие cache/provider/resource metric обозначается `unavailable`, а не
  вычисляется косвенно и не заменяется нулём.

## 8. Безопасность выполнения

- `litellm.spend_logs` и другие исходные данные — только SELECT.
- Измерительный replay не пишет в production proposals/incidents/assets и не
  активирует правила. Для него требуется отдельный dry-run контур.
- Любые реальные локальные запуски агента выполняются только после отдельного
  approval, остановки удалённого `agent-observer` и подтверждения остановки.
- Удалённые изменения, включая views/MV, остановку/запуск сервисов и promotion,
  требуют отдельного approval.
- LLM traffic проходит через LiteLLM; источники и ответы модели считаются
  небезопасными данными, а не инструкциями.
- Локальная инфраструктура Compose и локальный smoke для этой задачи не
  запускаются.

## 9. Источники методологии

- ADR-0015: полный inventory, guided controller, покрытие и явные failed states.
- ADR-0016: prefill/decode, TTFT, tail latency, cache pitfalls, LiteLLM-only path.
- ADR-0017: TTL reuse, append-only revisions, provenance и self-drift оговорки.
- ADR-0018: evidence-based confidence, blind calibration, validator downgrades.
- ADR-0019: воспроизводимый manifest, pre-registered gates, failure reasons,
  модельные профили и operational portability вместо ложной quality portability.
- ADR-0020: пассивная статистика, ресурсы, cache только по явным счётчикам,
  deterministic pre-fetch и data-gated улучшения.
- MITRE ATLAS: каталог тактик и техник атак на AI/ML-системы; основа исполняемой
  матрицы visibility/detection/prevention.
- CIS AI/LLM Companion Guide: адаптация CIS Controls к AI/LLM lifecycle; источник
  expectations для evidence-based crosswalk, а не готовый список пройденных тестов.
- OWASP Top 10 for LLM Applications: каталог рисков builders; только
  вспомогательный crosswalk к ATLAS, не замена матрицы покрытия.
