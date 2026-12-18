"""Демо-клиент: chat / cancel / confirm / remember / forget / health / req.

Запуск в контейнере: docker compose exec app python client/cli.py ...
или на хосте после `uv sync`: uv run python client/cli.py ...
"""
import argparse, json, sys
import httpx

U = "http://localhost:8080"
ap = argparse.ArgumentParser()
ap.add_argument("cmd", choices=["chat", "cancel", "confirm", "remember", "forget", "health", "req"])
ap.add_argument("--token", default="tok-alice")
ap.add_argument("--session", default="s1")
ap.add_argument("--text")
ap.add_argument("--pid")
ap.add_argument("--key")
ap.add_argument("--value")
ap.add_argument("--after", type=int, default=3)
a = ap.parse_args()
H = {"Authorization": "Bearer " + a.token}

if a.cmd == "health":
    print(httpx.get(U + "/health").json())
elif a.cmd == "remember":
    print(httpx.post(U + "/memory", headers=H, json={"key": a.pid, "value": a.value}).json())
elif a.cmd == "forget":
    print(httpx.delete(U + "/memory/" + a.pid, headers=H).json())
elif a.cmd == "confirm":
    r = httpx.post(f"{U}/proposals/{a.pid}/confirm", headers={**H, "Idempotency-Key": a.key})
    print(r.status_code, r.text)
elif a.cmd == "req":
    print(httpx.get(U + "/requests/" + a.pid, headers=H).json())
else:
    n = 0
    with httpx.Client(timeout=120) as c:
        with c.stream("POST", U + "/chat", headers=H, json={"session_id": a.session, "message": a.text}) as r:
            ev = None
            for line in r.iter_lines():
                if line.startswith("event:"):
                    ev = line.split(":", 1)[1].strip()
                elif line.startswith("data:"):
                    d = json.loads(line.split(":", 1)[1])
                    if ev == "delta":
                        n += 1
                        sys.stdout.write(d["text"]); sys.stdout.flush()
                        if a.cmd == "cancel" and n >= a.after:
                            print("\n[клиент обрывает соединение]")
                            break
                    elif ev in ("tool", "sources", "proposal", "done", "error"):
                        print(f"\n[{ev}] {json.dumps(d, ensure_ascii=False)}")
