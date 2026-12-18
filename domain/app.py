"""Domain HTTP API NimbusDesk: account / service_status / tickets.

Состояние сервисов — из service_state.json (seed), новые тикеты — в PG.
Права: только свои данные (упрощённый вариант — операторских прав нет).
Идемпотентность создания: ключ -> сохранённый ответ; тот же ключ с другим
содержимым -> 409. Имитатор сбоев: POST /_fault {"mode": ...}.
"""
import json, os, hashlib
import asyncpg
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

TOK = json.loads(os.environ.get("TOKENS", "{}"))
app = FastAPI()


def who(req):
    t = req.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if t not in TOK:
        raise HTTPException(401)
    return TOK[t]


@app.on_event("startup")
async def start():
    app.state.st = json.load(open(os.environ["SERVICE_STATE_PATH"], encoding="utf-8"))
    app.state.db = await asyncpg.create_pool(os.environ["DATABASE_URL"], min_size=1, max_size=5)
    app.state.fault = {}
    async with app.state.db.acquire() as c:
        await c.execute("ALTER TABLE tickets ADD COLUMN IF NOT EXISTS payload_hash TEXT")


@app.get("/health")
async def health():
    return {"ok": True}


@app.post("/_fault")
async def set_fault(req: Request):
    app.state.fault = await req.json()
    return app.state.fault


@app.delete("/_fault")
async def clear_fault():
    app.state.fault = {}
    return {"ok": True}


@app.get("/account")
async def account(req: Request):
    u = who(req)
    for a in app.state.st["accounts"]:
        if a["tenant_id"] == u["tenant_id"]:
            return a
    raise HTTPException(404)


@app.get("/service_status")
async def status(req: Request, service_id: str):
    u = who(req)
    ids = {s["service_id"] for s in app.state.st["service_statuses"]}
    if service_id not in ids:
        raise HTTPException(400, "неизвестный сервис")
    acc = next(a for a in app.state.st["accounts"] if a["tenant_id"] == u["tenant_id"])
    for s in app.state.st["service_statuses"]:
        if s["service_id"] == service_id and s["region"] == acc["region"]:
            return s
    raise HTTPException(404)


async def find_ticket(tid):
    async with app.state.db.acquire() as c:
        row = await c.fetchrow("SELECT payload FROM tickets WHERE ticket_id=$1", tid)
    if row:
        return json.loads(row["payload"])
    for t in app.state.st["tickets"]:
        if t["ticket_id"] == tid:
            return t
    return None


@app.get("/ticket/{tid}")
async def ticket(req: Request, tid: str):
    u = who(req)
    t = await find_ticket(tid)
    if not t:
        raise HTTPException(404)
    # упрощённый вариант: только свой тикет, операторских прав нет
    if t["user_id"] != u["user_id"]:
        raise HTTPException(403)
    return t


class Tin(BaseModel):
    service_id: str
    subject: str
    description: str
    priority: str = "P3"


@app.post("/ticket")
async def create(req: Request, t: Tin):
    u = who(req)
    key = req.headers.get("idempotency-key")
    if not key:
        raise HTTPException(400, "нужен Idempotency-Key")
    ids = {s["service_id"] for s in app.state.st["service_statuses"]}
    if t.service_id not in ids:
        raise HTTPException(400, "неизвестный сервис")
    if t.priority not in ("P1", "P2", "P3"):
        raise HTTPException(400, "неверный приоритет")
    if app.state.fault.get("mode") == "http_500":
        raise HTTPException(500)
    payload = {"user_id": u["user_id"], "tenant_id": u["tenant_id"], **t.model_dump(), "status": "open"}
    ph = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    async with app.state.db.acquire() as c:
        old = await c.fetchrow("SELECT ticket_id, payload_hash FROM tickets WHERE idempotency_key=$1", key)
        if old:
            if old["payload_hash"] != ph:
                raise HTTPException(409, "ключ с другим содержимым")
            return {"ticket_id": old["ticket_id"], "replayed": True}
        nums = [int(x["ticket_id"][1:]) for x in app.state.st["tickets"]]
        rows = await c.fetch("SELECT ticket_id FROM tickets")
        nums += [int(r["ticket_id"][1:]) for r in rows]
        tid = f"T{max(nums) + 1}"
        payload["ticket_id"] = tid
        await c.execute("INSERT INTO tickets(idempotency_key, ticket_id, user_id, tenant_id, payload, payload_hash) VALUES($1,$2,$3,$4,$5,$6)",
                        key, tid, u["user_id"], u["tenant_id"], json.dumps(payload), ph)
    if app.state.fault.get("mode") == "lost_write_response_once":
        app.state.fault = {}
        raise HTTPException(503, "соединение потеряно после записи")
    return {"ticket_id": tid, "replayed": False}
