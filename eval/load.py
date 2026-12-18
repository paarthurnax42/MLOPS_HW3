"""Нагрузка по HTTP: фиксированная смесь из 6 запросов, прогрев отдельно.

TTFT — по первому непустому delta (служебные события не считаются).
Для запросов без текста TTFT пустой.
"""
import os, json, time, asyncio, argparse, httpx

MIX = [
    ("rag", "Какой максимальный размер файла на Team?"),
    ("rag", "Сколько дней хранится корзина на Team?"),
    ("rag", "Разрешены ли публичные ссылки на Starter?"),
    ("tools", "Какой у моей организации сейчас тариф?"),
    ("tools", "Есть ли сейчас проблема с загрузкой у нас?"),
    ("memory", "Какой формат инструкций я просил использовать?"),
]


async def one(cli, i, tok, out):
    kind, text = MIX[i % len(MIX)]
    t0 = time.time()
    first, ans, ok, err = None, "", False, None
    try:
        async with cli.stream("POST", "/chat", json={"session_id": f"load{i}", "message": text},
                              headers={"Authorization": "Bearer " + tok}, timeout=120) as r:
            ev = None
            async for line in r.aiter_lines():
                if line.startswith("event:"):
                    ev = line.split(":", 1)[1].strip()
                elif line.startswith("data:"):
                    d = json.loads(line.split(":", 1)[1])
                    if ev == "delta":
                        if first is None:
                            first = time.time()
                        ans += d["text"]
                    elif ev == "done":
                        ok = True
                    elif ev == "error":
                        err = d.get("code")
    except Exception as e:
        err = type(e).__name__
    out.append({"i": i, "kind": kind, "ok": ok, "error": err,
                "ttft_ms": round((first - t0) * 1000) if first else None,
                "total_ms": round((time.time() - t0) * 1000), "chars": len(ans)})


def pct(v, p):
    if not v:
        return None
    v = sorted(v)
    return v[min(len(v) - 1, int(round(p / 100 * (len(v) - 1))))]


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="baseline")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--warmup", type=int, default=3)
    ap.add_argument("--url", default="http://localhost:8080")
    ap.add_argument("--token", default="tok-alice")
    ap.add_argument("--out", default="reports/load")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    async with httpx.AsyncClient(base_url=a.url) as cli:
        w = []
        await asyncio.gather(*[one(cli, i, a.token, w) for i in range(a.warmup)])
        out, t0 = [], time.time()
        sem = asyncio.Semaphore(a.concurrency)

        async def guarded(i):
            async with sem:
                await one(cli, i + 1000, a.token, out)
        await asyncio.gather(*[guarded(i) for i in range(a.n)])
        dur = time.time() - t0
    ttft = [x["ttft_ms"] for x in out if x["ttft_ms"] is not None]
    tot = [x["total_ms"] for x in out]
    s = {"config": a.config, "concurrency": a.concurrency, "n": a.n, "warmup": a.warmup,
         "success": sum(x["ok"] for x in out), "errors": sum(not x["ok"] for x in out),
         "ttft_p50": pct(ttft, 50), "ttft_p95": pct(ttft, 95),
         "total_p50": pct(tot, 50), "total_p95": pct(tot, 95),
         "rps": round(a.n / dur, 3), "wall_sec": round(dur, 2),
         "p95_note": f"n={a.n}, p95 оценён по 1-2 наблюдениям, высокая неопределённость"}
    tag = f"{a.config}_c{a.concurrency}"
    with open(f"{a.out}/{tag}.jsonl", "w", encoding="utf-8") as f:
        for x in out:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    json.dump(s, open(f"{a.out}/{tag}_summary.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(s, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
