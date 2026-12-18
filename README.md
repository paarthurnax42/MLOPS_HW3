# NimbusDesk support agent — MLOps HW3 (упрощённый вариант)

Агент поддержки: RAG по корпусу NimbusDesk (только `public` + `current`), 5 инструментов
через отдельный domain HTTP-сервис, долговременная память с перепроверкой в PG,
SSE-стриминг, идемпотентное создание тикетов только после явного подтверждения,
JSONL-трассы, сравнение baseline/candidate на 12 зафиксированных сценариях.

## Запуск из чистого клона

Требуется: Linux, Docker + docker compose v2, NVIDIA GPU (16 ГБ VRAM) и
nvidia-container-toolkit (`nvidia-smi` должен работать). Проверено на:
Linux Mint, RTX 4060 Ti 16GB, 32 ГБ RAM.

```bash
cd /home/john42galt/projects/MLOps/HW3
make env        # создаст .env из .env.example (HF_TOKEN можно оставить пустым — модели открытые)
make up         # первый запуск: образ vLLM ~10 ГБ + веса ~3.4 ГБ + bge-m3 ~2.3 ГБ, 10–25 мин
make seed       # загрузка корпуса в PG (идемпотентно)
make health     # app / domain / llm — все должны ответить
make test       # 17 проверок без LLM и без ключей
```

Если `make health` показывает `llm: false` — vLLM ещё грузит веса, смотрите
`docker compose logs -f vllm` и повторите через пару минут.

## Зафиксированные версии (пины)

| Компонент | Версия |
|---|---|
| LLM-сервер | `vllm/vllm-openai:v0.35.0` |
| Модель | `cyankiwi/Qwen3-4B-Instruct-2507-AWQ-4bit` (AWQ 4-bit, llm-compressor, ~3.4 ГБ) |
| БД | `pgvector/pgvector:1.0.0-pg16` (PostgreSQL 16 + pgvector 1.0.0) |
| Python | 3.12 (образы `python:3.12-slim`) |
| uv | `ghcr.io/astral-sh/uv:0.14.0` |
| Jaeger (опционально) | `jaegertracing/all-in-one:1.56` |
| Эмбеддинги | `BAAI/bge-m3` (CPU, в процессе приложения) |
| Переранжирование (candidate) | `BAAI/bge-reranker-v2-m3` (CPU, в процессе приложения) |

**Про модель.** В плане фигурировал id `Qwen/Qwen3-4B-Instruct-AWQ` — такого репозитория
на HF нет. Используем ближайший реальный эквивалент: AWQ-квант официальной
`Qwen/Qwen3-4B-Instruct-2507` (non-thinking, tool calling, streaming, usage в
OpenAI-совместимом API vLLM; контекст ограничен до 8192). Если квант не заведётся,
запасной вариант — `Qwen/Qwen3-4B-Instruct-2507-FP8` (официальный, ~4.5 ГБ, тоже
влезает; поменять `--model` в compose и `llm.model` в обоих configs).

Перепин образов при необходимости:
```bash
docker pull vllm/vllm-openai:latest
docker image inspect vllm/vllm-openai:latest --format '{{index .RepoTags 0}} {{.Id}}'
# тег из вывода — в docker-compose.yml вместо текущего
```

## Зависимости: uv, нестрогие диапазоны + lock

- `pyproject.toml` (корень: app/client/eval/tests) и `domain/pyproject.toml` — диапазоны `>=`.
- Точная фиксация — в `uv.lock` и `domain/uv.lock` (оба коммитятся). `requirements.txt` нет.
- Образы собираются через `uv sync --locked`, локальное обновление: `make lock` (нужен uv на хосте).
- `torch` объявлен явно и привязан к CPU-индексу (`[tool.uv.sources]`), чтобы не тянуть CUDA-колёса.
- В образ app устанавливается и dev-группа (pytest) — `make test` выполняется внутри контейнера.
- Опциональный extra `otel` ставится в образ, но включается только `OTEL_ENABLED=1`.

## Команды

| Команда | Что делает |
|---|---|
| `make up` / `make down` | поднять / остановить (данные в volumes сохраняются) |
| `make clean` | **удалить все volumes проекта**: БД (диалоги, память, тикеты) и кэш моделей. Другие проекты не затрагиваются. Восстановление: `make up && make seed` |
| `make env` | `.env` из `.env.example` (секреты только через окружение) |
| `make health` / `make ps` / `make logs` | проверки и диагностика |
| `make seed` | идемпотентная загрузка корпуса (тикеты/диалоги не трогает) |
| `make test` / `make release-check` | 17 автотестов без LLM |
| `make eval CONFIG=baseline\|candidate` | 12 зафиксированных сценариев × 1 прогон, без LLM-судьи |
| `make eval-dev CONFIG=...` | отладочный прогон на cases_dev (в сводку не попадает) |
| `make sheet` | лист ручной оценки → `reports/manual_scores.md` |
| `make summary` | сводка по manual_scores.json → `reports/summary.md` |
| `make load CONFIG=candidate CONCURRENCY=1\|4\|8` | нагрузка: прогрев 3 + 10 запросов, смесь из 6 |
| `make traces` | экспорт двух трасс → `reports/trace_analysis.md` |
| `make rebuild-memory` | пересборка векторного индекса памяти из PG |
| `make release CONFIG=candidate` / `make rollback` | переключение конфигурации приложения / откат на baseline |
| `make dialogs` | counts диалогов/сообщений (проверка сохранности при переключении) |
| `make validate` | валидация данных из базовой репы (stdlib, на хосте) |

## Порядок сдачи (пайплайн)

```bash
make env && make up && make seed && make health
make test
make eval-dev CONFIG=baseline        # отладка (опционально)
# заполнить дату/commit в reports/hypothesis.md и закоммитить ДО финальных прогонов
make eval CONFIG=baseline
make eval CONFIG=candidate
make sheet                           # заполнить reports/manual_scores.json вручную (24 ответа)
make summary
make load CONFIG=candidate CONCURRENCY=1
make load CONFIG=candidate CONCURRENCY=4
make load CONFIG=candidate CONCURRENCY=8   # бонус
make traces                          # дописать «почему» в reports/trace_analysis.md
# заполнить reports/REPORT.md, DEMO.md — сценарий живой демонстрации
```

## Назначение таблиц (PG, один инстанс)

- `documents`, `chunks` — корпус и векторный индекс (pgvector); источник истины — documents,
  индекс производный; актуальность через `status='current'`, доступ через `scope`.
- `dialogs`, `messages`, `requests` — история и состояния запросов
  (running/completed/cancelled/failed), идемпотентность /chat, config_version в каждом запросе.
- `memory_facts` — источник истины памяти (owner, key, value, version, tombstone);
  `memory_vec` — производный векторный индекс, при поиске каждая запись перепроверяется в PG.
- `proposals` — предложения обращений (proposed/superseded/consumed), content_hash.
- `tickets` — пишет **только domain-сервис**; ключ идемпотентности → сохранённый ответ.
- `traces` — зарезервирована; основные трассы — JSONL в `traces/` (по request_id).

## Секреты

Токены тестовых идентичностей и HF_TOKEN — только через `.env` (в `.gitignore`).
В репозитории ключей нет. `.env.example` содержит публичные тестовые токены фикстур.

## Jaeger (опционально, профиль traces)

```bash
# в .env: OTEL_ENABLED=1
docker compose --profile traces up -d
# UI: http://localhost:16686
```
По умолчанию не стартует; основные трассы — JSONL, они пишутся всегда.

## Честные ограничения (идут в отчёт)

- Эмбеддинги и ранкер считаются в процессе приложения на CPU (влияет на TTFT candidate).
- `restart_application` в раннере — переподключение к той же БД; настоящий перезапуск
  показан в DEMO.md (`make down && make up`).
- Повторы 429/5xx делает SDK (`max_retries=2`); отдельный счётчик попыток не ведётся,
  в трассе `attempt: 1` на уровне нашего цикла.
- Стоимость в деньгах не считается: модель локальная; приводим токены и ресурсы.
- Отмена останавливает цикл между шагами; генерация внутри vLLM может доработать текущий вызов.

## Что уже проверено (и что остаётся проверить на вашем ПК)

Проверено при подготовке файлов (в песочнице, без GPU):
- `uv lock` + `uv sync --locked` (корень и domain) — ставятся на Python 3.12, torch только CPU;
- 17/17 автотестов против настоящего PostgreSQL 15 + pgvector (эмбеддинги были
  детерминированной hash-заглушкой из-за лимита RAM песочницы — на вашем ПК пойдёт реальный bge-m3);
- 21/21 сквозных HTTP-проверок (SSE, proposal→confirm, идемпотентность, 502→повтор,
  память, 401/403/409) против живых uvicorn-серверов с mock-LLM;
- полный пайплайн eval: 12 сценариев × baseline/candidate → sheet → aggregate → traces.

На вашем ПК остаётся проверить с настоящей моделью: `make up && make seed && make health`,
`make test` (уже с real bge-m3), затем пайплайн прогонов из раздела выше.

## Структура

```
app/      harness агента (двухфазный шаг), RAG, память, инструменты, SSE API
domain/   HTTP-сервис NimbusDesk (account/status/tickets + идемпотентность + имитатор сбоев)
storage/  init.sql, chunker, идемпотентный seed
client/   CLI (chat/cancel/confirm/remember/forget/health/req)
eval/     runner, score, sheet, aggregate, load, traces
tests/    17 проверок без LLM (FakeLLM, изолированная БД на тест)
configs/  baseline.yaml / candidate.yaml (одно отличие: rerank top-30 -> top-4)
conf/     eval_list.txt — зафиксированные 12 сценариев
prompts/  system.md (v1)
data/     фикстуры из KissOfTheVoid/mlops-hw-3-base
reports/  hypothesis.md, REPORT.md, артефакты прогонов
traces/   JSONL/JSON-трассы по request_id
```
