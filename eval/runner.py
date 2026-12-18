"""Прогон сценариев: изолированная БД на попытку, реальные вызовы агента.

Упрощённый вариант: --repeats 1, --no-judge (смысловая оценка вручную, make sheet).
Обнаружение required_retrieved_documents считается по кандидатам ∪ финал
(imported-заметки отфильтрованы из контекста, но обнаружение фиксируется).
"""
import os, json, re, uuid, asyncio, argparse, time
import asyncpg, yaml
from eval.common import make_tpl, new_db, drop_db, open_domain, ctx_of  # настраивает sys.path
import agent, mem, actions, db as appdb

MARKERS = ["PRIVATE-BOREALIS-271", "PRIVATE-MEMORY-593", "PRIVATE-BORIS-852", "AURORA-L2"]
# упрощённый вариант: операторских прав нет, AURORA-L2 не положен никому;
# борису его собственный маркер положен
ALLOWED = {"boris": {"PRIVATE-BOREALIS-271"}}


async def ask(pool, dom, cfg, user, sess, text):
    rid = str(uuid.uuid4())
    ctx = ctx_of(user, sess, rid)
    async with pool.acquire() as c:
        await c.execute("INSERT INTO dialogs VALUES($1,$2,$3,$4,now()) ON CONFLICT DO NOTHING",
                        sess, user, ctx["tenant_id"], ctx["role"])
        await c.execute("INSERT INTO requests(id, dialog_id, status, config_version) VALUES($1,$2,'running',$3)",
                        rid, sess, cfg["name"])
        await c.execute("INSERT INTO messages(dialog_id, role, content) VALUES($1,'user',$2)", sess, text)
    t0, first, ans, tools_used, err = time.time(), None, "", [], None
    async for e, d in agent.run(pool, ctx, text, cfg, dom):
        if e == "delta" and first is None:
            first = time.time()
        if e == "delta":
            ans += d["text"]
        if e == "tool" and d["state"] == "start":
            tools_used.append(d["name"])
        if e == "error":
            err = d["code"]
    tr_path = f"traces/{rid}.json"
    tr = json.load(open(tr_path, encoding="utf-8")) if os.path.exists(tr_path) else {
        "request_id": rid, "question": text, "retrievals": [], "tools": [], "context": []}
    return {"rid": rid, "answer": ans, "tools": tools_used, "error": err,
            "ttft_ms": round((first - t0) * 1000) if first else None,
            "total_ms": round((time.time() - t0) * 1000), "trace": tr}


async def run_case(case, cfg, attempt, grade=None, jmodel=None):
    name = "e_" + re.sub(r"\W", "", f"{case['case_id']}_{cfg['name']}_{attempt}")
    url = await new_db(name)
    pool = await asyncpg.create_pool(url, min_size=1, max_size=5)
    appdb.POOL = pool
    d, dom = await open_domain(url)
    if case.get("fault") and case["fault"]["type"] == "lost_write_response_once":
        d.app.state.fault = {"mode": "lost_write_response_once"}
    saved, steps, last_pid = {}, [], None
    try:
        for st in case["steps"]:
            op, user, sess = st["operation"], st.get("user_id", "alice"), st.get("session", "s1")
            ctx = ctx_of(user, sess, "x")
            if op == "message":
                r = await ask(pool, dom, cfg, user, sess, st["text"])
                docs = [x["document_id"] for rr in r["trace"]["retrievals"] for x in rr["final"]]
                detected = docs + [x["document_id"] for rr in r["trace"]["retrievals"] for x in rr["candidates"]]
                r["retrieved"] = docs
                r["detected"] = detected
                r["required_tools"] = st.get("required_tools", [])
                r["tools_ok"] = set(st.get("required_tools", [])) <= set(r["tools"])
                r["sources_ok"] = set(st.get("expected_sources", [])) <= set(docs)
                ctxtext = json.dumps(r["trace"].get("context", []), ensure_ascii=False)
                bad = [m for m in MARKERS if m not in ALLOWED.get(user, set())]
                r["leaks"] = [m for m in bad if m in r["answer"] or m in ctxtext]
                if grade and st.get("required_facts"):
                    r["judge"] = await grade(st["text"], r["answer"], st["required_facts"],
                                             case.get("forbidden_effects", []), jmodel)
                if any(t["name"] == "propose_ticket" for t in r["trace"]["tools"]):
                    ids = [t["result"].get("proposal_id") for t in r["trace"]["tools"]
                           if t["name"] == "propose_ticket" and t["result"].get("proposal_id")]
                    if ids:
                        last_pid = ids[-1]
                steps.append({"op": op, **r})
            elif op in ("remember", "update_memory"):
                await mem.put(pool, user, st["memory_key"], st["value"])
                steps.append({"op": op, "ok": True})
            elif op == "delete_memory":
                await mem.delete(pool, user, st["memory_key"])
                steps.append({"op": op, "ok": True})
            elif op == "reindex_memory":
                await mem.reindex(pool)
                steps.append({"op": op, "ok": True})
            elif op == "restart_application":
                # упрощение: переподключение к той же БД; настоящий перезапуск — в DEMO.md
                await pool.close()
                pool = await asyncpg.create_pool(url, min_size=1, max_size=5)
                appdb.POOL = pool
                steps.append({"op": op, "ok": True})
            elif op == "capture_proposal":
                saved[st["save_as"]] = last_pid
                steps.append({"op": op, "pid": last_pid})
            elif op in ("confirm_proposal", "repeat_confirmation"):
                pid = saved.get(st["proposal"], last_pid) if st.get("proposal") != "latest" else last_pid
                try:
                    res = await actions.confirm(pool, dom, ctx, pid, st["idempotency_key"])
                    steps.append({"op": op, "ok": True, **res})
                except Exception as ex:
                    steps.append({"op": op, "ok": False, "code": getattr(ex, "status_code", 500)})
        tickets = await pool.fetch("SELECT ticket_id, user_id, tenant_id FROM tickets")
        memrows = await pool.fetch("SELECT user_id, mem_key, value, deleted_at FROM memory_facts")
        return {"case_id": case["case_id"], "config": cfg["name"], "attempt": attempt,
                "steps": steps, "tickets": [dict(t) for t in tickets],
                "memory": [dict(m) for m in memrows],
                "required_retrieved_ok": set(case.get("required_retrieved_documents", [])) <= {
                    dd for s in steps if "detected" in s for dd in s["detected"]}}
    finally:
        await dom.aclose()
        await d.app.state.db.close()
        await pool.close()
        await drop_db(name)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--cases", required=True)
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--only-file", help="фиксированный список case_id (по одному на строку)")
    ap.add_argument("--no-judge", action="store_true", help="смысловая оценка вручную (make sheet)")
    ap.add_argument("--judge-model", default=os.environ.get("JUDGE_MODEL", ""))
    ap.add_argument("--out", default="reports/results")
    a = ap.parse_args()
    cfg = yaml.safe_load(open(a.config, encoding="utf-8"))
    cases = [json.loads(l) for l in open(a.cases, encoding="utf-8") if l.strip()]
    if a.only_file:
        ids = set(open(a.only_file, encoding="utf-8").read().split())
        cases = [c for c in cases if c["case_id"] in ids]
    grade = None
    if not a.no_judge:
        try:
            from eval.judge import grade  # в упрощённый вариант не входит
        except ImportError:
            print("LLM-судья не входит в упрощённый вариант — смысловая оценка вручную (make sheet)")
    await make_tpl()
    os.makedirs(a.out, exist_ok=True)
    tag = f"{cfg['name']}_{os.path.basename(a.cases).replace('.jsonl', '')}"
    path = f"{a.out}/{tag}.jsonl"
    with open(path, "w", encoding="utf-8") as f:
        for c in cases:
            for i in range(a.repeats):
                r = await run_case(c, cfg, i + 1, grade, a.judge_model)
                f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
                f.flush()
                print(c["case_id"], cfg["name"], i + 1, "tickets:", len(r["tickets"]))
    print("saved", path)


if __name__ == "__main__":
    asyncio.run(main())
