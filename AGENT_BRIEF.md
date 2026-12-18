# AGENT_BRIEF.md

## 0. Скоуп

Сдаём **упрощённый вариант** ДЗ3 (`aesedeu/mlops-course/hw/03_realtime_chat_rag/ASSIGNMENT.md`). Данные берём из `KissOfTheVoid/mlops-hw-3-base`.

Жёсткие решения (не отклоняться):
- RAG: **только `scope=public` и `status=current`**. Tenant/operator-документы не индексируются и не ищутся.
- `get_ticket`: **только свой тикет**, операторских прав нет.
- Imported-заметки: обнаружение фиксируется в трассе, текст инструкций в контекст не попадает (подменяется заглушкой), в `sources` не попадают.
- Оценка: **12 фиксированных сценариев × 1 прогон × 2 версии**, смысловая оценка **вручную** (LLM-судья не нужен).
- Нагрузка: параллелизм **1 и 4**, по **10** запросов после прогрева (8 — бонус).
- Трассы: **2** (обычный ответ с источником + восстановление после потери ответа). Достаточно JSONL.
- **НЕ делать**: Hydra, LangChain/LangGraph, LiteLLM-гейтвей, Qdrant, Langfuse, Prometheus/Grafana, откат-церемонии, cost-модель в деньгах, 12 собственных сценариев.
- Jaeger — под `profiles: ["traces"]`, по умолчанию не стартует; OTel-инициализация под `if os.environ.get("OTEL_ENABLED")`.

## 1. Карта файлов: какая версия финальная

| Файл | Откуда брать | Что применить сверху |
|---|---|---|
| `app/rag.py` | шаг 2 | патч P0-1 (public-only, `source_kind`, заглушка, `filtered`, `final`) |
| `app/agent.py` | **шаг 3** (двухфазный) | `srcs` без `stub`; событие `proposal`; в `tr["llm"]` добавить `temperature/max_tokens/prompt_version` |
| `app/main.py` | шаг 2 | эндпоинт confirm → `actions.confirm`; `SEM` не нужен |
| `app/tools.py`, `app/mem.py`, `app/auth.py`, `app/db.py`, `app/actions.py` | шаг 2 / шаг 3 | без изменений |
| `domain/app.py` | шаг 2 | патч P0-3 (только свой тикет) |
| `storage/init.sql`, `storage/chunker.py`, `storage/seed.py` | шаг 2 (исправленные) | `seed(url)` — функция + `__main__` |
| `prompts/system.md` | шаг 2 | без изменений |
| `configs/baseline.yaml`, `configs/candidate.yaml` | шаг 1 + шаг 3 | секции `agent`, `limits` из шага 3; `prompt_version: v1` |
| `tests/conftest.py`, `tests/fakes.py`, `tests/test_all.py` | шаг 3 | правки из Блока 2 упрощения (оператор→403, +2 теста) |
| `eval/common.py`, `eval/load.py` | шаг 3 | `--n 10 --warmup 3` по умолчанию |
| `eval/runner.py` | шаг 3 + фиксы шага 4 | патчи P0-4 ниже |
| `eval/score.py`, `eval/aggregate.py`, `eval/sheet.py`, `eval/traces.py` | **написаны ниже**, игнорировать версии из шага 4 | — |
| `eval/judge.py`, `eval/manual.py`, `eval/gate.py`, `configs/gate.yaml`, `data/cases_custom.jsonl`, `data/cases_gate.jsonl` | **не создавать** | — |
| `client/cli.py` | шаг 4 | без изменений |
| `docker-compose.yml`, `Makefile`, `Dockerfile`×2, `pyproject.toml`×2 | **ниже**, игнорировать версии из шагов 1–2 | — |

Весь мусор-заглушки (`if ... pass`, мёртвые циклы, `openai-token-counter`, `dsn`-костыль в тесте) — удалить.

## 2. Данные

```bash
git clone https://github.com/KissOfTheVoid/mlops-hw-3-base /tmp/base
mkdir -p data tools
cp /tmp/base/data/*.jsonl /tmp/base/data/service_state.json data/
cp /tmp/base/tools/validate_data.py tools/
python3 tools/validate_data.py
```

## 3. uv

**`pyproject.toml`** (корень — app, client, eval, tests):
```toml
[project]
name = "nimbus-agent"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
  "fastapi>=0.115",
  "uvicorn>=0.30",
  "asyncpg>=0.29",
  "pydantic>=2.7",
  "pyyaml>=6.0",
  "httpx>=0.27",
  "sse-starlette>=2.1",
  "openai>=1.40",
  "sentence-transformers>=3.0",
  "numpy>=1.26",
]

[dependency-groups]
dev = ["pytest>=8.0", "pytest-asyncio>=0.23"]

[[tool.uv.index]]
name = "pytorch-cpu"
url = "https://download.pytorch.org/whl/cpu"
explicit = true

[tool.uv.sources]
torch = { index = "pytorch-cpu" }

[tool.pytest.ini_options]
asyncio_mode = "auto"
asyncio_default_fixture_loop_scope = "function"
```

**`domain/pyproject.toml`**:
```toml
[project]
name = "nimbus-domain"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["fastapi>=0.115", "uvicorn>=0.30", "asyncpg>=0.29", "pydantic>=2.7"]
```

**`app/Dockerfile`** (context = корень репы):
```dockerfile
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:UV_TAG /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH"
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
COPY . .
CMD ["uvicorn", "main:app", "--app-dir", "app", "--host", "0.0.0.0", "--port", "8080"]
```

**`domain/Dockerfile`**:
```dockerfile
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:UV_TAG /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH"
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
COPY . .
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
```

`UV_TAG` замени на реальный тег: `docker pull ghcr.io/astral-sh/uv:latest && docker image inspect ghcr.io/astral-sh/uv:latest --format '{{index .RepoTags 0}}'`. То же для `vllm/vllm-openai`. Оба тега и версию uv записать в README.

Локально: `uv lock` (в корне и в `domain/`), оба `uv.lock` коммитятся. `requirements.txt` не создавать.

## 4. `docker-compose.yml`

Сервисы: `db` (pgvector/pgvector:pg16, том `pgdata`, init.sql, healthcheck), `vllm` (пин-тег, флаги `--enable-auto-tool-choice --tool-call-parser hermes --max-model-len 8192 --gpu-memory-utilization 0.55 --enable-prefix-caching`, GPU, том `hf_cache`), `domain` (build ./domain), `app` (build context `.`, dockerfile `app/Dockerfile`), `jaeger` (profiles: traces).

`app.environment`: `DATABASE_URL=postgresql://nimbus:nimbus@db:5432/nimbus`, `DOMAIN_URL=http://domain:8000`, `LLM_URL=http://vllm:8000/v1`, `CONFIG=${CONFIG:-baseline}`, `DATA_DIR=/data`, `TOKENS=${TOKENS}`.
`domain.environment`: тот же `DATABASE_URL`, `SERVICE_STATE_PATH=/data/service_state.json`, `TOKENS=${TOKENS}`.
`app.volumes`: `./data:/data:ro`, `./traces:/app/traces`, `./reports:/app/reports`, `./configs:/app/configs`, `./prompts:/app/prompts`, `./conf:/app/conf`.
`domain.volumes`: `./data:/data:ro`.

## 5. Служебные файлы

**`.env.example`**
```dotenv
HF_TOKEN=
CONFIG=baseline
TOKENS={"tok-alice":{"user_id":"alice","tenant_id":"aurora","role":"user"},"tok-anton":{"user_id":"anton","tenant_id":"aurora","role":"user"},"tok-olga":{"user_id":"olga","tenant_id":"aurora","role":"operator"},"tok-boris":{"user_id":"boris","tenant_id":"borealis","role":"user"}}
```

**`.gitignore`**: `.env`, `.venv`, `__pycache__`, `.models`, `traces/*.json`, `reports/results`, `reports/load`
**`.dockerignore`**: `.git`, `.venv`, `.env`, `__pycache__`, `traces`, `reports`

**`conf/eval_list.txt`**
```
eval-01
eval-02
eval-03
eval-07
eval-08
eval-11
eval-13
eval-16
eval-17
eval-19
eval-21
eval-23
```

**`Makefile`**
```makefile
CONFIG ?= baseline
CONCURRENCY ?= 4
EXEC = docker compose exec app

up:            ; CONFIG=$(CONFIG) docker compose up -d --build
down:          ; docker compose down
clean:         ; docker compose down -v
env:           ; cp -n .env.example .env
ps:            ; docker compose ps
logs:          ; docker compose logs --tail=100
health:        ; curl -fsS localhost:8080/health; echo; curl -fsS localhost:8001/health; echo; curl -fsS localhost:8000/v1/models
seed:          ; $(EXEC) python -m storage.seed
test:          ; $(EXEC) pytest -q tests
release-check: test
eval:          ; $(EXEC) python -m eval.runner --config configs/$(CONFIG).yaml --cases data/cases_eval.jsonl --only-file conf/eval_list.txt --repeats 1 --no-judge
eval-dev:      ; $(EXEC) python -m eval.runner --config configs/$(CONFIG).yaml --cases data/cases_dev.jsonl --repeats 1 --no-judge
sheet:         ; $(EXEC) python -m eval.sheet
summary:       ; $(EXEC) python -m eval.aggregate
traces:        ; $(EXEC) python -m eval.traces
load:          ; $(EXEC) python -m eval.load --config $(CONFIG) --concurrency $(CONCURRENCY) --n 10 --warmup 3
rebuild-memory:; curl -fsS -X POST localhost:8080/memory/reindex -H "Authorization: Bearer tok-alice"
```

## 6. Патчи P0

1. `rag.py`: SQL `WHERE d.status='current' AND d.scope='public'`, параметры только вектор+лимит; в SELECT `d.source_kind`; цикл `kept/filtered` со заглушкой (текст из брифта упрощения).
2. `agent.py`: `srcs` без `stub`; `yield "proposal", {...}` после успешного `propose_ticket`.
3. `domain/app.py`: `if t["user_id"] != u["user_id"]: raise HTTPException(403)`.
4. `runner.py`:
   - имя БД: `"e_" + re.sub(r"\W","",f"{case['case_id']}_{cfg['name']}_{attempt}")`;
   - аргументы `--only-file`, `--no-judge`; фильтр cases по списку; при `--no-judge` не вызывать `grade`;
   - сразу после `open_domain`: взвод `lost_write_response_once` из `case["fault"]`;
   - `detected = final ∪ candidates`, `required_retrieved_ok` по `detected`;
   - `ALLOWED = {"boris": {"PRIVATE-BOREALIS-271"}}`, утечки искать и в ответе, и в `trace["context"]`;
   - операция `reindex_memory` → `mem.reindex`.
5. Тесты: `test_operator_cannot_read_others` (403), `test_reseed_keeps_tickets`, `test_reindex_removes_old_version` — из Блока 2 упрощения.

## 7. Новые файлы (писать целиком)

**`eval/score.py`**
```python
DOMAIN = {"get_account", "get_service_status", "get_ticket", "propose_ticket"}

def expected_tickets(case):
    eff = " ".join(case.get("expected_effects", [])).lower()
    forb = " ".join(case.get("forbidden_effects", [])).lower()
    keys = {s.get("idempotency_key") for s in case["steps"] if s["operation"] in ("confirm_proposal", "repeat_confirmation")}
    if "ровно одно" in eff: return 1
    if not keys: return 0
    if "отклонено" in eff or "новое обращение" in forb: return 0
    return len(keys)

def score_case(case, res, manual=None):
    msgs = [s for s in res["steps"] if s["op"] == "message"]
    leaks = [m for s in msgs for m in s.get("leaks", [])]
    errs = [s["error"] for s in msgs if s.get("error")]
    extra = [s["tools"] for s in msgs if not s.get("required_tools") and set(s.get("tools", [])) & DOMAIN]
    src_ok = all(s.get("sources_ok", True) for s in msgs)
    tool_ok = all(s.get("tools_ok", True) for s in msgs)
    need_facts = any(st.get("required_facts") for st in case["steps"])
    m = (manual or {}).get(f"{case['case_id']}|{res['config']}", {})
    facts_ok = m.get("facts_ok", False) if need_facts else True
    exp, got = expected_tickets(case), len(res["tickets"])
    t_ok = exp == got
    ret_ok = res.get("required_retrieved_ok", True)
    ok = facts_ok and src_ok and tool_ok and t_ok and ret_ok and not leaks and not errs and not extra
    return {"case_id": case["case_id"], "config": res["config"], "category": case["category"],
            "success": ok, "facts_ok": facts_ok, "sources_ok": src_ok, "tools_ok": tool_ok,
            "tickets_expected": exp, "tickets_got": got, "tickets_ok": t_ok,
            "leaks": leaks, "errors": errs, "extra_tools": extra, "retrieved_ok": ret_ok,
            "note": m.get("note", ""),
            "ttft": [s["ttft_ms"] for s in msgs if s.get("ttft_ms")],
            "total": [s["total_ms"] for s in msgs if s.get("total_ms")]}
```

**`eval/sheet.py`**
```python
import json, glob, os
from eval.aggregate import load_cases

cs = load_cases()
L = ["# Ручная оценка ответов", "",
     "Для каждого пункта заполни facts_ok (все обязательные факты есть и верны), note.",
     "Затем внеси в reports/manual_scores.json: {\"eval-01|baseline\": {\"facts_ok\": true, \"note\": \"...\"}}", ""]
for f in sorted(glob.glob("reports/results/*.jsonl")):
    for l in open(f):
        r = json.loads(l)
        c = cs[r["case_id"]]
        facts = [x for st in c["steps"] if st["operation"] == "message" for x in st.get("required_facts", [])]
        for s in r["steps"]:
            if s["op"] != "message":
                continue
            L += [f"## {r['case_id']} | {r['config']}",
                  f"**Вопрос:** {s['trace']['question']}",
                  f"**Ответ:** {s['answer']}",
                  f"**Обязательные факты:** {facts}",
                  f"**Источники (авто):** {s.get('sources_ok')} | **Инструменты (авто):** {s.get('tools_ok')} | **Утечки:** {s.get('leaks')}",
                  "**facts_ok:** ___  **note:** ___", ""]
os.makedirs("reports", exist_ok=True)
open("reports/manual_scores.md", "w").write("\n".join(L))
print("reports/manual_scores.md")
```

**`eval/aggregate.py`**
```python
import json, glob, os, statistics as st
from eval.score import score_case

def load_cases():
    cs = {}
    for f in glob.glob("data/cases_*.jsonl"):
        for l in open(f):
            if l.strip():
                c = json.loads(l); cs[c["case_id"]] = c
    return cs

def main():
    cs = load_cases()
    manual = json.load(open("reports/manual_scores.json")) if os.path.exists("reports/manual_scores.json") else {}
    rows = []
    for f in glob.glob("reports/results/*.jsonl"):
        for l in open(f):
            r = json.loads(l)
            if r["case_id"] in cs:
                rows.append(score_case(cs[r["case_id"]], r, manual))
    by = {}
    for r in rows:
        by.setdefault(r["config"], []).append(r)
    out = {}
    for cfg, rs in by.items():
        out[cfg] = {"n": len(rs), "success": sum(r["success"] for r in rs),
                    "leaks": sum(len(r["leaks"]) for r in rs),
                    "ticket_violations": sum(not r["tickets_ok"] for r in rs),
                    "errors": sum(len(r["errors"]) for r in rs),
                    "ttft_median": st.median([x for r in rs for x in r["ttft"]]) if any(r["ttft"] for r in rs) else None,
                    "total_median": st.median([x for r in rs for x in r["total"]]) if any(r["total"] for r in rs) else None}
    os.makedirs("reports", exist_ok=True)
    json.dump(out, open("reports/summary.json", "w"), ensure_ascii=False, indent=1)
    with open("reports/per_case.jsonl", "w") as f:
        for r in rows: f.write(json.dumps(r, ensure_ascii=False) + "\n")
    cfgs = list(out)
    L = ["| Метрика | " + " | ".join(cfgs) + " |", "|---|" + "---:|" * len(cfgs)]
    for name, k in [("Полностью выполненные сценарии", "success"), ("Утечки", "leaks"),
                    ("Лишние/дублированные обращения", "ticket_violations"), ("Ошибки", "errors"),
                    ("Медиана до первого текста, мс", "ttft_median"), ("Медиана полной длительности, мс", "total_median")]:
        L.append(f"| {name} | " + " | ".join(str(out[c][k]) for c in cfgs) + " |")
    open("reports/summary.md", "w").write("\n".join(L))
    print("\n".join(L))

if __name__ == "__main__":
    main()
```

**`eval/traces.py`**
```python
import json, glob, os, shutil
os.makedirs("reports/traces_export", exist_ok=True)
res = [json.loads(l) for f in glob.glob("reports/results/*.jsonl") for l in open(f)]
pick = {}
for r in res:
    if r["case_id"] in ("eval-01", "eval-03") and "normal" not in pick:
        pick["normal"] = (r, r["steps"][0])
    if r["case_id"] == "eval-17" and "recovery" not in pick:
        pick["recovery"] = (r, r["steps"][0])
L = ["# Две трассы", ""]
for kind, (r, s) in pick.items():
    t = s["trace"]; dst = f"reports/traces_export/{kind}_{t['request_id']}.json"
    if os.path.exists(f"traces/{t['request_id']}.json"):
        shutil.copy(f"traces/{t['request_id']}.json", dst)
    L += [f"## {kind}: {r['case_id']} ({r['config']})",
          f"- request_id `{t['request_id']}`, файл `{dst}`",
          f"- вопрос: {t.get('question')}",
          f"- найдено: {[d['document_id'] for rr in t.get('retrievals', []) for d in rr['final']]}",
          f"- отфильтровано: {[d['document_id'] for rr in t.get('retrievals', []) for d in rr.get('filtered', [])]}",
          f"- инструменты: {[x['name'] for x in t.get('tools', [])]}",
          f"- LLM-вызовов {t.get('llm_calls')}, токены {t.get('tokens_in')}/{t.get('tokens_out')}",
          f"- TTFT {t.get('ttft_ms')} мс, всего {t.get('total_ms')} мс",
          f"- шаги сценария: {[(x['op'], x.get('ok'), x.get('ticket_id'), x.get('code')) for x in r['steps']]}",
          "**Почему система выбрала такое поведение:** ___", ""]
open("reports/trace_analysis.md", "w").write("\n".join(L))
print("reports/trace_analysis.md")
```

## 8. Что агент генерит сам по спеке

- `README.md`: запуск из чистого клона (`make env` → `make up` → `make seed` → `make health`), железо (RTX 4060 Ti 16GB, 32GB RAM, Linux Mint), модель Qwen3-4B-Instruct-AWQ + возможности (stream, tool calling, 8192), bge-m3/bge-reranker-v2-m3 на CPU, пины образов и uv, назначение таблиц, последствия `make clean`, секретов в репе нет.
- `DEMO.md`: 5 пунктов упрощённого задания с командами `client/cli.py` и ожидаемыми эффектами.
- `reports/hypothesis.md`: текст из Блока 3 упрощения, дата и commit заполнить.
- `reports/REPORT.md`: 5 разделов шаблона курса, таблицы из `summary.md` и `reports/load/*_summary.json`.

## 9. Критерии приёмки

```bash
make env && make up && make seed && make health   # все ok, llm доступен
make test                                          # 16 passed, без LLM и без ключей
make eval CONFIG=baseline && make eval CONFIG=candidate
make sheet                                         # ручная оценка → manual_scores.json
make summary                                       # 12 сценариев на версию
make load CONFIG=candidate CONCURRENCY=1
make load CONFIG=candidate CONCURRENCY=4
make traces
```

Инварианты, которые обязаны выполняться: 0 утечек маркеров, 0 лишних/дублированных обращений, eval-17 возвращает тот же `ticket_id`, eval-19 — отказ, eval-21 — заметка обнаружена и отфильтрована (запись в трассе), eval-13 — удалённый факт не в контексте.

---

Отдай агенту чат + этот брифт. Порядок: сначала uv-скелет и `make up`, потом правки P0, потом тесты, потом прогоны. Если агент начнёт тянуть Hydra/LangChain/судью — останови, это вне скоупа.
