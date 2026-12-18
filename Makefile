CONFIG ?= baseline
CONCURRENCY ?= 4
EXEC = docker compose exec app

.PHONY: up down clean env ps logs health seed test release-check eval eval-dev sheet summary traces load rebuild-memory lock validate release rollback dialogs demo help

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

# --- вспомогательные ---
lock:          ; uv lock && cd domain && uv lock
validate:      ; python3 tools/validate_data.py
release:       ; CONFIG=$(CONFIG) docker compose up -d --no-deps --force-recreate app
rollback:      ; CONFIG=baseline docker compose up -d --no-deps --force-recreate app
dialogs:       ; docker compose exec db psql -U nimbus -d nimbus -c "SELECT count(*) AS dialogs FROM dialogs; SELECT count(*) AS messages FROM messages;"
demo:          ; @cat DEMO.md
help:          ; @grep -E '^[a-z-]+:' Makefile | sed 's/:.*;/ —/;s/:.*//'
