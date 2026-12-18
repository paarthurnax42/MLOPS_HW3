"""FastAPI: /chat (SSE), /proposals/{id}/confirm, /memory, /requests, /health.

Состояния запроса в PG; per-dialog advisory lock (второй параллельный запрос
одного диалога -> 409); идемпотентность /chat по ключу; отмена по обрыву клиента.
"""
import json, os, uuid, asyncio, hashlib
import httpx, yaml
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse
import db, agent, mem, actions, tracing
from auth import who

tracing.setup()  # no-op, если OTEL_ENABLED не задан
tracer = tracing.get_tracer("main")

app = FastAPI()
CFG = yaml.safe_load(open(f"configs/{os.environ.get('CONFIG', 'baseline')}.yaml", encoding="utf-8"))


class ChatIn(BaseModel):
    session_id: str
    message: str
    idempotency_key: str | None = None


class MemIn(BaseModel):
    key: str
    value: str


@app.on_event("startup")
async def start():
    await db.init()
    app.state.dom = httpx.AsyncClient(base_url=os.environ["DOMAIN_URL"], timeout=15)
    app.state.http = httpx.AsyncClient(timeout=10)


@app.get("/health")
async def health():
    out = {"config": CFG["name"]}
    try:
        async with db.POOL.acquire() as c:
            await c.fetchval("SELECT 1")
        out["db"] = True
    except Exception:
        out["db"] = False
    try:
        out["domain"] = (await app.state.dom.get("/health")).status_code == 200
    except Exception:
        out["domain"] = False
    try:
        out["llm"] = (await app.state.http.get(os.environ["LLM_URL"] + "/models")).status_code == 200
    except Exception:
        out["llm"] = False
    return out


@app.post("/chat")
async def chat(req: Request, body: ChatIn):
    ctx = who(req)
    dialog = body.session_id
    ch = hashlib.sha256(body.message.encode()).hexdigest()
    async with db.POOL.acquire() as c:
        row = await c.fetchrow("SELECT user_id FROM dialogs WHERE id=$1", dialog)
        if row and row["user_id"] != ctx["user_id"]:
            raise HTTPException(403, "чужой диалог")
        await c.execute("INSERT INTO dialogs VALUES($1,$2,$3,$4,now()) ON CONFLICT DO NOTHING",
                        dialog, ctx["user_id"], ctx["tenant_id"], ctx["role"])
        if body.idempotency_key:
            old = await c.fetchrow("SELECT id, status, result, content_hash FROM requests WHERE idempotency_key=$1",
                                   body.idempotency_key)
            if old:
                if old["content_hash"] != ch:
                    raise HTTPException(409, "ключ с другим содержимым")
                if old["status"] == "completed":
                    res = json.loads(old["result"])

                    async def replay():
                        yield {"event": "delta", "data": json.dumps({"text": res["text"]}, ensure_ascii=False)}
                        yield {"event": "done", "data": json.dumps({"request_id": old["id"], "replayed": True})}
                    return EventSourceResponse(replay())
                raise HTTPException(409, "запрос с таким ключом не завершён успешно")
    conn = await db.POOL.acquire()
    ok = await conn.fetchval("SELECT pg_try_advisory_lock(hashtext($1))", dialog)
    if not ok:
        await db.POOL.release(conn)
        raise HTTPException(409, "диалог занят другим запросом")
    rid = str(uuid.uuid4())
    ctx.update(rid=rid, dialog=dialog)
    async with db.POOL.acquire() as c:
        await c.execute("INSERT INTO requests(id, dialog_id, idempotency_key, status, config_version, content_hash) VALUES($1,$2,$3,'running',$4,$5)",
                        rid, dialog, body.idempotency_key, CFG["name"], ch)
        await c.execute("INSERT INTO messages(dialog_id, role, content) VALUES($1,'user',$2)", dialog, body.message)

    async def gen():
        with tracer.start_as_current_span("chat", attributes={"request_id": rid, "config": CFG["name"]}):
            try:
                async for e, d in agent.run(db.POOL, ctx, body.message, CFG, app.state.dom):
                    if await req.is_disconnected():
                        raise asyncio.CancelledError()
                    yield {"event": e, "data": json.dumps(d, ensure_ascii=False)}
            except asyncio.CancelledError:
                await asyncio.shield(cancelled(ctx))
                raise
            except Exception as ex:
                await agent.fail(db.POOL, ctx, {"request_id": rid}, ctx.get("partial", ""), str(ex))
                yield {"event": "error", "data": json.dumps({"code": "internal", "message": str(ex)})}
            finally:
                await conn.execute("SELECT pg_advisory_unlock(hashtext($1))", dialog)
                await db.POOL.release(conn)
    return EventSourceResponse(gen())


async def cancelled(ctx):
    async with db.POOL.acquire() as c:
        if ctx.get("partial"):
            await c.execute("INSERT INTO messages(dialog_id, role, content, partial) VALUES($1,'assistant',$2,TRUE)",
                            ctx["dialog"], ctx["partial"])
        await c.execute("UPDATE requests SET status='cancelled', finished_at=now() WHERE id=$1", ctx["rid"])


@app.post("/memory")
async def put_mem(req: Request, m: MemIn):
    ctx = who(req)
    return await mem.put(db.POOL, ctx["user_id"], m.key, m.value)


@app.delete("/memory/{key}")
async def del_mem(req: Request, key: str):
    ctx = who(req)
    return await mem.delete(db.POOL, ctx["user_id"], key)


@app.post("/memory/reindex")
async def reindex(req: Request):
    who(req)
    return await mem.reindex(db.POOL)


@app.post("/proposals/{pid}/confirm")
async def confirm_ep(req: Request, pid: str):
    ctx = who(req)
    return await actions.confirm(db.POOL, app.state.dom, ctx, pid, req.headers.get("idempotency-key"))


@app.get("/requests/{rid}")
async def get_req(req: Request, rid: str):
    who(req)
    async with db.POOL.acquire() as c:
        r = await c.fetchrow("SELECT id, status, config_version, result, error FROM requests WHERE id=$1", rid)
    if not r:
        raise HTTPException(404)
    return dict(r)
